"""Workstation SSH transports with a per-run host pin and fresh key proofs."""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from owner_config import Stop, identity, need

TAG = "v1.1.0"
UPSTREAM = "https://github.com/paracosm17/solo-vps.git"
ROOT = "/root/solo-vps"
LAUNCH = "/usr/bin/python3 -IB /root/solo-vps/scripts/setup_agent.py"
TOOLS = ("ssh", "ssh-keygen", "ssh-keyscan", "git")
# No ambient git redirects, credential helpers, proxies or debug settings.
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def run(argv, fail, data=b"", timeout=60):
    try:
        p = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, cwd="/", env=ENV)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop(fail) from None
    need(p.returncode == 0, fail)
    return p.stdout


def release_commit():
    con = HTTPSConnection("api.github.com", timeout=15)
    try:
        con.request("GET", "/repos/paracosm17/solo-vps/releases/tags/" + TAG,
                    headers={"User-Agent": "solo-vps-setup"})
        response = con.getresponse()
        need(response.status == 200, "RELEASE_UNAVAILABLE")
        release = json.loads(response.read(1048576))
        need(release.get("draft") is False and release.get("prerelease") is False
             and release.get("tag_name") == TAG and release.get("published_at")
             and release.get("html_url") == UPSTREAM.removesuffix(".git") + "/releases/tag/" + TAG,
             "RELEASE_UNAVAILABLE")
    finally:
        con.close()
    ref = "refs/tags/" + TAG
    lines = run(["git", "ls-remote", "--exit-code", UPSTREAM, ref, ref + "^{}"], "RELEASE_UNAVAILABLE")
    refs = {r: h for h, r in (line.split() for line in lines.decode("ascii").splitlines())}
    commit = refs.get(ref + "^{}", refs.get(ref, ""))
    need(re.fullmatch("[a-f0-9]{40}", commit), "RELEASE_UNAVAILABLE")
    return commit


def host_pin(cfg, directory):
    host = cfg["VPS_IP"]
    # Some OpenSSH clients include a banner comment on stdout before the key.
    scan = run(["ssh-keyscan", "-T", "10", "-t", "ed25519", host], "HOST_KEY")
    rows = [row for row in scan.splitlines() if row.strip() and not row.startswith(b"#")]
    need(len(rows) == 1, "HOST_KEY")
    parts = rows[0].split()
    need(len(parts) == 3 and parts[:2] == [host.encode(), b"ssh-ed25519"], "HOST_KEY")
    try:
        raw = base64.b64decode(parts[2], validate=True)
    except binascii.Error:
        raise Stop("HOST_KEY") from None
    pin = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    need(pin == cfg["VPS_HOST_KEY_SHA256"], "HOST_KEY_MISMATCH")
    target = directory / "known_hosts"
    target.write_bytes(rows[0] + b"\n")
    return target


def prerequisites(cfg, finish):
    for name in TOOLS:
        need(shutil.which(name, path=ENV["PATH"]), "OPENSSH_OR_GIT_REQUIRED")
    if not finish and cfg.get("VPS_PASSWORD"):
        need(shutil.which("sshpass", path=ENV["PATH"]), "SSHPASS_REQUIRED")
    if not finish and cfg.get("VPS_KEY_FILE"):
        identity(cfg["VPS_KEY_FILE"], "VPS_KEY_FILE")


@contextmanager
def password_pipe(password):
    if not password:
        yield (), []
        return
    r, w = os.pipe()
    try:
        with os.fdopen(w, "wb") as out:
            out.write(password.encode() + b"\n")
        yield (r,), ["sshpass", "-d", str(r)]
    finally:
        os.close(r)


