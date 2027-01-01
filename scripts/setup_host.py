"""Inspect the local installation and bind both accounts to the reviewed source."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import os
from pathlib import Path
import platform
import pwd
import shutil
import socket
import ssl
import stat
import subprocess
import sys

import yaml

from scripts.configure_human_admin_key import write_config_atomic
from scripts.coolify_release import load_release
from scripts.operator_installation import _ed25519_fingerprint
from scripts.operator_release import _git, verify_checkout
from scripts.prepare_access import local_addresses
from scripts.validate_config import ADMIN_USER_RE, HOSTNAME_LABEL_RE, validate_config

# Use exactly the classifier shipped to the Ansible guard, even when the
# controller has an unrelated ansible-core module_utils on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ansible/module_utils"))
try:
    import solo_vps_setup as setup_guard
finally:
    sys.path.pop(0)


SOURCE = Path("/root/solo-vps")
HOMES = Path("/home")
DATA = Path(".local/share/solo-vps")
COOLIFY = Path("/data/coolify")
HARDENED = Path("/var/lib/solo-vps/ssh-hardened")
POLICY = Path("/etc/ssh/sshd_config.d/00-solo-vps-hardening.conf")
LOG = Path("/var/lib/solo-vps/operation-guard/setup.log")
MIN_DISK = 30 * 1024**3


class Stop(Exception):
    """Only use fixed, public reason codes."""


def require(condition, code):
    if not condition:
        raise Stop(code)


def present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def regular(path, uid):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
            and not info.st_mode & 0o022, "STATE_CHANGED")
    return path.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_digest(root, uid):
    """Include file paths, bytes and executable bits, also for reviewed source archives."""
    h = hashlib.sha256()
    stack = [root]
    while stack:
        here = stack.pop()
        info = here.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022, "SOURCE_CHANGED")
        for path in sorted(here.iterdir()):
            if path == root / ".git":
                continue
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                stack.append(path)
            else:
                content = regular(path, uid)
                h.update(os.fsencode(path.relative_to(root)) + b"\0")
                h.update(bytes([bool(mode & 0o111)]))
                h.update(hashlib.sha256(content).digest())
    return h.hexdigest()


def valid_domain(name):
    return (len(name) <= 253 and "." in name and name.rsplit(".", 1)[1].isalpha()
            and all(HOSTNAME_LABEL_RE.fullmatch(label) for label in name.split(".")))


def public_key(raw):
    parts = raw.split()
    require(len(raw) >= 80 and len(raw) <= 4096 and len(raw.splitlines()) == 1
            and parts[:1] == ["ssh-ed25519"] and len(parts) >= 2 and "PRIVATE KEY" not in raw, "PUBLIC_KEY")
    try:
        fingerprint = _ed25519_fingerprint(parts[1])
    except ValueError:
        raise Stop("PUBLIC_KEY") from None
    # Do not propagate arbitrary workstation comments into Ansible templating.
    return " ".join(parts[:2]), fingerprint


def new_admin(name):
    if not ADMIN_USER_RE.fullmatch(name) or name == "root" or present(HOMES / name):
        return False
    try:
        pwd.getpwnam(name)
    except KeyError:
        return True
    return False


def usable_addresses():
    return sorted(str(ip) for ip in local_addresses() if isinstance(ip, ipaddress.IPv4Address)
                  and ip.is_global and not ip.is_multicast)


def check_units():
    """Do not wait for final platform verification to detect an unhealthy base image."""
    try:
        result = subprocess.run(["/usr/bin/systemctl", "--failed", "--no-pager", "--no-legend", "list-units"],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop("PREREQUISITES") from exc
    require(result.returncode == 0, "PREREQUISITES")
    require(not result.stdout.strip(), "FAILED_HOST_UNITS")


def check_logrotate():
    """Detect broken provider rules without rotating logs or touching the state file."""
    try:
        if not present(Path("/usr/sbin/logrotate")):
            return
        result = subprocess.run(
            ["/usr/sbin/logrotate", "--debug", "--state", "/dev/null", "/etc/logrotate.conf"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop("CHECK_LOGROTATE") from exc
    require(result.returncode == 0, "CHECK_LOGROTATE")


def check_capacity():
    memory = int(Path("/proc/meminfo").read_text().split("MemTotal:", 1)[1].split()[0]) // 1024
    require((os.cpu_count() or 0) >= 2 and memory >= 1900, "CAPACITY")
    require(shutil.disk_usage("/").free >= MIN_DISK, "DISK")


def check_dashboard(domain, host):
    """Check DNS, then connect to this VPS, with TLS hostname verification and no redirects."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)}
    except OSError:
        addresses = set()
    require(addresses == {host}, "DNS_PENDING")
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=10) as tcp:
            with context.wrap_socket(tcp, server_hostname=domain) as secure:
                secure.sendall(f"GET /api/health HTTP/1.1\r\nHost: {domain}\r\nConnection: close\r\n\r\n".encode("ascii"))
                with http.client.HTTPResponse(secure) as response:
                    response.begin()
                    require(response.status == 200, "HTTPS_PENDING")
    except (OSError, http.client.HTTPException):
        raise Stop("HTTPS_PENDING") from None


