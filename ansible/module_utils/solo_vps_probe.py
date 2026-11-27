"""Private state and standalone worker for the single built-in executor probe."""

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time


ROOT = Path("/var/lib/solo-vps/operation-probe")
CGROUP_ROOT = Path("/sys/fs/cgroup")
SYSTEM_SLICE = "system.slice"
TASK = "probe-v1"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
INVOCATION_ID = re.compile(r"[0-9a-f]{32}")
RECEIPT_NAME = re.compile(r"([0-9]{19})\.json")
MAX_GENERATION = 2**63 - 1
DETACHED_SECONDS = 25
SYSTEMCTL = "/usr/bin/systemctl"
SYSTEMD_RUN = "/usr/bin/systemd-run"
PROPERTIES = (
    "Id", "LoadState", "ActiveState", "SubState", "InvocationID", "ControlGroup",
    "MainPID", "ControlPID", "Result", "Job", "Transient", "Type", "ExitType",
    "RemainAfterExit", "Restart", "Slice",
)


class ProbeError(Exception):
    pass


def packaged_worker():
    # AnsiballZ carries module_utils source in its ZIP. The installed copy uses only Python's stdlib.
    return __loader__.get_data(__file__)


def group_for(unit):
    return f"/{SYSTEM_SLICE}/{unit}"


def _unit_for(installation_id, operation_id, generation):
    scope = json.dumps([TASK, installation_id, operation_id, generation], separators=(",", ":"))
    return f"solo-vps-probe-{hashlib.sha256(scope.encode('ascii')).hexdigest()}.service"


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _generation(value):
    return type(value) is int and 1 <= value <= MAX_GENERATION


def _invocation(value):
    return isinstance(value, str) and INVOCATION_ID.fullmatch(value) is not None and value != "0" * 32


