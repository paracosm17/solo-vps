"""Short-lived privileged handler on a pinned host, with a persistent application gate."""
import base64
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tempfile
import time

from scripts import portable_files as files, portable_model as model, portable_service as service, worker_model
from scripts.existing_common import HEX, Stop, decode, digest, encode, require
from scripts.portable_database import Database
from scripts.portable_init import BASE, protected, sync

RESERVE = Path("/var/lib/solo-vps/operation-guard/reservation.json")


def platform_state(stable, fd):
    guard = stable.guard
    names = set(os.listdir(fd)) - {".reservation.json.lock"}
    raw = Path("/etc/machine-id").read_bytes()
    if names == {"reservation.json"}:
        row = decode(guard.read_private(fd, RESERVE.name, 0))
        require(HEX.fullmatch(row["membership"]) and row["generation"] > 0
                and worker_model.record(row, row["membership"], digest(raw.strip())) in ("READY", "PAUSED")
                and row["pending"] is None, "HOST_BUSY")
    else:
        require(names in ({"setup.json", "setup.log", "stable.json"}, {"recovered.json", "stable.json"}),
                "HOST_BUSY")
        lease = stable.Lease(fd, RESERVE, 0, False)
        release = stable.active_release(lease.active, lease.session, "4.7.10", lease.active["artifacts"])
        require(stable.setup.stable_system(lease.session, platform.freedesktop_os_release(), platform.machine())
                and lease.session["identity"]["machine"] == digest(raw) and release["version"] == "4.7.13"
                and not lease.job and not lease.operation, "HOST_BUSY")


@contextmanager
def platform_lock(stable, write):
    """Use the same inode as host writers. Other owners still require a maintenance window."""
    guard = stable.guard
    try:
        with guard._reservation_directory(RESERVE, 0) as (_, fd):
            with guard._reservation_lock(fd, RESERVE.name, 0, exclusive=write, create=False):
                try:
                    platform_state(stable, fd)
                except (KeyError, IndexError, AttributeError, ValueError, TypeError):
                    raise Stop("HOST_BUSY") from None
                yield
    except guard.GuardError:
        raise Stop("HOST_BUSY") from None


