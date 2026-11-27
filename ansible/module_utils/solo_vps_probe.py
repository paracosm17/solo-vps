"""Private state and standalone worker for the fixed executor probes."""

import fcntl
import hashlib
import http.client
import json
import os
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time


ROOT = Path("/var/lib/solo-vps/operation-probe")
DOCKER_ROOT = Path("/var/lib/solo-vps/operation-probe-docker")
DOCKER_SOCKET = Path("/run/docker.sock")
DOCKER_API = "/v1.44"
CGROUP_ROOT = Path("/sys/fs/cgroup")
SYSTEM_SLICE = "system.slice"
TASK = "probe-v1"
DOCKER_TASK = "docker-v1"
# The operator supplies a trusted local BusyBox fixture. The label marks that contract.
DOCKER_FIXTURE_LABEL = "io.solo-vps.probe.fixture"
DOCKER_COMMAND = ["-c", "/bin/sleep 60 && exit 7"]
DOCKER_ENTRYPOINT = ["/bin/sh"]
DOCKER_USER = "65534:65534"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
INVOCATION_ID = re.compile(r"[0-9a-f]{32}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
DOCKER_TIMESTAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z", re.ASCII)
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


def _unit_for(installation_id, operation_id, generation, task=TASK):
    scope = json.dumps([task, installation_id, operation_id, generation], separators=(",", ":"))
    return f"solo-vps-probe-{hashlib.sha256(scope.encode('ascii')).hexdigest()}.service"


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _generation(value):
    return type(value) is int and 1 <= value <= MAX_GENERATION


def _invocation(value):
    return isinstance(value, str) and INVOCATION_ID.fullmatch(value) is not None and value != "0" * 32


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _exit_code(value):
    return type(value) is int and 0 <= value <= 255


def _result(state, execution_state="unknown", *, changed=False, docker_state=None, docker_exit_code=None):
    result = {"state": state, "execution_state": execution_state, "changed": changed}
    if docker_state is not None:
        result.update(docker_state=docker_state, docker_exit_code=docker_exit_code)
    return result


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class DockerConnection(http.client.HTTPConnection):
    """One local Engine connection with no implicit reconnect for follow-up requests."""

    auto_open = False

    def connect(self):
        details = DOCKER_SOCKET.lstat()
        if not stat.S_ISSOCK(details.st_mode) or details.st_uid != 0 or details.st_mode & stat.S_IWOTH:
            raise ProbeError()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock = connection
        connection.settimeout(self.timeout)
        connection.connect(str(DOCKER_SOCKET))


class DockerEngine:
    def __init__(self):
        self.connection = DockerConnection("localhost", timeout=10)

    def __enter__(self):
        try:
            self.connection.connect()
        except OSError as error:
            self.connection.close()
            raise ProbeError() from error
        return self

    def __exit__(self, *_):
        self.connection.close()

    def _request(self, method, resource, status, body=None):
        try:
            self.connection.request(
                method, DOCKER_API + resource,
                body=None if body is None else json.dumps(body),
                headers={"Content-Type": "application/json"},
            )
            response = self.connection.getresponse()
            raw = response.read(1024 * 1024 + 1)
        except (OSError, http.client.HTTPException) as error:
            raise ProbeError() from error
        if response.status != status or len(raw) > 1024 * 1024:
            raise ProbeError()
        return None if status == 204 else _object(json.loads(raw))

    def identify(self):
        identifier = self._request("GET", "/info", 200).get("ID")
        if not _identifier(identifier):
            raise ProbeError()
        return identifier

    def validate_image(self, image_id):
        image = self._request("GET", f"/images/{image_id}/json", 200)
        config = _object(image.get("Config"))
        labels = _object(config.get("Labels"))
        if (
            image.get("Id") != image_id or image.get("Os") != "linux"
            or labels.get(DOCKER_FIXTURE_LABEL) != DOCKER_TASK
            or config.get("Volumes") not in (None, {}) or config.get("ExposedPorts") not in (None, {})
        ):
            raise ProbeError()

    def create(self, record):
        name = record["unit"].removesuffix(".service")
        response = self._request("POST", f"/containers/create?name={name}", 201, docker_container_config(record))
        container_id = response.get("Id")
        if not _matches(CONTAINER_ID, container_id):
            raise ProbeError()
        return container_id

    def inspect(self, container_id):
        return self._request("GET", f"/containers/{container_id}/json", 200)

    def start(self, container_id):
        self._request("POST", f"/containers/{container_id}/start", 204)


def _object(value):
    if not isinstance(value, dict):
        raise ProbeError()
    return value


def docker_container_config(record):
    return {
        "Image": record["docker"]["image_id"], "User": DOCKER_USER,
        "Entrypoint": DOCKER_ENTRYPOINT, "Cmd": DOCKER_COMMAND,
        "WorkingDir": "/", "Healthcheck": {"Test": ["NONE"]},
        "Labels": {
            DOCKER_FIXTURE_LABEL: DOCKER_TASK,
            "io.solo-vps.probe.scope": record["unit"],
            "io.solo-vps.probe.generation": str(record["generation"]),
        },
        "HostConfig": {
            "NetworkMode": "none", "ReadonlyRootfs": True, "Privileged": False,
            "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges=true"],
            "AutoRemove": False, "RestartPolicy": {"Name": "no", "MaximumRetryCount": 0},
            "PidsLimit": 8, "Memory": 32 * 1024 * 1024,
        },
    }


