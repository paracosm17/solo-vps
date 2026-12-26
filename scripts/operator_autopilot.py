"""Workstation executor for one short-lived, owner-signed operation."""
from contextlib import contextmanager
import fcntl
import http.client
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile
import time

from scripts import agent_guide
from scripts import operator_mini as mini
from scripts.mini_model import Blocked, HEX, digest, encode, need, unique

NAMESPACE = "solo-vps-autopilot-v1"
AUTHORITY = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config/solo-vps/autopilot"
LIFETIME = 900
ACTIVATE = "mini.activate-and-resume"
REPLACE = "mini.prepare-replacement"


def request(action, plan, *, lifetime=LIFETIME):
    need(action in (ACTIVATE, REPLACE) and 1 <= lifetime <= LIFETIME, "INVALID_SCOPE")
    now = int(time.time())
    return dict(schema=NAMESPACE, action=action, plan_id=plan, generation=1,
                operation=os.urandom(32).hex(), issued=now, expires=now+lifetime,
                executor=digest(Path(__file__).read_bytes()))


def verify_signature(key, raw, signature):
    parts = key.split()
    need(len(parts) in (2, 3) and parts[0] == b"ssh-ed25519" and len(key.splitlines()) == 1,
         "OWNER_KEY")
    with tempfile.TemporaryDirectory(prefix="solo-owner-") as tmp:
        signers = Path(tmp) / "allowed"
        sig = Path(tmp) / "signature"
        signers.write_bytes(b"owner " + parts[0] + b" " + parts[1] + b"\n")
        sig.write_bytes(signature)
        result = subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-f", signers,
                                 "-I", "owner", "-n", NAMESPACE, "-s", sig],
                                input=raw, capture_output=True, timeout=8, env={"PATH": "/usr/bin:/bin"})
        need(result.returncode == 0, "SIGNATURE_INVALID")