class SetupHost:
    def __init__(self, root, guard):
        self.root = root
        self.guard = guard
        self.caller = os.environ.get("SUDO_USER", "root")
        self.data = root.parent / DATA

    def identity(self):
        require((self.root / "Makefile").is_file() and self.root == SOURCE, "FULL_SOURCE")
        require(os.geteuid() == 0, "ROOT_REQUIRED")
        system = setup_guard.target_system(platform.freedesktop_os_release(), platform.machine())
        require(system is not None, "UNSUPPORTED_HOST")
        require(Path("/run/systemd/system").is_dir() and Path("/sys/fs/cgroup/cgroup.controllers").is_file()
                and all(Path("/usr/bin", name).is_file() for name in ("systemd-run", "make", "sudo")),
                "PREREQUISITES")
        require(not any(present(self.root / path) for path in (
            "config/config.yml", "ansible/inventories/local", ".sops.yaml", "secrets/recipients/production.txt"
        )), "EXISTING_STATE")
        commit = None
        if present(self.root / ".git"):
            commit = _git(self.root, "rev-parse", "--verify", "HEAD^{commit}")
            verify_checkout(self.root, commit)
        manifest = self.root / "config/coolify-release.yml"
        return {
            **system, "machine": digest(Path("/etc/machine-id").read_bytes()),
            "source": source_digest(self.root, 0), "commit": commit,
            "coolify": load_release(manifest)["version"], "manifest": digest(manifest.read_bytes()),
        }

    def fresh(self):
        require(self.caller == "root", "ROOT_REQUIRED")
        require(not present(COOLIFY), "EXISTING_PLATFORM")
        require(not any(present(path) for path in (
            self.data, POLICY, HARDENED, Path("/var/lib/docker"), Path("/etc/docker"),
            Path("/run/docker.sock"), Path("/usr/bin/docker"), Path("/snap/bin/docker"),
        )), "EXISTING_STATE")
        state = HARDENED.parent
        if present(state):
            # A cancelled pre-dispatch validation may have created just the lock.
            require({p.name for p in state.iterdir()} == {"operation-guard"}
                    and {p.name for p in (state / "operation-guard").iterdir()} <= {".reservation.json.lock"},
                    "EXISTING_STATE")
        check_units()
        check_logrotate()
        check_capacity()

    def inspect(self):
        identity = self.identity()
        state = self.guard.inspect()
        if state is None:
            self.fresh()
            require(usable_addresses(), "ADDRESS")
            return identity, None
        session, stage = state["session"], state["completed"]
        require(session["identity"] == identity, "SOURCE_CHANGED")
        self.confirm(session, stage)
        return identity, state

    def config(self, session, key):
        config = yaml.safe_load((self.root / "config/config.example.yml").read_bytes())
        config["server"]["host"] = session["host"]
        config["admin"].update(user=session["admin"], human_ssh_public_key=key)
        config["coolify"] = {"sentinel_url": "https://" + session["domain"]}
        validate_config(config)
        return config

    def configure(self, session, key):
        config = self.data / "config/config.yml"
        require(regular(config, 0) == (self.root / "config/config.example.yml").read_bytes(), "STATE_CHANGED")
        write_config_atomic(config, self.config(session, key))

    def confirm(self, session, stage):
        require(stage in ("setup", "apply", "secure", "platform"), "STATE_CHANGED")
        admin = session["admin"]
        require(ADMIN_USER_RE.fullmatch(admin) and admin != "root" and valid_domain(session["domain"])
                and session["host"] in usable_addresses(), "STATE_CHANGED")
        require(self.caller in ("root", admin), "WRONG_ACCOUNT")
        cfg = regular(self.data / "config/config.yml", 0)
        key, fingerprint = public_key(yaml.safe_load(cfg)["admin"]["human_ssh_public_key"])
        require(fingerprint == session["fingerprint"] and yaml.safe_load(cfg) == self.config(session, key),
                "STATE_CHANGED")
        automation, _ = public_key(regular(self.root.parent / ".ssh/id_ed25519.pub", 0).decode().strip())
        require(key != automation, "PUBLIC_KEY")
        inventory = regular(self.data / "config/hosts.yml", 0)
        if stage == "setup":
            require(inventory == (self.root / "ansible/inventories/example/hosts.yml").read_bytes()
                    and new_admin(admin), "STATE_CHANGED")
        else:
            expected = {"all": {"hosts": {"solo_vps": {"ansible_host": session["host"], "ansible_user": admin}}}}
            require(yaml.safe_load(inventory) == expected, "STATE_CHANGED")
            account = pwd.getpwnam(admin)
            home, uid = Path(account.pw_dir), account.pw_uid
            require(home == HOMES / admin and uid != 0, "STATE_CHANGED")
            require(source_digest(home / "solo-vps", uid) == session["identity"]["source"], "SOURCE_CHANGED")
            require(regular(home / DATA / "config/config.yml", uid) == cfg
                    and regular(home / DATA / "config/hosts.yml", uid) == inventory
                    and b"state=ready\n" in regular(home / DATA / ".admin-workspace", uid), "STATE_CHANGED")
        if stage in ("secure", "platform"):
            require(present(POLICY) and b"ssh_hardening=verified\n" in regular(HARDENED, 0), "STATE_CHANGED")
        else:
            require(not present(POLICY) and not present(HARDENED), "STATE_CHANGED")
        if stage != "platform":
            require(not present(COOLIFY), "EXISTING_PLATFORM")
        else:
            require(not any(present(COOLIFY / name) for name in (
                ".solo-vps-installing", ".solo-vps-upgrading"
            )), "REVIEW_OPERATION")
            marker = regular(COOLIFY / ".solo-vps-managed", 0).decode().splitlines()
            require({"managed_by=solo-vps", "localhost_user=" + admin,
                     "coolify_version=" + session["identity"]["coolify"]} <= set(marker), "STATE_CHANGED")

    def workspace(self, session):
        return HOMES / session["admin"] / "solo-vps"

    def run(self, session, stage, key=None):
        def before():
            require(self.identity() == session["identity"], "SOURCE_CHANGED")
            if stage == "setup":
                self.fresh()
                require(new_admin(session["admin"]) and session["host"] in usable_addresses(), "STATE_CHANGED")
            else:
                self.confirm(session, {"apply": "setup", "secure": "apply", "platform": "secure"}[stage])
            if stage in ("apply", "platform"):
                check_capacity()

        def after():
            if stage == "setup":
                self.configure(session, key)
            self.confirm(session, stage)

        admin = stage == "platform"
        self.guard.run(session, stage, self.workspace(session) if admin else self.root,
                       session["admin"] if admin else "root", before, after, self.log)

    def log(self):
        fd = os.open(LOG, os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        return os.fdopen(fd, "w+b")

    def verify(self, session, target):
        require(target in ("verify-ssh", "verify-coolify", "verify", "audit"), "STATE_CHANGED")
        with self.log() as log:
            result = subprocess.run(
                ["/usr/bin/sudo", "-n", "-H", "-u", session["admin"], "--",
                 "/usr/bin/make", "--no-print-directory", target],
                cwd=self.workspace(session), env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            )
            require(result.returncode == 0, "CHECK_" + target.upper().replace("-", "_"))
