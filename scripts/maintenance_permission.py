"""Local approval for one OS security transaction. Only a root executor reads this file."""
from contextlib import contextmanager
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import time

from scripts.maintenance_packages import SECURITY, VERSION
from scripts.existing_common import HEX, Stop, decode, digest, encode, lock, read, require, save, same_directory

ROOT = Path(__file__).resolve().parents[1]
EXECUTOR = Path("/opt/solo-vps-agent")
OWNER = Path("/etc/solo-vps-agent/owner.pub")
HOME = Path("/var/lib/solo-vps-agent")
BOOT = Path("/proc/sys/kernel/random/boot_id")
NAMESPACE = "solo-vps-ubuntu-v1"
ACTION = "ubuntu.install-security-plan"
ACTIONS = {"ubuntu": (NAMESPACE, ACTION), "debian": ("solo-vps-debian-v1", "debian.install-security-plan")}
LIMIT = 900
PHASES = {"REQUESTED", "READY", "ADMITTED", "CHECKED", "DONE", "REVOKED", "CANCELLED"}
FINAL = {"DONE", "REVOKED", "CANCELLED"}
REQUEST = {"schema", "action", "owner", "target", "boot", "executor", "operation", "plan_id", "generation",
           "agent", "uid", "issued", "expires", "uptime", "duration", "packages", "exclusive", "restore_tested"}
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}


def protected(path, *, folder=False):
    require(path.is_absolute() and path.resolve(strict=True) == path, "UNTRUSTED_EXECUTOR")
    for item in (path, *path.parents):
        st = item.lstat()
        kind = stat.S_ISDIR if item != path or folder else stat.S_ISREG
        require(kind(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022, "UNTRUSTED_EXECUTOR")
        if kind == stat.S_ISREG:
            require(st.st_nlink == 1 and st.st_size < 4 << 20, "UNTRUSTED_EXECUTOR")


def implementation():
    require(ROOT == EXECUTOR, "FIXED_EXECUTOR_REQUIRED")
    protected(ROOT, folder=True)
    files = []
    for folder in ("scripts", "ansible/module_utils", "templates/portable", "config"):
        root = ROOT / folder
        protected(root, folder=True)
        for item in sorted(root.iterdir()):
            if item.suffix in (".py", ".yml", ".yaml", ".sql", ".sh"):
                protected(item)
                files.append([str(item.relative_to(ROOT)), digest(item.read_bytes())])
    return digest(encode(files))


def verifier():
    protected(OWNER)
    key = read(OWNER, 4096)
    parts = key.split()
    require(len(key.splitlines()) == 1 and len(parts) in (2, 3) and parts[0] == b"ssh-ed25519"
            and re.fullmatch(rb"[A-Za-z0-9+/]{68}", parts[1]), "OWNER_KEY")
    return b" ".join(parts[:2])


def verify(key, raw, signature, namespace):
    require(0 < len(signature) <= 4096 and signature.startswith(b"-----BEGIN SSH SIGNATURE-----\n"),
            "SIGNATURE_INVALID")
    # Use anonymous descriptors for the public signer and the detached signature.
    with os.fdopen(os.memfd_create("allowed", os.MFD_CLOEXEC), "w+b") as allowed, \
            os.fdopen(os.memfd_create("signature", os.MFD_CLOEXEC), "w+b") as signed:
        for f, content in ((allowed, b"owner " + key + b"\n"), (signed, signature)):
            f.write(content)
            f.seek(0)
        a, b = allowed.fileno(), signed.fileno()
        result = subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-f", f"/proc/self/fd/{a}",
                                 "-I", "owner", "-n", namespace, "-s", f"/proc/self/fd/{b}"],
                                input=raw, pass_fds=(a, b), cwd="/", env=ENV, timeout=8,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    require(result.returncode == 0, "SIGNATURE_INVALID")


def agent_uid(name):
    require(re.fullmatch("[a-z_][a-z_0-9-]{0,30}", name) and name != "ops", "AGENT_USER")
    import grp
    user = pwd.getpwnam(name)
    groups = {grp.getgrgid(g).gr_name for g in os.getgrouplist(name, user.pw_gid)}
    require(user.pw_name == name and 1000 <= user.pw_uid < 65534 and pwd.getpwuid(user.pw_uid).pw_name == name
            and not groups.intersection({"root", "adm", "sudo", "docker", "lxd", "disk", "libvirt"}),
            "AGENT_USER")
    return user.pw_uid


def now():
    return int(time.time()), int(time.clock_gettime(time.CLOCK_BOOTTIME))


def live(request):
    wall, boot = now()
    require(request["boot"] == BOOT.read_text().strip(), "NEW_BOOT")
    require(request["issued"] <= wall < request["expires"]
            and request["uptime"] <= boot < request["uptime"] + request["duration"], "PERMIT_EXPIRED")


def component(request):
    for distro, pair in ACTIONS.items():
        if (request["schema"], request["action"]) == pair:
            return distro
    raise Stop("PERMIT_RECORD")


