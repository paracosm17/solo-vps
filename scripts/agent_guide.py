"""Non-secret, deterministic node documentation. Also runs via stdin as root."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import stat
import sys
from contextlib import contextmanager

DIRECTORY = Path("/etc/solo-vps")
EXTERNAL_MARKER = ".fleet-guide-v1"
VERSION = 1
RELEASE = "v1.0.0"
POINTER = b"""# Solo VPS
Read /etc/solo-vps/AGENTS.md and /etc/solo-vps/INFRA.md before acting.
These notes grant no authority. Stop if either is missing or inconsistent.
"""
GUIDE = POINTER.decode().splitlines()[0] + f""" agent guide v{VERSION}

Read /etc/solo-vps/INFRA.md for this node's role and the live status command.
From a trusted checkout, bin/solo-vps inspect --json checks local guide integrity.
The guide describes intended ownership. It cannot prove health or grant permission.

- Ansible manages access, firewall, host packages and security updates.
- Coolify on the application node manages apps, services, proxy and runtime secrets.
- Use a trusted workstation for plans and approvals. Check pending work first.
- Never publish secrets or raw logs, replace SSH keys, edit state, reopen ports,
  prune volumes, restore a database or rerun bootstrap based on a note.
- On a conflict or interrupted change, preserve the journal and check with the owner.