def root_file(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        st = os.fstat(file.fileno())
        require(st.st_uid == 0 and st.st_nlink == 1 and stat.S_ISREG(st.st_mode)
                and stat.S_IMODE(st.st_mode) == 0o644 and st.st_size <= 16384, "GATE_DRIFT")
        return file.read(16385)


def durable_gate(path):
    """Never let another host act on an unflushed rename after an interrupted RPC."""
    protected(path.parent)
    raw = root_file(path)
    row = model.validate(decode(raw))
    require(raw == encode(row), "GATE_DRIFT")
    # write_gate syncs the file before replacing it. A crash just after
    # replace can leave the two directory entries visible only in cache.
    try:
        sync(path.parent)
        sync(path.parent.parent)
    except OSError:
        raise Stop("GATE_NOT_DURABLE") from None
    require(root_file(path) == raw, "GATE_CHANGED")
    return row


def write_gate(path, old, new):
    model.validate(new)
    temp = tempfile.NamedTemporaryFile(dir=path.parent.parent, delete=False)
    try:
        with temp:
            temp.write(encode(new))
            temp.flush()
            os.fchmod(temp.fileno(), 0o644)
            os.fsync(temp.fileno())
        require(root_file(path) == encode(old), "GATE_CHANGED")
        os.replace(temp.name, path)
        sync(path.parent)
        sync(path.parent.parent)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def host_system():
    release = platform.freedesktop_os_release()
    actual = tuple(release.get(k) for k in ("ID", "VERSION_ID", "VERSION_CODENAME"))
    name = next((name for name, fields in worker_model.SYSTEMS.items() if fields == actual), None)
    require(os.geteuid() == 0 and platform.machine() == "x86_64" and name is not None, "UNSUPPORTED_HOST")
    result = subprocess.run(["/usr/bin/dpkg", "--print-architecture"], capture_output=True, check=True,
                            timeout=10, stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    require(result.stdout == b"amd64\n", "UNSUPPORTED_HOST")
    return name


def machine(profile, side):
    require(model.system(profile, side) == host_system(), "UNSUPPORTED_HOST")
    raw = Path("/etc/machine-id").read_bytes().strip()
    saved = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()[:2]
    require(re.fullmatch(rb"[0-9a-f]{32}", raw) and int(raw, 16)
            and " ".join(saved) == profile[side]["ssh_host_key"], "HOST_IDENTITY")
    return digest(raw), digest(Path("/proc/sys/kernel/random/boot_id").read_bytes())


class Host:
    def __init__(self, home, req):
        self.home = home
        self.gate = home / "gate"
        self.data = home / "files/data"
        self.state = self.gate / "state.json"
        self.spec = req["profile"]
        self.side = req["side"]
        self.static = req["templates"]
        self.machine, self.boot = machine(self.spec, self.side)
        self.row = durable_gate(self.state)
        self.web, self.database, self.storage, self.command, self.addresses = self.inspect()
        self.db = Database(self.database)
        self.deployment = digest(encode([self.storage, self.db.identity()]))
        self.runtime = digest(encode([self.web, self.database]))

    def inspect(self):
        protected(self.gate)
        protected(self.home / "files")
        require(set(os.listdir(self.gate)) == {"lease", "state.json", "role.sql", "runner.py", "postgres.sh"}
                and set(os.listdir(self.home / "files")) <= {"data"}, "EXTRA_FILES")
        for name in ("lease", "runner.py", "role.sql", "postgres.sh"):
            require(digest(root_file(self.gate / name)) in self.static[name], "GATE_DRIFT")
        return service.inspect(self.spec, self.side, self.home)

    def check_deployment(self):
        require(self.inspect() == (self.web, self.database, self.storage, self.command, self.addresses), "DEPLOYMENT_CHANGED")
        require(root_file(self.state) == encode(self.row), "GATE_CHANGED")

    def directory(self, owner):
        st = self.data.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == st.st_gid == owner
                and stat.S_IMODE(st.st_mode) == 0o700, "FILE_OWNERSHIP")

    def ownership(self, uid):
        st = self.data.lstat()
        require(st.st_uid in (0, model.UID), "FILE_OWNERSHIP")
        self.directory(st.st_uid)
        os.chown(self.data, uid, uid, follow_symlinks=False)
        sync(self.data)
        self.directory(uid)

    def snapshot(self):
        self.directory(0)
        require(not self.db.check() and not self.db.empty(), "DATABASE_NOT_FENCED")
        snapshot, size = files.scan(self.data)
        db = self.db.signature()
        return dict(files=snapshot, db=db, size=size, proof=files.proof(db, snapshot))

    def inspect_state(self, *, delay=0):
        status = self.row["phase"]
        login = self.db.check()
        service.database_endpoint(self.web, self.addresses)
        if status in model.OPEN:
            require(login, "LOGIN_DRIFT")
            self.directory(model.UID)
            service.health(self.web, delay)
            service.application_connection(self.web, self.addresses)
        elif status not in ("CLOSING", "OPENING", "RETURNING"):
            require(not login and service.stopped(self.web), "WRITER_PRESENT")
            self.db.idle()
            if status == "EMPTY":
                require(self.db.empty() and not os.path.lexists(self.data), "TARGET_OCCUPIED")
            elif status in ("FROZEN", "STAGED", "RELEASED"):
                require(self.snapshot()["proof"] == self.row["proof"], "DATA_DRIFT")
            elif os.path.lexists(self.data):
                self.directory(0)
        result = dict(machine=self.machine, boot=self.boot, deployment=self.deployment,
                      command=self.command, ticket=self.row, runtime=self.runtime, empty=self.db.empty())
        if status in ("CLOSING", "RETURNING", "OPENING"):
            owner = self.data.lstat().st_uid
            require(owner in (0, model.UID), "FILE_OWNERSHIP")
            self.directory(owner)
            result["grants"] = dict(database_login=login, application_owns_files=owner == model.UID)
        return result

    def change(self, phase, operation, proof=model.ZERO):
        self.check_deployment()
        new = model.ticket(phase, self.row["generation"], operation, proof)
        write_gate(self.state, self.row, new)
        self.row = new

    @contextmanager
    def quiet(self):
        with (self.gate / "lease").open("rb") as lease:
            end = time.monotonic() + 55
            while True:
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if service.stopped(self.web):
                        break
                except BlockingIOError:
                    pass
                require(time.monotonic() < end, "APPLICATION_BUSY")
                time.sleep(0.5)
            yield

    def freeze(self, op):
        with self.quiet():
            self.db.close()
            self.ownership(0)
            snapshot = self.snapshot()
            self.change("FROZEN", op, snapshot["proof"])

    def export(self):
        with self.quiet():
            result = self.snapshot()
            raw = self.db.dump("custom")
            require(result["size"] + len(raw) <= model.LIMIT, "TRANSFER_LIMIT")
            require(result["proof"] == self.row["proof"] == self.snapshot()["proof"], "DATA_DRIFT")
            self.check_deployment()
            return dict(result, dump=base64.b64encode(raw).decode())

    def restore(self, op, data, proof):
        with self.quiet():
            _, size = files.contents(data["files"])
            raw = base64.b64decode(data["dump"], validate=True)
            require(data["proof"] == files.proof(data["db"], data["files"]) == proof
                    and data["size"] == size and size + len(raw) <= model.LIMIT, "BAD_TRANSFER")
            files.restore(self.data, data["files"])
            self.db.import_dump(raw, data["db"])
            require(self.snapshot()["proof"] == proof, "RESTORE_MISMATCH")
            self.change("STAGED", op, proof)

    def open(self, op, target):
        with self.quiet():
            self.db.close()
            self.ownership(0)
            if self.row["proof"] != digest(b"cancel-before-copy"):
                require(self.snapshot()["proof"] == self.row["proof"], "DATA_DRIFT")
            # The app gate is still closed. Verify the real role and database
            # from the web namespace before handing it either write surface.
            service.database_endpoint(self.web, self.addresses)
            before = encode(self.row)
            try:
                self.db.open()
                service.application_connection(self.web, self.addresses)
                self.ownership(model.UID)
                self.change("ACTIVE" if target else "RETURNED", op, self.row["proof"])
            except Exception:
                # A lost response after publication must not revoke a live writer.
                if root_file(self.state) == before:
                    self.db.close()
                    self.ownership(0)
                raise

    def act(self, req):
        observed = self.inspect_state()
        action = req["action"]
        if action == "observe":
            return observed
        require(observed == req["expected"], "PLAN_CHANGED")
        op = req["operation"]
        phase, proof = self.row["phase"], self.row["proof"]
        require(HEX.fullmatch(op) and op != model.ZERO, "INVALID_OPERATION")
        if action not in ("reserve", "close", "withdraw"):
            require(self.row["operation"] == op, "OPERATION_DRIFT")
        if self.side == "source":
            if action == "close" and phase in model.OPEN and self.row["operation"] != op:
                require(not self.db.empty(), "EMPTY_SOURCE")
                previous = service.started(self.web)
                require(previous, "SERVICE_UNAVAILABLE")
                self.change("CLOSING", op)
                service.await_supervisor(self.web, previous)
                self.check_deployment()
            elif action == "freeze" and phase == "CLOSING":
                self.freeze(op)
            elif action == "export" and phase in ("FROZEN", "RELEASED"):
                return self.export()
            elif action == "release" and phase == "FROZEN":
                self.change("RELEASED", op, proof)
            elif action == "withdraw" and phase in model.OPEN and self.row["operation"] != op:
                self.change("RETURNED", op, digest(b"cancel-before-copy"))
            elif action == "cancel" and phase in ("CLOSING", "FROZEN"):
                self.change("RETURNING", op, proof if phase == "FROZEN" else digest(b"cancel-before-copy"))
            elif action == "reopen" and phase == "RETURNING":
                self.open(op, False)
            else:
                raise Stop("DIRECTION_LOCKED")
        elif action == "reserve" and phase == "EMPTY":
            self.change("RESERVED", op)
        elif action == "restore" and phase == "RESERVED":
            self.restore(op, req["data"], req["proof"])
        elif action == "abandon" and phase in ("RESERVED", "STAGED"):
            self.change("CANCELLED", op, req["proof"])
        elif action == "accept" and phase == "STAGED":
            self.change("OPENING", op, proof)
        elif action == "start" and phase == "OPENING":
            self.open(op, True)
        else:
            raise Stop("DIRECTION_LOCKED")
        return self.inspect_state(delay=40)


def handle(req, stable):
    os.umask(0o077)
    side = req["side"]
    require(side in ("source", "target"), "ENDPOINT")
    home = BASE / req["profile"][side]["slot"]
    protected(home)
    if req["action"] == "receipt":
        machine(req["profile"], side)
        protected(home / "gate")
        return model.validate(decode(root_file(home / "gate/state.json")))
    write = req["action"] not in ("observe", "export")
    with platform_lock(stable, write):
        fd = os.open(home, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("OPERATION_ACTIVE") from None
            require(os.path.samestat(os.fstat(fd), home.lstat()), "SLOT_CHANGED")
            return Host(home, req).act(req)
        finally:
            os.close(fd)