def check_record(row):
    require(isinstance(row, dict) and set(row) == {"request", "phase", "signature", "installer"}
            and row["phase"] in PHASES, "PERMIT_RECORD")
    req = row["request"]
    require(isinstance(req, dict) and set(req) == REQUEST and component(req) in ACTIONS
            and req["exclusive"] is True and req["restore_tested"] is True
            and all(HEX.fullmatch(req[k]) for k in ("operation", "plan_id", "owner", "target", "executor"))
            and all(type(req[k]) is int for k in ("generation", "uid", "issued", "expires", "uptime", "duration"))
            and 0 < req["duration"] <= LIMIT and req["duration"] == req["expires"] - req["issued"]
            and req["generation"] > 0 and req["uid"] > 0 and isinstance(req["packages"], list)
            and isinstance(req["agent"], str) and isinstance(req["boot"], str)
            and 0 < len(req["packages"]) <= len(SECURITY), "PERMIT_RECORD")
    seen = set()
    for item in req["packages"]:
        require(isinstance(item, dict)
                and set(item) == {"name", "installed", "target", "architecture", "bytes", "sha256"}
                and item["name"] in SECURITY and item["name"] not in seen
                and VERSION.fullmatch(item["installed"]) and VERSION.fullmatch(item["target"])
                and item["architecture"] in ("amd64", "all") and HEX.fullmatch(item["sha256"])
                and type(item["bytes"]) is int and 0 < item["bytes"] <= 512 * 1024**2, "PERMIT_RECORD")
        seen.add(item["name"])
    require(isinstance(row["signature"], str) and len(row["signature"]) <= 4096
            and (row["phase"] in ("REQUESTED", "REVOKED") or row["signature"]), "PERMIT_RECORD")
    if row["phase"] in ("CHECKED", "DONE"):
        require(row["installer"] in ("SUCCESS", "FAILED", "UNKNOWN"), "PERMIT_RECORD")
    else:
        require(row["installer"] is None, "PERMIT_RECORD")
    return row


def current():
    file = HOME / "permission.json"
    if not os.path.lexists(file):
        return None
    raw = read(file, 65536)
    row = check_record(decode(raw))
    require(encode(row) == raw, "PERMIT_RECORD")
    return row


def privileged():
    require(os.geteuid() == os.getuid() == 0, "ON_VPS_ROOT_REQUIRED")


@contextmanager
def locked():
    privileged()
    protected(HOME, folder=True)
    with lock(HOME) as fd:
        # The previous process might have exited after replace but before
        # syncing the directory. Even an idempotent CHECKED must be durable
        # before its host lease can be released.
        same_directory(HOME, fd)
        try:
            os.fsync(fd)
        except OSError:
            raise Stop("PERMIT_NOT_DURABLE") from None
        same_directory(HOME, fd)
        yield fd, current()


def store(fd, previous, row):
    same_directory(HOME, fd)
    require(current() == previous, "PERMIT_CHANGED")
    raw = encode(check_record(row))
    require(len(raw) <= 65536, "PERMIT_RECORD")
    save(HOME / "permission.json", raw, previous=encode(previous) if previous else None)
    same_directory(HOME, fd)
    os.fsync(fd)
    require(current() == row, "PERMIT_CHANGED")
    return row


def target(plan):
    require(plan["component"] in ACTIONS, "ACTION_NOT_ALLOWED")
    return digest(encode([plan[k] for k in ("machine", "installation", "session")]))


def prepare(plan, actor, lifetime):
    target_id = target(plan)
    namespace, action = ACTIONS[plan["component"]]
    need_id = agent_uid(actor)
    code = implementation()
    owner = digest(verifier())
    require(0 < lifetime <= LIMIT and plan["changes"], "WINDOW_REQUIRED")
    require(plan["boot"] == BOOT.read_text().strip(), "NEW_BOOT")
    with locked() as (fd, old):
        if old:
            require(old["phase"] in FINAL, "REVIEW_PREVIOUS_PERMISSION")
            require(old["request"]["owner"] == owner and old["request"]["target"] == target_id
                    and component(old["request"]) == plan["component"],
                    "OWNER_OR_TARGET_CHANGED")
        wall, boot = now()
        req = dict(schema=namespace, action=action, owner=owner, target=target_id,
                   boot=plan["boot"], executor=code, operation=os.urandom(32).hex(),
                   plan_id=digest(encode(plan)), generation=old["request"]["generation"] + 1 if old else 1,
                   agent=actor, uid=need_id, issued=wall, expires=wall + lifetime,
                   uptime=boot, duration=lifetime, packages=plan["changes"],
                   exclusive=True, restore_tested=True)
        store(fd, old, dict(request=req, phase="REQUESTED", installer=None, signature=""))
        return dict(reason_code="SIGNATURE_REQUIRED", request=req, changes=1, live_probe=True)


def identify(row, operation):
    require(row is not None, "PERMIT_MISSING")
    require(row["request"]["operation"] == operation, "PERMIT_MISMATCH")
    return row["request"]