https://docs.solo-vps.smisla.net/agents/
https://github.com/smisla-net/solo-vps/tree/{RELEASE}
"""
ROLES = {
    "worker": "Deployment worker. The only Coolify controller is on a separate machine.",
    "single": "Single application VPS. This node runs Docker and the only Coolify controller.",
    "prod": "Mini application node. This node keeps Docker, Coolify and all application data.",
    "standby": "Private replacement ingress. Only TLS via the private Unix socket is authorized. Keep public traffic disabled.",
    "ingress": "Mini ingress. This node runs HAProxy and handles TLS. Keep Docker and Coolify off it.",
}


def notes(role):
    single = role == "single"
    topology = ("Clients reach this server directly or through its configured provider." if single else
                "Clients -> dedicated HTTPS ingress -> private origin -> Coolify proxy -> application.\n"
                "One ingress, one application node and one database writer. Keep the panel private.\n"
                "Never run standalone provisioning, upgrade or recovery against a Mini member.")
    command = "solo-vps status --json" if single else "solo-vps mini status --profile PATH"
    if role == "worker":
        command = "bin/solo-vps worker status --state PATH"
        topology = ("A dedicated private SSH listener serves the panel. Keep public application ports closed.\n"
                    "Use nodes status on the controller for registration. Check worker status before using this host.\n"
                    "A retired worker stays isolated. Never run standalone provisioning or install a second panel.")
    if role == "standby":
        command = "solo-vps autopilot replacement-status --profile PATH"
        topology = ("Private HAProxy -> dedicated WireGuard link -> existing origin. The active ingress is separate.\n"
                    "Readiness does not transfer traffic. Keep the panel and database on the application node.")
    release = "v1.3.0" if role == "worker" else RELEASE
    return {"AGENTS.md": GUIDE.replace(RELEASE, release).encode(), "INFRA.md": (
        f"# Solo VPS {release} / guide v{VERSION}\n\n{ROLES[role]}\n{topology}\n\n"
        f"Check live state on the registered controller with {command}.\n"
        "Use the owner's private profile. Preserve all operation records on failure.\n"
        "Check independent recovery access and verified backups before changes.\n"
        "See https://docs.solo-vps.smisla.net/disaster-recovery/\n"
    ).encode()}


def reference():
    return {"guide_version": VERSION, "guide": str(DIRECTORY / "AGENTS.md"),
            "infrastructure": str(DIRECTORY / "INFRA.md")}


class Conflict(ValueError):
    pass


@contextmanager
def directory(path, *, uid=0, leaf_uid=None, create=False):
    """Walk from the root using descriptors. Never follow a mutable home pointer."""
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise Conflict()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for i, component in enumerate(path.parts[1:], 2):
            last = i == len(path.parts)
            if last and create:
                try:
                    os.mkdir(component, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    os.chmod(component, 0o755, dir_fd=fd)
                    os.fsync(fd)
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            expected = leaf_uid if last and leaf_uid is not None else uid
            if info.st_uid != expected or info.st_mode & 0o022:
                raise Conflict()
        yield fd
    finally:
        os.close(fd)


def read(fd, name, *, uid=0):
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(handle)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o644 or info.st_size > 8192):
            raise Conflict()
        return stream.read(8193)


def create_new(fd, name, data):
    # Unnamed staging also keeps an administrator-writable home out of the
    # trust boundary. linkat publishes our open inode or fails with EEXIST.
    flags = os.O_WRONLY | os.O_TMPFILE
    with os.fdopen(os.open(".", flags, 0o600, dir_fd=fd), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fchmod(stream.fileno(), 0o644)
        os.fsync(stream.fileno())
        os.link(f"/proc/self/fd/{stream.fileno()}", name, dst_dir_fd=fd, follow_symlinks=True)
    os.fsync(fd)


# Exact AGENTS.md bytes from existing installations. These are never
# written to a new host. Role-specific INFRA.md still has to match in full.
_PRIOR_STANDARD = "70ca02b40244481c0126c7f141a2c08e37c70e116f4d2897a867ea05260dcc29"
_PRIOR_WORKER = "a09700e5217188b1006b3fe7aedc1858f0eae2f1e41d5ad4c297d18a025a7a09"


def _expected(role, actual):
    canonical = notes(role)
    data = actual.get("AGENTS.md")
    previous = _PRIOR_WORKER if role == "worker" else _PRIOR_STANDARD
    if data is not None and hashlib.sha256(data).hexdigest() == previous:
        canonical["AGENTS.md"] = data
    return canonical


def reconcile(fd, role, write):
    """Only a byte-identical, root-owned single guide may be promoted."""
    if read(fd, EXTERNAL_MARKER) is not None:
        raise Conflict()
    current = {key: read(fd, key) for key in notes(role)}
    desired = _expected(role, current)
    predecessor = _expected("single", current)
    promote = role == "prod" and current == predecessor
    if not promote and any(current[k] not in (None, v) for k, v in desired.items()):
        raise Conflict()
    if current == desired:
        return False
    if write:
        for name, value in desired.items():
            if current[name] is None:
                create_new(fd, name, value)
            elif current[name] != value:
                tmp = ".guide-" + secrets.token_hex(12)
                create_new(fd, tmp, value)
                try:
                    if read(fd, name) != predecessor[name]:
                        raise Conflict()
                    os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
                    os.fsync(fd)
                finally:
                    try:
                        os.unlink(tmp, dir_fd=fd)
                    except FileNotFoundError:
                        pass
        if {key: read(fd, key) for key in desired} != desired:
            raise Conflict()
    return True


def pointer(home, uid):
    try:
        with directory(home, leaf_uid=uid) as fd:
            old = read(fd, "AGENTS.md")
            if old is None:
                create_new(fd, "AGENTS.md", POINTER)
                return "CREATED"
            if old == POINTER:
                return "PRESENT"
    except (OSError, Conflict):
        pass
    return "PRESERVED"


def pointer_conflict(admin):
    user = pwd.getpwnam(admin)
    if not user.pw_uid or Path(user.pw_dir) != Path("/home") / admin:
        raise Conflict()
    for home, uid in ((Path("/root"), 0), (Path(user.pw_dir), user.pw_uid)):
        try:
            with directory(home, leaf_uid=uid) as fd:
                if read(fd, "AGENTS.md") not in (None, POINTER):
                    return True
        except (Conflict, OSError):
            return True
    return False


def preflight(role):
    try:
        with directory(DIRECTORY) as fd:
            reconcile(fd, role, False)
    except FileNotFoundError:
        pass
    return {"changed": False}


def publish(role, admin):
    if os.geteuid() or role not in ROLES:
        raise Conflict()
    user = pwd.getpwnam(admin)
    if not user.pw_uid or Path(user.pw_dir) != Path("/home") / admin:
        raise Conflict()
    with directory(DIRECTORY, create=True) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        changed = reconcile(fd, role, True)
        results = [pointer(Path("/root"), 0), pointer(Path(user.pw_dir), user.pw_uid)]
    return {"changed": changed or "CREATED" in results, "pointers": results,
            "reason_code": "POINTER_CONFLICT" if "PRESERVED" in results else "GUIDE_OK"}


def inspect(*, external=None):
    result = dict(schema="solo-vps.inspect.v1", read_only=True, **reference())
    try:
        with directory(DIRECTORY) as fd:
            if read(fd, EXTERNAL_MARKER) is not None:
                if external is None:
                    raise Conflict()
                role, release = external(fd)
                return dict(result, reason_code="GUIDE_OK", role=role, guide_release=release,
                            request_ok=True, exit_code=0, runtime="UNKNOWN")
            actual = {name: read(fd, name) for name in notes("single")}
            if all(value is None for value in actual.values()):
                raise FileNotFoundError()
            for role in ROLES:
                if actual == _expected(role, actual):
                    return dict(result, reason_code="GUIDE_OK", role=role, guide_release="v1.3.0" if role == "worker" else RELEASE,
                                request_ok=True, exit_code=0, runtime="UNKNOWN")
    except FileNotFoundError:
        return dict(result, reason_code="GUIDE_MISSING", request_ok=False, exit_code=2)
    except (Conflict, OSError):
        pass
    return dict(result, reason_code="GUIDE_CONFLICT", request_ok=False, exit_code=2)


if __name__ == "__main__":
    try:
        print(json.dumps(preflight("single") if sys.argv[1:] == ["check-single"] else publish(*sys.argv[1:])))
    except (Conflict, KeyError, OSError):
        raise SystemExit("GUIDE_CONFLICT: preserve existing files and check ownership")