def publish(fd, name, data):
    """Publish a complete private receipt without replacing a prior one."""
    with os.fdopen(os.open(".", os.O_WRONLY | os.O_TMPFILE, 0o600, dir_fd=fd), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        os.link(f"/proc/self/fd/{stream.fileno()}", name, dst_dir_fd=fd, follow_symlinks=True)
    os.fsync(fd)


class Grant:
    def __init__(self, path, action):
        self.owner = AUTHORITY / "owner.pub"
        self.files = {file: mini.private(file, 8192)
                      for file in (self.owner, path, Path(str(path) + ".sig"))}
        raw = self.files[path]
        verify_signature(self.files[self.owner], raw, self.files[Path(str(path) + ".sig")])
        data = json.loads(raw, object_pairs_hook=unique)
        if action == REPLACE:
            need(isinstance(data.get("intent"), str) and HEX.fullmatch(data["intent"]), "INVALID_SCOPE")
        fields = set(data) - ({"intent"} if action == REPLACE else set())
        need(fields == {"schema", "action", "plan_id", "generation", "operation", "issued",
                           "expires", "executor"} and data["schema"] == NAMESPACE
             and data["action"] == action and action in (ACTIVATE, REPLACE)
             and type(data["generation"]) is int and data["generation"] == 1
             and all(isinstance(data[n], str) and HEX.fullmatch(data[n]) for n in ("operation", "plan_id"))
             and data["executor"] == digest(Path(__file__).read_bytes())
             and all(type(data[n]) is int for n in ("issued", "expires"))
             and 0 < data["expires"]-data["issued"] <= LIFETIME, "INVALID_SCOPE")
        self.data = data
        self.operation = data["operation"]
        self.plan = data["plan_id"]
        self.deadline = time.monotonic() + min(LIFETIME, data["expires"] - time.time())
        self.claim = AUTHORITY / (self.operation + ".claim")
        self.done = AUTHORITY / (self.operation + ".done")
        # A replacement claim binds the immutable intent. Each signed plan
        # additionally pins the current standby leaf and its own short window.
        scope = raw
        if action == REPLACE:
            scope = encode({k: v for k, v in data.items() if k not in ("issued", "expires", "plan_id")})
        self.binding = encode(dict(permit=digest(scope), owner=digest(self.files[self.owner])))
        self.lock = None
        self.check()

    def check(self):
        need(self.data["issued"] <= time.time() < self.data["expires"]
             and time.monotonic() < self.deadline, "PERMIT_EXPIRED")
        need(all(mini.private(path, 8192) == raw for path, raw in self.files.items()), "PERMIT_CHANGED")
        if self.lock is not None:
            need(os.path.samestat(os.fstat(self.lock), AUTHORITY.lstat())
                 and mini.private(self.claim) == self.binding, "COORDINATOR_LOST")

    def __call__(self, plan_id, operation):
        self.check()
        need(plan_id == self.plan and operation in (None, self.operation), "PERMIT_MISMATCH")
        need(self.lock is not None and not os.path.lexists(self.done), "PERMIT_USED")

    @contextmanager
    def acquire(self, *, pending, completed):
        self.check()
        fd = os.open(AUTHORITY, os.O_NOFOLLOW | os.O_RDONLY | os.O_DIRECTORY)
        try:
            info = os.fstat(fd)
            need(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, "COORDINATOR_UNSAFE")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Blocked("COORDINATOR_BUSY") from None
            self.check()
            if not os.path.lexists(self.claim):
                need(not pending and not completed and not os.path.lexists(self.done), "COORDINATOR_LOST")
                publish(fd, self.claim.name, self.binding)
            self.lock = fd
            self.check()
            finished = os.path.lexists(self.done)
            if finished:
                need(completed and mini.private(self.done) == self.binding, "PERMIT_USED")
            yield finished
            self.check()
            if not finished:
                publish(fd, self.done.name, self.binding)
        finally:
            self.lock = None
            os.close(fd)


def activate(profile, grant, *, hook=None):
    status = mini.execute(profile, "status")
    phase = status["reason_code"]
    need(phase in ("NOT_ACTIVE", "OK", "RESUME_REQUIRED") and status["plan_id"] == grant.plan
         and status.get("operation", grant.operation) == grant.operation, "PERMIT_MISMATCH")
    if phase == "OK":
        need(status["last_operation"] == grant.operation, "PERMIT_MISMATCH")
    waiting = phase == "RESUME_REQUIRED"
    with grant.acquire(pending=waiting, completed=phase == "OK") as finished:
        if phase == "OK":
            return dict(status, reason_code="NO_OP", coverage="REPEAT" if finished else "RECHECK")
        result = mini.execute(profile, "resume" if waiting else "apply",
                              grant.operation if waiting else grant.plan, mandate=grant, hook=hook)
        field = {"ACTIVE": "operation", "NO_OP": "last_operation"}.get(result["reason_code"])
        need(field and result.get(field) == grant.operation and result.get("plan_id") == grant.plan,
             "PERMIT_MISMATCH")
        return result


def command(args):
    write = args.action in ("run", "recover")
    try:
        need(write == bool(args.permit), "PERMIT_REQUIRED")
        if args.action in ("replacement-plan", "replacement-status", "recover"):
            from scripts import operator_replacement
            result = operator_replacement.execute(args.profile, args.action, Grant(args.permit, REPLACE) if write else None)
        elif args.action == "run":
            result = activate(args.profile, Grant(args.permit, ACTIVATE))
        else:
            result = mini.execute(args.profile, args.action)
            if result["reason_code"] == "READY":
                result["permit"] = request(ACTIVATE, result["plan_id"])
            if args.action == "preview":
                result.update(coverage="SIMULATED", authority="NONE")
    except Blocked as exc:
        result = dict(reason_code=str(exc), request_ok=False)
    except (ValueError, TypeError, KeyError, RecursionError, IndexError, AttributeError,
            OSError, subprocess.SubprocessError, http.client.HTTPException):
        result = dict(reason_code="CHECK_INPUT_OR_CONNECTION", request_ok=False)
    if args.action == "status" and "completed" not in result:
        mini.partial_status(args.profile, result)
    ok = result.setdefault("request_ok", True)
    result.update(schema="solo-vps.autopilot.v1", exit_code=0 if ok else 2, read_only=not write,
                  node_guide=agent_guide.reference())
    if not ok:
        result.setdefault("next_action", "CHECK_STATUS" if write else "REVIEW")
    print(encode(result).decode())
    return result["exit_code"]