def historical_signature(row):
    """Owner accounting only. The old executor and agent may no longer exist."""
    req = row["request"]
    key = verifier()
    require(req["owner"] == digest(key), "PERMIT_DRIFT")
    verify(key, encode(req), row["signature"].encode("ascii"), ACTIONS[component(req)][0])


def signed(row, *, active=True):
    req = row["request"]
    require(req["executor"] == implementation(), "PERMIT_DRIFT")
    require(req["uid"] == agent_uid(req["agent"]), "AGENT_USER_CHANGED")
    historical_signature(row)
    if active:
        live(req)
    return req


def authorize(operation, raw):
    require(0 < len(raw) <= 4096, "SIGNATURE_INVALID")
    with locked() as (fd, row):
        identify(row, operation)
        require(row["phase"] in ("REQUESTED", "READY"), "NOT_PENDING")
        candidate = dict(row, phase="READY", signature=raw.decode("ascii"))
        signed(candidate)
        if row["phase"] == "READY":
            require(candidate == row, "PERMIT_CHANGED")
            return summary(row, "NO_OP")
        return summary(store(fd, row, candidate), "AUTHORIZED", 1)


def revoke(operation):
    # This independent lock never encloses an APT operation or a Docker probe.
    with locked() as (fd, row):
        identify(row, operation)
        if row["phase"] == "REVOKED":
            return summary(row, "NO_OP")
        require(row["phase"] in ("REQUESTED", "READY"), "ALREADY_ADMITTED")
        return summary(store(fd, row, dict(row, phase="REVOKED")), "REVOKED", 1)


def expected(row, op, plan):
    req = identify(row, op)
    require(component(req) == plan["component"] and req["plan_id"] == digest(encode(plan)) and req["boot"] == plan["boot"]
            and req["target"] == target(plan) and req["packages"] == plan["changes"], "PERMIT_MISMATCH")
    return req


def check(row, op, plan):
    expected(row, op, plan)
    require(row["phase"] == "READY", "NOT_AUTHORIZED")
    signed(row)


@contextmanager
def admission(op, job):
    # Called only inside the existing package lease. Serialize the durable
    # admission point with revoke, never hold this lock throughout installation.
    if not op:
        yield lambda: None
        return
    with locked() as (fd, row):
        check(row, op, job["plan"])
        def consent():
            # The package reservation must already be durable. A failure
            # here leaves an ARMED job for an explicit administrator cancel.
            require(row == current(), "PERMIT_CHANGED")
            live(row["request"])
            store(fd, row, dict(row, phase="ADMITTED"))
        yield consent


def outcome(job, *, released):
    """Make the result durable on both sides of releasing the package lease."""
    op = job.get("permission")
    if not op:
        return
    with locked() as (fd, row):
        expected(row, op, job["plan"])
        if job["state"] == "CANCELLED":
            require(row["phase"] in ("READY", "REVOKED", "ADMITTED", "CANCELLED"), "PERMIT_MISMATCH")
            updated = dict(row, phase="CANCELLED")
        else:
            require(job["state"] == "VERIFIED", "VERIFY_REQUIRED")
            require(row["phase"] in (("CHECKED", "DONE") if released else ("ADMITTED", "CHECKED")),
                    "PERMIT_MISMATCH")
            require(not row["installer"] or row["installer"] == job["installer"], "INSTALLER_MISMATCH")
            updated = dict(row, phase="DONE" if released else "CHECKED", installer=job["installer"])
        if updated != row:
            store(fd, row, updated)


def accounted(job):
    # An administrator may start another transaction only after the last
    # verified grant's post-release receipt has reached a terminal state.
    if not job or job["state"] != "VERIFIED" or not job.get("permission"):
        return
    with locked() as (_, row):
        require(row is not None, "PERMIT_MISSING")
        if row["request"]["operation"] == job["permission"]:
            expected(row, job["permission"], job["plan"])
            require(row["phase"] == "DONE" and row["installer"] == job["installer"], "REVIEW_BOTH_RECORDS")


def summary(row, reason=None, changes=0):
    phase = row["phase"]
    req = row["request"]
    result = dict(phase=phase, operation=req["operation"], generation=req["generation"],
                  plan_id=req["plan_id"], expires=req["expires"], packages=len(req["packages"]),
                  installer=row["installer"], changes=changes, live_probe=False)
    if phase in ("REQUESTED", "READY"):
        try:
            live(req)
        except Stop as exc:
            return dict(result, reason_code=str(exc), next_action="REVOKE", exit_code=2)
    action = {"REQUESTED": "AUTHORIZE_OR_REVOKE", "READY": "RUN", "REVOKED": "REVIEW_PLAN",
              "CANCELLED": "REVIEW_PLAN", "ADMITTED": "RECONCILE", "CHECKED": "CHECK_RESERVATION",
              "DONE": "VERIFY_APPLICATION"}
    result.update(reason_code=reason or phase, next_action=action[phase])
    if phase == "DONE" and row["installer"] != "SUCCESS":
        result.update(exit_code=2, next_action="REVIEW_INSTALLER")
    return result