def _matching_container_state(engine, record):
    docker = record["docker"]
    inspected = engine.inspect(docker["container_id"])
    config = _object(inspected.get("Config"))
    host = _object(inspected.get("HostConfig"))
    labels = _object(config.get("Labels"))
    expected = docker_container_config(record)
    if (
        inspected.get("Id") != docker["container_id"] or inspected.get("Image") != docker["image_id"]
        or type(inspected.get("RestartCount")) is not int or inspected["RestartCount"] != 0
        or inspected.get("Mounts") != []
        or any(config.get(key) != expected[key] for key in ("User", "Entrypoint", "Cmd", "Healthcheck"))
        or any(labels.get(key) != value for key, value in expected["Labels"].items())
        or any(host.get(key) != value for key, value in expected["HostConfig"].items())
        or any(host.get(key) for key in ("Binds", "PortBindings", "PublishAllPorts", "CapAdd", "Devices",
                                         "DeviceRequests", "VolumesFrom"))
    ):
        raise ProbeError()
    return _object(inspected.get("State"))


def _docker_timestamp(value):
    match = DOCKER_TIMESTAMP.fullmatch(value) if isinstance(value, str) else None
    if match is None or match[1].startswith("0001-"):
        return None
    return datetime.fromisoformat(match[1]), (match[2] or "").ljust(9, "0")


def _docker_state(state):
    if state.get("Error") != "" or any(state.get(flag) is not False for flag in ("Paused", "Restarting", "Dead")):
        return "unknown", None
    started = _docker_timestamp(state.get("StartedAt"))
    if started is None or type(state.get("Pid")) is not int:
        return "unknown", None
    if state.get("Status") == "running" and state.get("Running") is True and state["Pid"] > 0:
        return "running", None
    finished = _docker_timestamp(state.get("FinishedAt"))
    code = state.get("ExitCode")
    if (
        state.get("Status") == "exited" and state.get("Running") is False and state["Pid"] == 0
        and finished is not None and finished >= started and _exit_code(code)
    ):
        return "exited", code
    return "unknown", None