class Connection:
    def __init__(self, base, user, control):
        self.user = user
        self.argv = [*base, "-o", "BatchMode=yes", "-o", "PreferredAuthentications=none",
                     "-S", str(control), "-T", user]

    def command(self, body, code, data=b"", timeout=60):
        return run([*self.argv, body], code, data, timeout)

    def prove_admin(self, admin):
        need(self.command('id -un && sudo -n id -u', "LOGIN_FAILED").splitlines() ==
             [admin.encode(), b"0"], "LOGIN_FAILED")

    def fresh(self):
        self.command("""set -eu
test "$(id -u)" = 0
. /etc/os-release
test "$ID" = ubuntu && test "$VERSION_ID" = 24.04 || exit 2
test "$(uname -m)" = x86_64
for f in /root/solo-vps /root/.local/share/solo-vps /data/coolify /var/lib/solo-vps /var/lib/docker /etc/docker /run/docker.sock /usr/bin/docker; do
    if test -e "$f" || test -L "$f"; then exit 2; fi
done""", "CHECK_FRESH_HOST")

    def prepare(self, commit):
        need(re.fullmatch("[a-f0-9]{40}", commit), "RELEASE_UNAVAILABLE")
        self.fresh()
        command = f"""set -eu
umask 022
export DEBIAN_FRONTEND=noninteractive GIT_TERMINAL_PROMPT=0
apt-get -q -o APT::Update::Error-Mode=any update
apt-get -y --no-remove --no-upgrade --no-install-recommends install make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
mkdir {ROOT}
git clone -q --single-branch --depth 1 --branch {TAG} {UPSTREAM} {ROOT}
cd {ROOT}
test "$(git rev-parse HEAD)" = {commit}
test -z "$(git status --porcelain --ignored)"
bin/solo-vps setup --check --json >/dev/null"""
        self.command(command, "CHECK_FRESH_HOST_OR_SOURCE", timeout=900)

    def stage(self, stage, binding, expected, proved=False):
        admin = stage in {"platform", "inspect", "proxy", "verify"}
        body = ("sudo -n " if admin else "") + LAUNCH
        payload = json.dumps(dict(binding, stage=stage, login_proved=proved)).encode()
        result = self.command(body, "CHECK_" + stage.upper() + "_STATE", payload, 3600)
        need(result.strip() == expected.encode(), "UNKNOWN_STAGE_RESULT")


@contextmanager
def connect(cfg, pin: Path, name, tunnel=False):
    """Every call opens its own authenticated transport. Never reuse an ambient connection."""
    root = name == "bootstrap"
    user = "root" if root else cfg.get("ADMIN_USER", "ops")
    destination = user + "@" + cfg["VPS_IP"]
    control = pin.parent / name
    base = ["ssh", "-F", "/dev/null", "-o", f"UserKnownHostsFile={pin}", "-o", "GlobalKnownHostsFile=/dev/null",
            "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
            "-o", "UpdateHostKeys=no", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
            "-o", "ForwardAgent=no", "-o", "ForwardX11=no", "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=4"]
    args = [*base, "-M", "-S", str(control), "-N", "-o", "ExitOnForwardFailure=yes"]
    password = cfg.get("VPS_PASSWORD") if root else None
    if password:
        args.extend(["-o", "PreferredAuthentications=password", "-o", "NumberOfPasswordPrompts=1"])
    else:
        field = "VPS_KEY_FILE" if root else "ADMIN_KEY_FILE"
        args.extend(["-o", "PreferredAuthentications=publickey", "-o", "BatchMode=yes",
                     "-i", identity(cfg[field], field)])
    if tunnel:
        args.extend(["-L", "127.0.0.1:18000:127.0.0.1:8000",
                     "-L", "127.0.0.1:6001:127.0.0.1:6001", "-L", "127.0.0.1:6002:127.0.0.1:6002"])
    with password_pipe(password) as (fds, prefix):
        proc = subprocess.Popen([*prefix, *args, destination], pass_fds=fds, cwd="/", env=ENV,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until = time.monotonic() + 35
        while not control.exists():
            need(time.monotonic() < until and proc.poll() is None, "SSH_OR_TUNNEL_FAILED")
            time.sleep(0.1)
        run([*base, "-S", str(control), "-O", "check", destination], "SSH_OR_TUNNEL_FAILED")
        yield Connection(base, destination, control)
    finally:
        if control.exists():
            try:
                run([*base, "-S", str(control), "-O", "exit", destination], "SSH_CLOSE", timeout=5)
            except Stop:
                pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
