"""Local trust boundary for Solo MCP. Only the operator controls this directory."""
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

NAMESPACE = "solo-vps-mcp-application-v1"
SCHEMA = "solo-vps.mcp.v1"
OP = r"[0-9a-f]{32}"
UID = r"[a-zA-Z0-9_-]{6,80}"
LABEL = r"[a-z][a-z0-9-]{1,39}"
DIGEST = r"sha256:[0-9a-f]{64}"
REPO = r"(?:[a-z0-9]+(?:-[a-z0-9]+)*\.)+[a-z]{2,63}(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*){2,}"
ENV = {"LANG": "C", "PATH": "/usr/bin:/bin"}


class Refused(Exception):
    """Only literal, local reason codes may cross the process boundary."""


def need(test, code="INVALID_INPUT"):
    if not test:
        raise Refused(code)


def match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) is not None


def unique(items):
    result = dict(items)
    need(len(result) == len(items))
    return result


def decode(raw):
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique, parse_constant=lambda _: need(False))


def encode(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def digest(data):
    return hashlib.sha256(encode(data)).hexdigest()


def now():
    return int(time.time())


def public(raw):
    parts = raw.decode("ascii").strip().split()
    need(len(parts) >= 2 and parts[0] == "ssh-ed25519")
    decoded = base64.b64decode(parts[1], validate=True)
    need(len(decoded) == 51 and decoded.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"))
    return " ".join(parts[:2])


def private(path, directory=False):
    st = path.lstat()
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == (0o700 if directory else 0o600)
         and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1),
         "PRIVATE_STATE_REQUIRED")
    return st


def check_path(root):
    need(root.is_absolute() and root.resolve() == root and root != Path.home(), "PRIVATE_STATE_REQUIRED")
    for p in (root, *root.parents):
        if not p.exists():
            continue
        st = p.lstat()
        need(st.st_uid in (Path("/").stat().st_uid, os.geteuid()) and stat.S_ISDIR(st.st_mode)
             and (not st.st_mode & 0o022 or (st.st_uid == Path("/").stat().st_uid and st.st_mode & stat.S_ISVTX))
             and not os.path.lexists(p/".git"), "PRIVATE_STATE_REQUIRED")


class Store:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def lock(self, create=False):
        check_path(self.path)
        if create:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.path.exists():
            yield
            return
        private(self.path, True)
        fd = os.open(self.path, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused("OPERATION_ACTIVE") from None
            self.fd = fd
            yield
        finally:
            os.close(fd)

    def exists(self, name):
        return os.path.lexists(self.path / name)

    def read(self, name):
        path = self.path / name
        before = private(path)
        need(before.st_size <= 65536, "CHECK_STATE")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            need(os.path.samestat(before, os.fstat(fd)), "CHECK_STATE")
            return stream.read(65537)

    def get(self, name, default=None):
        return decode(self.read(name)) if self.exists(name) else default

    def put(self, name, value):
        if self.exists(name):
            private(self.path / name)
        fd, tmp = tempfile.mkstemp(dir=self.path)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(value if type(value) is bytes else encode(value))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path / name)
            os.fsync(self.fd)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def plan(self, op):
        need(match(OP, op))
        plan = self.get(op + ".json")
        need(plan and plan["operation"] == op and plan["schema"] == SCHEMA, "UNKNOWN_OPERATION")
        return plan

    def authorize(self, plan):
        op = plan["operation"]
        need(self.get("latest") == {"operation": op, "sha256": digest(plan)}
             and not self.exists(op + ".revoked"), "REVOKED")
        need(plan["issued"] <= now() < plan["expires"] <= plan["issued"] + 600, "EXPIRED")
        need(self.exists(op + ".json.sig"), "OWNER_SIGNATURE_REQUIRED")
        self.verify(plan, self.read(op + ".json.sig"))
        need(now() < plan["expires"] and not self.exists(op + ".revoked"), "EXPIRED")

    def verify(self, plan, signature):
        signer = public(self.read("owner.pub"))
        need(digest(signer) == plan["owner"], "REPLAN")
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            file = Path(tmp) / "allowed"
            file.write_text("owner " + signer + "\n")
            sig = Path(tmp) / "signature"
            sig.write_bytes(signature)
            result = subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-I", "owner",
                                     "-f", file, "-n", NAMESPACE, "-s", sig],
                                    input=encode(plan), capture_output=True, timeout=5, env=ENV)
        need(result.returncode == 0, "INVALID_SIGNATURE")

    def active(self):
        pointer = self.get("active")
        if pointer is None:
            return None
        op = pointer["operation"]
        need(match(OP, op), "CHECK_STATE")
        row = self.get(op + ".receipt")
        need(row and row["operation"] == op, "CHECK_STATE")
        return row