def _result(state, execution_state="unknown", *, changed=False):
    return {"state": state, "execution_state": execution_state, "changed": changed}


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Systemd:
    def _command(self, args):
        try:
            return subprocess.run(
                args, check=True, capture_output=True, text=True, timeout=10,
                env={"PATH": "/usr/bin:/usr/sbin", "LC_ALL": "C"},
            ).stdout
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return None

    def start(self, unit, worker_path, generation):
        return self._command([
            SYSTEMD_RUN, "--quiet", "--no-block", "--no-ask-password",
            f"--unit={unit}", f"--slice={SYSTEM_SLICE}",
            "--property=Type=exec", "--property=ExitType=cgroup", "--property=RemainAfterExit=yes",
            "--property=Restart=no", "--property=KillMode=control-group", "--property=Delegate=no",
            "--property=RuntimeMaxSec=90s", "--property=TimeoutStopSec=5s", "--property=TasksMax=8",
            "--property=NoNewPrivileges=yes", "--property=CapabilityBoundingSet=",
            "--property=ProtectSystem=strict", "--property=ProtectControlGroups=yes",
            f"--property=ReadWritePaths={worker_path.parent}",
            "--property=StandardOutput=null", "--property=StandardError=null",
            "--", "/usr/bin/python3", "-I", "-B", str(worker_path), str(generation),
        ]) is not None

    def stop(self, unit):
        self._command([SYSTEMCTL, "--system", "--no-block", "--no-ask-password", "stop", "--", unit])

    def inspect(self, unit):
        text = self._command([
            SYSTEMCTL, "--system", "--no-pager", "show", "--all",
            "--property=" + ",".join(PROPERTIES), "--", unit,
        ])
        if not text:
            return None
        values = {}
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if not sep or key not in PROPERTIES or key in values:
                return None
            values[key] = value
        return values if values.keys() == set(PROPERTIES) else None

    def boot_id(self):
        value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        if not BOOT_ID.fullmatch(value):
            raise ProbeError()
        return value

    def worker_identity(self):
        raw = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
        group = raw[0][3:] if len(raw) == 1 and raw[0].startswith("0::") else ""
        return os.environ.get("INVOCATION_ID", ""), group

    def cgroup_populated(self, unit):
        # A missing leaf is evidence only under a visible cgroup v2 mount and existing parent slice.
        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="ascii").splitlines()
        cgroups = []
        for line in mountinfo:
            mount, separator, fs = line.partition(" - ")
            fields = mount.split()
            fs_type = fs.split(maxsplit=1)
            if not separator or len(fields) < 5 or not fs_type:
                return None
            if fields[4] == str(CGROUP_ROOT):
                cgroups.append((fields[3], fs_type[0]))
        if cgroups != [("/", "cgroup2")]:
            return None
        slice_path = CGROUP_ROOT / SYSTEM_SLICE
        fd = os.open(slice_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                unit_fd = os.open(unit, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                return False
            try:
                event_fd = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=unit_fd)
                with os.fdopen(event_fd, "r", encoding="ascii") as events:
                    populated = [line.split() for line in events if line.startswith("populated ")]
            finally:
                os.close(unit_fd)
        finally:
            os.close(fd)
        if populated == [["populated", "0"]]:
            return False
        if populated == [["populated", "1"]]:
            return True
        return None


class Probe:
    def __init__(self, root=ROOT, system=None, *, owner_uid=0):
        self.root = root
        self.system = system if system is not None else Systemd()
        self.owner_uid = owner_uid

    def _directory(self, path, *, create, private):
        try:
            details = path.lstat()
        except FileNotFoundError:
            if not create:
                return False
            try:
                path.mkdir(mode=0o700)
            except FileExistsError:
                pass
            _sync_directory(path.parent)
            details = path.lstat()
        mode = stat.S_IMODE(details.st_mode)
        mode_valid = mode == 0o700 if private else mode & 0o022 == 0
        if not stat.S_ISDIR(details.st_mode) or details.st_uid != self.owner_uid or not mode_valid:
            raise ProbeError()
        return True

    def _check_file(self, fd, mode):
        details = os.fstat(fd)
        if not (
            stat.S_ISREG(details.st_mode) and details.st_uid == self.owner_uid
            and details.st_nlink == 1 and stat.S_IMODE(details.st_mode) == mode
        ):
            raise ProbeError()

    @contextmanager
    def _lock(self, *, create=False):
        if os.geteuid() != self.owner_uid:
            raise ProbeError()
        if not self._directory(self.root.parent, create=create, private=False) or not self._directory(
            self.root, create=create, private=True,
        ):
            yield False
            return
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        if create:
            flags |= os.O_CREAT
        fd = os.open(self.root / "lock", flags, 0o600)
        try:
            self._check_file(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield True
        finally:
            os.close(fd)

    def _generations(self):
        generations = []
        for path in self.root.iterdir():
            match = RECEIPT_NAME.fullmatch(path.name)
            if match:
                generations.append(int(match.group(1)))
            elif path.name not in {"worker.py", "lock"} and not path.name.startswith(".tmp-"):
                raise ProbeError()
        generations.sort()
        if generations and (generations[0] != 1 or generations[-1] != len(generations)):
            raise ProbeError()
        return generations

    def _read(self, generation):
        path = self.root / f"{generation:019d}.json"
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as source:
            self._check_file(fd, 0o600)
            raw = source.read(4097)
        if len(raw) > 4096:
            raise ProbeError()
        record = json.loads(raw)
        if not isinstance(record, dict) or record.keys() != {
            "schema_version", "task", "installation_id", "operation_id", "generation", "unit",
            "boot_id", "phase", "invocation_id", "released",
        }:
            raise ProbeError()
        if not (
            type(record["schema_version"]) is int and record["schema_version"] == 1 and record["task"] == TASK
            and _identifier(record["installation_id"]) and _identifier(record["operation_id"])
            and _generation(record["generation"]) and record["generation"] == generation
            and record["unit"] == _unit_for(record["installation_id"], record["operation_id"], generation)
            and isinstance(record["boot_id"], str) and BOOT_ID.fullmatch(record["boot_id"])
            and record["phase"] in ("pending", "running", "terminal")
            and type(record["released"]) is bool and (not record["released"] or record["phase"] == "terminal")
        ):
            raise ProbeError()
        if record["phase"] == "pending" and record["invocation_id"] is None:
            return record
        if record["phase"] != "pending" and _invocation(record["invocation_id"]):
            return record
        raise ProbeError()

    def _atomic_write(self, name, content, mode):
        fd, temporary = tempfile.mkstemp(dir=self.root, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as output:
                os.fchmod(fd, mode)
                output.write(content)
                output.flush()
                os.fsync(fd)
            os.replace(temporary, self.root / name)
            _sync_directory(self.root)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _write(self, record):
        self._atomic_write(f"{record['generation']:019d}.json", json.dumps(record).encode("ascii"), 0o600)

    def _matching_unit(self, record):
        if record["boot_id"] != self.system.boot_id():
            return None
        unit = record["unit"]
        snapshot = self.system.inspect(unit)
        required = {
            "Id": unit, "LoadState": "loaded",
            "Transient": "yes", "Type": "exec", "ExitType": "cgroup", "RemainAfterExit": "yes",
            "Restart": "no", "Slice": SYSTEM_SLICE,
        }
        if not snapshot or any(snapshot.get(key) != value for key, value in required.items()):
            return None
        return snapshot

    def _dispatch_confirmed(self, record):
        snapshot = self._matching_unit(record)
        if not snapshot or snapshot.get("Result") != "success":
            return False
        status = (snapshot.get("ActiveState"), snapshot.get("SubState"))
        if status == ("inactive", "dead"):
            # A transient unit with a queued job can still be inactive before its worker starts.
            return re.fullmatch(r"[1-9][0-9]*", snapshot.get("Job", "")) is not None
        return status in (("activating", "start"), ("active", "running"))

    def _execution(self, record):
        if record["invocation_id"] is None:
            return "unknown"
        unit = record["unit"]
        snapshot = self._matching_unit(record)
        if not snapshot or snapshot.get("InvocationID") != record["invocation_id"]:
            return "unknown"
        group = snapshot.get("ControlGroup")
        exited = snapshot.get("ActiveState") == "active" and snapshot.get("SubState") == "exited"
        # systemd may prune an empty cgroup and clear ControlGroup while retaining the exited service.
        if group != group_for(unit) and not (exited and group == ""):
            return "unknown"
        populated = self.system.cgroup_populated(unit)
        if populated is True:
            return "running"
        if (
            populated is False and exited and snapshot.get("MainPID") == "0" and snapshot.get("ControlPID") == "0"
            and snapshot.get("Job") == "" and snapshot.get("Result") == "success"
            and self.system.inspect(unit) == snapshot
        ):
            return "stopped"
        return "unknown"

    def _existing(self, action, record):
        if record["released"]:
            return _result("released", "stopped")
        if action == "submit" and record["phase"] == "pending":
            # The receipt is written before dispatch. Only systemd can confirm it received the request.
            return _result("pending" if self._dispatch_confirmed(record) else "unknown")
        execution = self._execution(record)
        if action != "release":
            return _result(record["phase"], execution)
        if record["phase"] != "terminal" or execution != "stopped":
            return _result("blocked", execution)
        record["released"] = True
        self._write(record)
        # Release is durable before cleanup. Losing the stop reply cannot undo the proof or re-run the probe.
        self.system.stop(record["unit"])
        return _result("released", "stopped", changed=True)

    def _submit(self, installation_id, operation_id, generation, worker_source):
        record = {
            "schema_version": 1, "task": TASK,
            "installation_id": installation_id, "operation_id": operation_id, "generation": generation,
            "unit": _unit_for(installation_id, operation_id, generation), "boot_id": self.system.boot_id(),
            "invocation_id": None, "phase": "pending", "released": False,
        }
        worker_path = self.root / "worker.py"
        self._atomic_write(worker_path.name, worker_source(), 0o700)
        self._write(record)
        # Once pending is durable, there is only one dispatch attempt. A lost reply never authorizes a retry.
        accepted = self.system.start(record["unit"], worker_path, generation)
        return _result("pending" if accepted else "unknown", changed=True)

    def handle(self, action, installation_id, operation_id, generation, worker_source=packaged_worker):
        if (
            action not in ("submit", "observe", "release") or not _identifier(installation_id)
            or not _identifier(operation_id) or not _generation(generation)
        ):
            return _result("blocked")
        try:
            with self._lock(create=action == "submit") as exists:
                if not exists:
                    return _result("empty" if action == "observe" else "blocked")
                generations = self._generations()
                if generation <= len(generations):
                    record = self._read(generation)
                    if (installation_id, operation_id) != (record["installation_id"], record["operation_id"]):
                        return _result("blocked")
                    if generation != len(generations) and not record["released"]:
                        raise ProbeError()
                    return self._existing(action, record)
                if action != "submit":
                    return _result("blocked" if generations or action == "release" else "empty")
                if generation != len(generations) + 1:
                    return _result("blocked")
                for previous in reversed(generations):
                    record = self._read(previous)
                    if not record["released"] or record["installation_id"] != installation_id or record["operation_id"] == operation_id:
                        return _result("blocked")
                return self._submit(installation_id, operation_id, generation, worker_source)
        except (OSError, ValueError, ProbeError):
            return _result("unknown")

    def run_worker(self, generation):
        if not _generation(generation):
            return False
        with self._lock() as exists:
            if not exists or generation != len(self._generations()):
                return False
            record = self._read(generation)
            invocation, group = self.system.worker_identity()
            if not (
                record["phase"] == "pending" and record["boot_id"] == self.system.boot_id()
                and _invocation(invocation) and group == group_for(record["unit"])
            ):
                return False
            record.update(phase="running", invocation_id=invocation)
            self._write(record)
        # Fork after releasing flock so the detached child cannot keep the state lock alive.
        start_detached_child()
        with self._lock():
            if self._read(generation) != record:
                raise ProbeError()
            record["phase"] = "terminal"
            self._write(record)
        return True


def start_detached_child():
    """Keep an independent session in the cgroup after the worker writes its terminal receipt."""
    reader, writer = os.pipe()
    try:
        pid = os.fork()
    except OSError:
        os.close(reader)
        os.close(writer)
        raise
    if pid == 0:
        os.close(reader)
        try:
            os.setsid()
            os.write(writer, b"1")
            os.close(writer)
            time.sleep(DETACHED_SECONDS)
        except OSError:
            os._exit(1)
        os._exit(0)
    os.close(writer)
    try:
        if os.read(reader, 1) != b"1":
            raise ProbeError()
    finally:
        os.close(reader)


if __name__ == "__main__":
    try:
        success = len(sys.argv) == 2 and Probe().run_worker(int(sys.argv[1]))
    except (OSError, ValueError, ProbeError):
        success = False
    sys.exit(0 if success else 1)
