"""Workstation SSH transports with a per-run host pin and fresh key proofs."""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
import hashlib
from http.client import HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from owner_config import Stop, identity, need

TAG = "v2.2.0"
# The downloadable setup skill runs without a Solo VPS checkout. Keep its
# repository contract in sync with scripts/operator_release.py.
REPOSITORY_ID = 1385408074
OWNERS = {"smisla-net/solo-vps": (375163361, "Organization")}
UPSTREAMS = tuple(f"https://github.com/{name}.git" for name in OWNERS)
ROOT = "/root/solo-vps"
LAUNCH = "/usr/bin/python3 -IB /root/solo-vps/scripts/setup_agent.py"
TOOLS = ("ssh", "ssh-keygen", "ssh-keyscan", "git")
# Probe the actual guest before DNS, packages or a source checkout. Keep this
# POSIX shell compatible: a fresh machine need not have Python or PyYAML yet.
HOST_PLATFORM = """set -eu
test "$(id -u)" = 0
. /etc/os-release
test "$(dpkg --print-architecture)" = amd64 || exit 2
case "$ID:$VERSION_ID:$VERSION_CODENAME:$(uname -m)" in
    ubuntu:24.04:noble:x86_64|ubuntu:26.04:resolute:x86_64|debian:13:trixie:x86_64) ;;
    *) exit 2 ;;
esac
"""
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


def _unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), "RELEASE_UNAVAILABLE")
    return obj


def _github(path):
    con = HTTPSConnection("api.github.com", timeout=15)
    try:
        con.request("GET", path, headers={"User-Agent": "solo-vps-setup",
                    "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        response = con.getresponse()
        need(response.status == 200, "RELEASE_UNAVAILABLE")
        body = response.read(1048577)
        need(len(body) <= 1048576, "RELEASE_UNAVAILABLE")
        row = json.loads(body, object_pairs_hook=_unique)
        need(isinstance(row, dict), "RELEASE_UNAVAILABLE")
        return row
    except (HTTPException, OSError, ValueError, RecursionError):
        raise Stop("RELEASE_UNAVAILABLE") from None
    finally:
        con.close()


def _repository(path):
    row = _github(path)
    name, owner = row.get("full_name"), row.get("owner")
    need(isinstance(name, str) and name in OWNERS and row.get("name") == "solo-vps"
         and type(row.get("id")) is int and row["id"] == REPOSITORY_ID
         and row.get("visibility") == "public"
         and all(row.get(key) is False for key in ("private", "fork", "disabled", "archived"))
         and isinstance(owner, dict) and owner.get("login") == name.split("/")[0]
         and type(owner.get("id")) is int and (owner["id"], owner.get("type")) == OWNERS[name],
         "RELEASE_UNAVAILABLE")
    return name


def release_source():
    name = _repository(f"/repositories/{REPOSITORY_ID}")
    url = "https://github.com/" + name
    release = _github("/repos/" + name + "/releases/tags/" + TAG)
    need(release.get("draft") is False and release.get("prerelease") is False
         and release.get("tag_name") == TAG and release.get("published_at")
         and release.get("html_url") == url + "/releases/tag/" + TAG, "RELEASE_UNAVAILABLE")
    ref = "refs/tags/" + TAG
    upstream = url + ".git"
    lines = run(["git", "-c", "http.followRedirects=false", "ls-remote", "--exit-code",
                 upstream, ref, ref + "^{}"], "RELEASE_UNAVAILABLE")
    refs = {}
    for line in lines.decode("ascii", "replace").splitlines():
        oid, _, key = line.partition("\t")
        need(key in (ref, ref + "^{}") and key not in refs and re.fullmatch("[a-f0-9]{40}", oid),
             "RELEASE_UNAVAILABLE")
        refs[key] = oid
    need(ref in refs and _repository("/repos/" + name) == name, "RELEASE_UNAVAILABLE")
    return upstream, refs.get(ref + "^{}", refs[ref])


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
        # A development skill still pinned to the published 2.1.1 bridge
        # must stop before DNS on a platform that bridge cannot install.
        legacy = 'test "$VERSION_ID" = 24.04 || exit 2\n' if TAG == "v2.1.1" else ""
        failed = self.command(HOST_PLATFORM + legacy + """
for f in /root/solo-vps /root/.local/share/solo-vps /data/coolify /var/lib/solo-vps /var/lib/docker /etc/docker /run/docker.sock /usr/bin/docker; do
    if test -e "$f" || test -L "$f"; then exit 2; fi
done
/usr/bin/systemctl --failed --no-pager --no-legend list-units""", "CHECK_FRESH_HOST")
        need(not failed.strip(), "FAILED_HOST_UNITS")
        # A newly booted image may not have run its first daily timer yet.
        self.command("""set -eu
if test -e /usr/sbin/logrotate || test -L /usr/sbin/logrotate; then
    /usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf >/dev/null 2>&1
fi""", "CHECK_LOGROTATE", timeout=30)

    def prepare(self, upstream, commit):
        need(upstream in UPSTREAMS and re.fullmatch("[a-f0-9]{40}", commit), "RELEASE_UNAVAILABLE")
        self.fresh()
        command = f"""set -eu
umask 022
export DEBIAN_FRONTEND=noninteractive GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ALLOW_PROTOCOL=https
apt-get -q -o APT::Update::Error-Mode=any update
apt-get -y --no-remove --no-upgrade --no-install-recommends install make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
mkdir {ROOT}
git -c http.followRedirects=false clone -q --no-checkout --single-branch --depth 1 --branch {TAG} {upstream} {ROOT}
cd {ROOT}
test "$(git rev-parse --verify 'refs/tags/{TAG}^{{commit}}')" = {commit}
git checkout -q --detach {commit}
test "$(git rev-parse HEAD)" = {commit}
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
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