class Systemd:
    def _command(self, args):
        try:
            return subprocess.run(
                args, check=True, capture_output=True, text=True, timeout=10,
                env={"PATH": "/usr/bin:/usr/sbin", "LC_ALL": "C"},
            ).stdout
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return None

    def start(self, unit, worker_path, generation, *, docker=False):
        docker_options = ["--property=RestrictAddressFamilies=AF_UNIX"] if docker else []
        mode = [DOCKER_TASK] if docker else []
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
            *docker_options, "--", "/usr/bin/python3", "-I", "-B", str(worker_path), str(generation), *mode,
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
    def __init__(self, root=None, system=None, *, owner_uid=0, docker=False, engine=DockerEngine):
        self.root = root if root is not None else (DOCKER_ROOT if docker else ROOT)
        self.system = system if system is not None else Systemd()
        self.owner_uid = owner_uid
        self.docker = docker
        self.task = DOCKER_TASK if docker else TASK
        self.engine = engine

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
        fields = {
            "schema_version", "task", "installation_id", "operation_id", "generation", "unit",
            "boot_id", "phase", "invocation_id", "released",
        }
        if self.docker:
            fields.add("docker")
        if not isinstance(record, dict) or record.keys() != fields:
            raise ProbeError()
        if not (
            type(record["schema_version"]) is int and record["schema_version"] == 1 and record["task"] == self.task
            and _identifier(record["installation_id"]) and _identifier(record["operation_id"])
            and _generation(record["generation"]) and record["generation"] == generation
            and record["unit"] == _unit_for(record["installation_id"], record["operation_id"], generation, self.task)
            and isinstance(record["boot_id"], str) and BOOT_ID.fullmatch(record["boot_id"])
            and record["phase"] in ("pending", "running", "terminal")
            and type(record["released"]) is bool and (not record["released"] or record["phase"] == "terminal")
        ):
            raise ProbeError()
        if self.docker:
            self._check_docker_receipt(record)
        if record["phase"] == "pending" and record["invocation_id"] is None:
            return record
        if record["phase"] != "pending" and _invocation(record["invocation_id"]):
            return record
        raise ProbeError()

    def _check_docker_receipt(self, record):
        docker = _object(record["docker"])
        if docker.keys() != {"image_id", "engine_id", "container_id", "start_attempted", "exit_code"}:
            raise ProbeError()
        if not (
            _matches(IMAGE_ID, docker["image_id"])
            and (docker["engine_id"] is None or _identifier(docker["engine_id"]))
            and (docker["container_id"] is None or docker["engine_id"] and _matches(CONTAINER_ID, docker["container_id"]))
            and type(docker["start_attempted"]) is bool
            and (not docker["start_attempted"] or docker["container_id"] is not None)
            and (record["phase"] != "terminal" or docker["start_attempted"])
            and (_exit_code(docker["exit_code"]) if record["released"] else docker["exit_code"] is None)
        ):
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
        docker = record.get("docker")
        if record["released"]:
            return _result(
                "released", "stopped", docker_state="exited" if docker else None,
                docker_exit_code=docker["exit_code"] if docker else None,
            )
        if action == "submit" and record["phase"] == "pending":
            # The receipt is written before dispatch. Only systemd can confirm it received the request.
            return _result("pending" if self._dispatch_confirmed(record) else "unknown")
        execution = self._execution(record)
        docker_state, exit_code = self._docker_execution(record) if docker else (None, None)
        phase = record["phase"]
        if action == "submit" and docker:
            if execution == "unknown" or (phase == "running" and execution != "running") or (
                phase == "terminal" and docker_state not in ("running", "exited")
            ):
                phase = "unknown"
        if action != "release":
            return _result(phase, execution, docker_state=docker_state, docker_exit_code=exit_code)
        if phase != "terminal" or execution != "stopped" or (docker and docker_state != "exited"):
            return _result("blocked", execution, docker_state=docker_state, docker_exit_code=exit_code)
        record["released"] = True
        if docker:
            docker["exit_code"] = exit_code
        self._write(record)
        # Release is durable before cleanup. Losing the stop reply cannot undo the proof or re-run the probe.
        self.system.stop(record["unit"])
        return _result("released", "stopped", changed=True, docker_state=docker_state, docker_exit_code=exit_code)

    def _docker_execution(self, record):
        if record["phase"] == "terminal":
            try:
                with self.engine() as engine:
                    if engine.identify() == record["docker"]["engine_id"]:
                        return _docker_state(_matching_container_state(engine, record))
            except (OSError, ValueError, ProbeError):
                pass
        return "unknown", None

    def _submit(self, installation_id, operation_id, generation, worker_source, image_id):
        record = {
            "schema_version": 1, "task": self.task,
            "installation_id": installation_id, "operation_id": operation_id, "generation": generation,
            "unit": _unit_for(installation_id, operation_id, generation, self.task), "boot_id": self.system.boot_id(),
            "invocation_id": None, "phase": "pending", "released": False,
        }
        if self.docker:
            # Check prerequisites before publishing a receipt or installing the worker.
            with self.engine() as engine:
                engine_id = engine.identify()
                engine.validate_image(image_id)
            record["docker"] = {
                "image_id": image_id, "engine_id": engine_id, "container_id": None,
                "start_attempted": False, "exit_code": None,
            }
        worker_path = self.root / "worker.py"
        self._atomic_write(worker_path.name, worker_source(), 0o700)
        self._write(record)
        # Once pending is durable, there is only one dispatch attempt. A lost reply never authorizes a retry.
        options = {"docker": True} if self.docker else {}
        accepted = self.system.start(record["unit"], worker_path, generation, **options)
        return _result("pending" if accepted else "unknown", changed=True)

    def handle(self, action, installation_id, operation_id, generation, worker_source=packaged_worker, *, image_id=None):
        image_valid = _matches(IMAGE_ID, image_id) if self.docker and action == "submit" else image_id is None
        if (
            action not in ("submit", "observe", "release") or not _identifier(installation_id)
            or not _identifier(operation_id) or not _generation(generation) or not image_valid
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
                    if self.docker and action == "submit" and image_id != record["docker"]["image_id"]:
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
                return self._submit(installation_id, operation_id, generation, worker_source, image_id)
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
        if self.docker:
            self._run_docker(record)
        else:
            # Fork after releasing flock so the detached child cannot keep the state lock alive.
            start_detached_child()
        with self._lock():
            if self._read(generation) != record:
                raise ProbeError()
            record["phase"] = "terminal"
            self._write(record)
        return True

    def _write_docker_stage(self, record, **values):
        with self._lock():
            if self._read(record["generation"]) != record:
                raise ProbeError()
            record["docker"].update(values)
            self._check_docker_receipt(record)
            self._write(record)

    def _run_docker(self, record):
        with self.engine() as engine:
            if engine.identify() != record["docker"]["engine_id"]:
                raise ProbeError()
            engine.validate_image(record["docker"]["image_id"])
            # The running receipt already binds the Engine and image before create.
            container_id = engine.create(record)
            self._write_docker_stage(record, container_id=container_id)
            state = _matching_container_state(engine, record)
            if (
                state.get("Status") != "created" or state.get("Running") is not False
                or state.get("Error") != "" or state.get("StartedAt") != "0001-01-01T00:00:00Z"
            ):
                raise ProbeError()
            self._write_docker_stage(record, start_attempted=True)
            engine.start(container_id)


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
        docker = len(sys.argv) == 3 and sys.argv[2] == DOCKER_TASK
        success = (len(sys.argv) == 2 or docker) and Probe(docker=docker).run_worker(int(sys.argv[1]))
    except (OSError, ValueError, ProbeError):
        success = False
    sys.exit(0 if success else 1)
