"""Durable target reservation for the fixed, detached Traefik worker."""

from contextlib import contextmanager
import fcntl
import hashlib
import io
import os
from pathlib import Path
import re
import secrets
import zipfile

from ansible.module_utils import solo_vps_guard as guard
from ansible.module_utils import solo_vps_probe as probe


ROOT = Path("/var/lib/solo-vps")
RECORD = "reservation.json"
TOKEN = "operation.json"
HANDOFF = "handoff.json"
WORKER = "worker.pyz"
UNIT = re.compile(r"solo-vps-proxy-[0-9a-f]{64}\.service")
NONCE = re.compile(r"[0-9a-f]{64}")
SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
ADMIN = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
CHECKPOINT = re.compile(r"/var/lib/solo-vps/checkpoints/proxy-[A-Za-z0-9_-]{1,64}")
VERSION = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}")
MODES = ("upgrade", "resume", "rollback")
PHASES = ("staging", "dispatching", "running", "terminal", "release-verified")
MAX_WORKER_BYTES = 512 * 1024
RESOURCE_NAMES = {"upgrade", "policy", "release", "manifest", "docker", "batch", "bridge", "networks"}
TICKET_FIELDS = ("installation_id", "operation_id", "generation")
ADAPTER_NAME = "ansible/module_utils/solo_vps_proxy_completion.py"
BOOTSTRAP = f"""\
import fcntl
import hashlib
import os
import runpy
import stat
import sys

path, expected, generation = sys.argv[1:]
fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
with os.fdopen(fd, 'rb') as archive:
    details = os.fstat(archive.fileno())
    if (not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid() or details.st_nlink != 1
            or stat.S_IMODE(details.st_mode) != 0o600 or not 0 < details.st_size <= {MAX_WORKER_BYTES}):
        raise SystemExit(1)
    content = archive.read({MAX_WORKER_BYTES} + 1)
if len(content) > {MAX_WORKER_BYTES} or 'sha256:' + hashlib.sha256(content).hexdigest() != expected:
    raise SystemExit(1)
blob = os.memfd_create('solo-vps-proxy-worker', os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
try:
    remaining = memoryview(content)
    while remaining:
        remaining = remaining[os.write(blob, remaining):]
    fcntl.fcntl(blob, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
    sys.argv = [path, generation]
    runpy.run_path('/proc/self/fd/' + str(blob), run_name='__main__')
finally:
    os.close(blob)
"""
MAIN = b"""\
import sys
from ansible.module_utils.solo_vps_proxy_completion import run
from ansible.module_utils.solo_vps_proxy_operation import ProxyOperation

if len(sys.argv) != 2 or len(sys.argv[1]) > 19 or not sys.argv[1].isascii() or not sys.argv[1].isdigit():
    raise SystemExit(1)
raise SystemExit(0 if ProxyOperation().run_worker(int(sys.argv[1]), run) else 1)
"""


class ProxyError(ValueError):
    """The request, reservation or completion could not be verified."""


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def sha256(content):
    return "sha256:" + hashlib.sha256(content).hexdigest()


def canonical_request(request):
    fields = {"mode", "admin_user", "checkpoint", "manifest_sha256"}
    if not isinstance(request, dict) or request.keys() - {"interrupt"} != fields:
        raise ProxyError()
    mode = request["mode"]
    checkpoint = request["checkpoint"]
    interrupt = request.get("interrupt", False)
    if (
        mode not in MODES or not _matches(ADMIN, request["admin_user"])
        or not _matches(SHA256, request["manifest_sha256"])
        or (checkpoint is not None and not _matches(CHECKPOINT, checkpoint))
        or (mode == "rollback" and checkpoint is None)
        or (mode == "upgrade" and checkpoint is not None)
        or type(interrupt) is not bool or (interrupt and mode == "rollback")
    ):
        raise ProxyError()
    return {**request, "interrupt": interrupt}


def _predecessor(value, installation, operation, generation, request):
    if (
        not isinstance(value, dict) or value.keys() != {*TICKET_FIELDS, "request"}
        or not _matches(guard.IDENTIFIER, value["installation_id"]) or value["installation_id"] != installation
        or not _matches(guard.IDENTIFIER, value["operation_id"]) or value["operation_id"] == operation
        or not probe._generation(value["generation"]) or generation != value["generation"] + 1
        or request["mode"] not in ("resume", "rollback") or request["checkpoint"] is None
    ):
        raise ProxyError()
    prior_request = canonical_request(value["request"])
    if any(prior_request[key] != request[key] for key in ("admin_user", "manifest_sha256")):
        raise ProxyError()
    return {**value, "request": prior_request}


def _scope_directory(installation_id, operation_id):
    digest = hashlib.sha256(guard.encode_json([installation_id, operation_id])).hexdigest()
    return "proxy-" + digest


def _unit(installation_id, operation_id, generation, request, worker_sha256, *, handoff=None):
    fields = [installation_id, operation_id, generation, request, worker_sha256]
    if handoff is not None:
        fields.append(handoff)
    scope = guard.encode_json(fields)
    return "solo-vps-proxy-" + hashlib.sha256(scope).hexdigest() + ".service"


def _reservation(installation, operation, generation, request, worker_hash, *, handoff=None):
    return {
        "schema_version": 1, "state": "active", "installation_id": installation, "operation_id": operation,
        "scope_id": _unit(installation, operation, generation, request, worker_hash, handoff=handoff),
        "generation": generation,
    }


def _same_ticket(left, right):
    return all(left[key] == right[key] for key in TICKET_FIELDS)


def _result(state, execution_state="unknown", *, changed=False, generation=None, completion=None):
    result = {"state": state, "execution_state": execution_state, "changed": changed}
    if generation is not None:
        result["generation"] = generation
    if completion is not None:
        result.update(outcome=completion["outcome"], evidence=completion["evidence"])
    return result


def worker_archive(*, adapter, resources=None):
    """Package one fixed entry point and reviewed controller sources for isolated Python."""
    resources = {} if resources is None else resources
    if (
        type(adapter) is not bytes or not adapter or not isinstance(resources, dict)
        or not resources.keys() <= RESOURCE_NAMES
        or any(type(content) is not bytes or not content for content in resources.values())
        or len(adapter) + sum(map(len, resources.values())) > MAX_WORKER_BYTES
    ):
        raise ProxyError()
    files = {
        "__main__.py": MAIN,
        "ansible/__init__.py": b"",
        "ansible/module_utils/__init__.py": b"",
        "ansible/module_utils/solo_vps_guard.py": guard.__loader__.get_data(guard.__file__),
        "ansible/module_utils/solo_vps_probe.py": probe.__loader__.get_data(probe.__file__),
        "ansible/module_utils/solo_vps_proxy_operation.py": __loader__.get_data(__file__),
        ADAPTER_NAME: adapter,
        **{f"resources/{name}": data for name, data in resources.items()},
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
    result = output.getvalue()
    if len(result) > MAX_WORKER_BYTES:
        raise ProxyError()
    return result


def worker_resource(context, name):
    if name not in RESOURCE_NAMES:
        raise ProxyError()
    # zipimport points to the sealed memfd selected by the trusted bootstrap.
    archive_path = getattr(__loader__, 'archive', None)
    if not isinstance(archive_path, str) or not re.fullmatch(r'/proc/self/fd/[0-9]+', archive_path):
        raise ProxyError()
    fd = int(archive_path.rsplit('/', 1)[1])
    seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
    if fcntl.fcntl(fd, fcntl.F_GET_SEALS) & seals != seals:
        raise ProxyError()
    with zipfile.ZipFile(archive_path) as archive:
        value = archive.read(f"resources/{name}")
    if name == "manifest" and sha256(value) != context["request"]["manifest_sha256"]:
        raise ProxyError()
    return value


def completion_receipt(context, outcome, evidence):
    """Construct a receipt for the trusted adapter's explicit known outcome."""
    return {"schema_version": 1, "binding": context["binding"], "outcome": outcome, "evidence": evidence}


def _binding(token):
    return sha256(guard.encode_json({
        key: value for key, value in token.items() if key not in {"phase", "completion"}
    }))


def _known_completion(token, receipt):
    if (
        not isinstance(receipt, dict) or receipt.keys() != {"schema_version", "binding", "outcome", "evidence"}
        or type(receipt["schema_version"]) is not int or receipt["schema_version"] != 1
        or receipt["binding"] != _binding(token) or not isinstance(receipt["evidence"], dict)
    ):
        return False
    evidence = receipt["evidence"]
    if receipt["outcome"] == "complete":
        return (
            evidence.keys() == {"changed", "version", "checkpoint"} and type(evidence["changed"]) is bool
            and _matches(VERSION, evidence["version"])
            and (_matches(CHECKPOINT, evidence["checkpoint"]) if evidence["changed"] else evidence["checkpoint"] is None)
            and (token["request"]["checkpoint"] is None or evidence["checkpoint"] == token["request"]["checkpoint"])
        )
    if receipt["outcome"] == "checkpoint-interrupted":
        return (
            token["request"]["mode"] != "rollback" and evidence.keys() == {"checkpoint"}
            and _matches(CHECKPOINT, evidence["checkpoint"])
            and (token["request"]["checkpoint"] is None or evidence["checkpoint"] == token["request"]["checkpoint"])
        )
    # A handoff inherits a checkpoint that pre-mutation failure cannot resolve.
    return (
        "handoff" not in token and receipt["outcome"] == "failed-before-dispatch"
        and evidence == {"reason": "pre-mutation-check-failed"}
    )


class ProxySystemd(probe.Systemd):
    def start(self, unit, worker_path, generation, worker_sha256):
        return self._command([
            probe.SYSTEMD_RUN, "--quiet", "--no-block", "--no-ask-password",
            f"--unit={unit}", f"--slice={probe.SYSTEM_SLICE}",
            "--property=Type=exec", "--property=ExitType=cgroup", "--property=RemainAfterExit=yes",
            "--property=Restart=no", "--property=KillMode=control-group", "--property=Delegate=no",
            "--property=RuntimeMaxSec=30min", "--property=TimeoutStopSec=15s", "--property=TasksMax=256",
            "--property=User=root", "--property=NoNewPrivileges=yes", "--property=ProtectControlGroups=yes",
            "--property=ProtectSystem=strict", f"--property=ReadWritePaths={ROOT} -/data/coolify/proxy",
            "--property=RestrictAddressFamilies=AF_UNIX", "--property=UMask=0077",
            "--property=StandardOutput=null", "--property=StandardError=null",
            "--", "/usr/bin/python3", "-I", "-B", "-c", BOOTSTRAP, str(worker_path), worker_sha256, str(generation),
        ]) is not None


class ProxyOperation:
    def __init__(self, root=ROOT, system=None, *, owner_uid=0):
        self.path = root / "operation-guard" / RECORD
        self.system = ProxySystemd() if system is None else system
        self.owner_uid = owner_uid

    @contextmanager
    def _locked(self, *, create=False, exclusive=False, wait=False):
        if os.geteuid() != self.owner_uid:
            raise ProxyError()
        with guard._reservation_directory(self.path, self.owner_uid, create=create) as (_, fd):
            try:
                with guard._reservation_lock(fd, RECORD, self.owner_uid, exclusive=exclusive, create=create, wait=wait):
                    yield fd, guard.read_reservation(fd, RECORD, self.owner_uid)
            except FileNotFoundError:
                if guard._exists(fd, RECORD):
                    raise ProxyError() from None
                raise

    def _read_token(self, directory, reservation):
        token = guard.read_private_json(directory, TOKEN, self.owner_uid)
        if token is None and not guard._exists(directory, TOKEN):
            return None
        required = {
            "schema_version", "installation_id", "operation_id", "generation", "unit", "boot_id",
            "nonce", "worker_sha256", "request", "phase", "invocation_id", "completion",
        }
        if (
            not isinstance(token, dict) or token.keys() - {"handoff"} != required
            or type(token["schema_version"]) is not int or token["schema_version"] != 1
            or not probe._generation(token["generation"])
            or not _same_ticket(token, reservation)
            or ("scope_id" in reservation and token["unit"] != reservation["scope_id"])
            or ("handoff" in token and not _matches(SHA256, token["handoff"]))
            or not _matches(probe.BOOT_ID, token["boot_id"])
            or not _matches(NONCE, token["nonce"]) or not _matches(SHA256, token["worker_sha256"])
            or token["request"] != canonical_request(token["request"]) or token["phase"] not in PHASES
            or token["unit"] != _unit(token["installation_id"], token["operation_id"], token["generation"],
                                     token["request"], token["worker_sha256"], handoff=token.get("handoff"))
        ):
            raise ProxyError()
        phase = token["phase"]
        invo = token["invocation_id"]
        if phase in ("staging", "dispatching"):
            valid = invo is None and token["completion"] is None
        elif phase == "running":
            valid = probe._invocation(invo) and token["completion"] is None
        else:
            valid = probe._invocation(invo) and _known_completion(token, token["completion"])
        if not valid:
            raise ProxyError()
        return token

    def _write_json(self, directory, name, record):
        guard.write_private(directory, name, self.owner_uid, guard.encode_json(record))

    def prepare(self, installation, operation):
        """Read the next admissible generation without creating target state."""
        if not _matches(guard.IDENTIFIER, installation) or not _matches(guard.IDENTIFIER, operation):
            return _result('blocked')
        try:
            with self._locked() as (directory, current):
                if guard._exists(directory, _scope_directory(installation, operation)):
                    return _result('blocked')
                if current is None:
                    generation = 1
                else:
                    if current['installation_id'] != installation or current['state'] != 'released':
                        return _result('blocked')
                    if _matches(UNIT, current['scope_id']):
                        scope = _scope_directory(installation, current['operation_id'])
                        with guard.directory(scope, self.owner_uid, parent_fd=directory, require_mode=0o700) as previous:
                            token = self._read_token(previous, current)
                            if token is None or token['phase'] != 'release-verified':
                                return _result('blocked')
                    generation = current['generation'] + 1
                if not probe._generation(generation):
                    return _result('blocked')
                return {**_result('ready'), 'next_generation': generation}
        except FileNotFoundError:
            if not os.path.lexists(self.path):
                return {**_result('ready'), 'next_generation': 1}
            return _result('unknown')
        except guard.GuardBusy:
            return _result('blocked')
        except (OSError, ValueError):
            return _result('unknown')

    def _reserve(self, directory, previous, installation, operation, generation, request, worker_hash):
        if previous and (previous["state"] != "released" or previous["installation_id"] != installation):
            return None
        if previous and _matches(UNIT, previous["scope_id"]):
            prior_scope = _scope_directory(installation, previous["operation_id"])
            with guard.directory(prior_scope, self.owner_uid, parent_fd=directory, require_mode=0o700) as prior_fd:
                token = self._read_token(prior_fd, previous)
                if not self._verified_release(token):
                    raise ProxyError()
        next_generation = 1 if previous is None else previous["generation"] + 1
        if (
            not probe._generation(next_generation) or generation not in (None, next_generation)
            or guard._exists(directory, _scope_directory(installation, operation))
        ):
            return None
        reservation = _reservation(installation, operation, next_generation, request, worker_hash)
        self._write_json(directory, RECORD, reservation)
        return reservation

    def _boot_id(self):
        boot_id = self.system.boot_id()
        if not _matches(probe.BOOT_ID, boot_id):
            raise ProxyError()
        return boot_id

    def _new_token(self, directory, reservation, request, worker_hash, boot_id, *, handoff=None):
        token = {
            "schema_version": 1, **{key: reservation[key] for key in TICKET_FIELDS},
            "unit": reservation["scope_id"], "boot_id": boot_id, "nonce": secrets.token_hex(32),
            "worker_sha256": worker_hash, "request": request, "phase": "staging",
            "invocation_id": None, "completion": None,
        }
        if handoff is not None:
            token["handoff"] = handoff
        self._write_json(directory, TOKEN, token)
        return token

    def _stage(self, directory, reservation, token, request, worker_source, worker_hash):
        boot_id = self._boot_id()
        if token is None:
            token = self._new_token(directory, reservation, request, worker_hash, boot_id)
        existing = guard.read_private(directory, WORKER, self.owner_uid, max_bytes=MAX_WORKER_BYTES)
        if existing is None:
            guard.write_private(directory, WORKER, self.owner_uid, worker_source)
        elif existing != worker_source:
            raise ProxyError()
        # No caller may issue a start after seeing this durable intent, even if systemd is silent.
        token.update(phase="dispatching", boot_id=boot_id)
        self._write_json(directory, TOKEN, token)
        return token

    @staticmethod
    def _verified_release(token):
        return (
            token is not None and token["phase"] == "release-verified"
            and token["completion"]["outcome"] != "checkpoint-interrupted"
        )

    def _existing(self, action, directory, scoped, reservation, token):
        generation = reservation["generation"]
        phase = token["phase"]
        completion = token["completion"]
        if reservation["state"] == "released":
            if self._verified_release(token):
                return _result("released", "stopped", generation=generation, completion=completion)
            return _result("unknown", generation=generation)
        if phase in ("staging", "dispatching"):
            state = phase
            if phase == "dispatching":
                state = "pending" if probe.dispatch_confirmed(self.system, token) else "unknown"
            return _result("blocked" if action == "release" else state, generation=generation)
        execution = probe.execution_state(self.system, token)
        if completion is None:
            state = "running" if execution == "running" else "unknown"
            return _result("blocked" if action == "release" else state, execution, generation=generation)
        if execution == "stopped" and completion["outcome"] == "checkpoint-interrupted":
            return _result("checkpoint-interrupted", execution, generation=generation, completion=completion)
        if action != "release":
            return _result("terminal", execution, generation=generation, completion=completion)
        if execution != "stopped":
            return _result("blocked", execution, generation=generation)
        token["phase"] = "release-verified"
        try:
            self._write_json(scoped, TOKEN, token)
            self._write_json(directory, RECORD, {**reservation, "state": "released"})
        except (OSError, guard.GuardError):
            return _result("unknown", execution, changed=True, generation=generation)
        return _result("released", "stopped", changed=True, generation=generation, completion=completion)

    def _dispatch(self, token, scope):
        # Start outside the shared flock so a fast worker may claim the scope immediately.
        generation = token["generation"]
        accepted = self.system.start(token["unit"], self.path.parent / scope / WORKER, generation, token["worker_sha256"])
        return _result("pending" if accepted else "unknown", changed=True, generation=generation)

    def _handoff(self, installation, operation, generation, request, worker_source, predecessor):
        worker_hash = sha256(worker_source)
        ticket = {"installation_id": installation, "operation_id": operation, "generation": generation}
        scope = _scope_directory(installation, operation)
        old_scope = _scope_directory(installation, predecessor["operation_id"])
        writes_started = False
        try:
            with self._locked(exclusive=True) as (directory, current):
                if current is None or not _matches(UNIT, current["scope_id"]):
                    return _result("blocked")
                published = _same_ticket(current, ticket)
                if not published and (current["state"] != "active" or not _same_ticket(current, predecessor)):
                    return _result("blocked")
                with guard.directory(old_scope, self.owner_uid, parent_fd=directory, require_mode=0o700) as prior:
                    prior_token = self._read_token(prior, predecessor if published else current)
                    if not (
                        prior_token is not None and prior_token["phase"] == "terminal"
                        and prior_token["request"] == predecessor["request"]
                        and prior_token["completion"]["outcome"] == "checkpoint-interrupted"
                        and prior_token["completion"]["evidence"]["checkpoint"] == request["checkpoint"]
                        and (published or probe.execution_state(self.system, prior_token) == "stopped")
                    ):
                        return _result("blocked")
                    handoff = sha256(guard.encode_json(prior_token))
                    successor = _reservation(installation, operation, generation, request, worker_hash, handoff=handoff)
                    if published and current["scope_id"] != successor["scope_id"]:
                        return _result("blocked")
                    intent = {"schema_version": 1, "predecessor_sha256": handoff, "successor": successor}
                    existing = guard.read_private(prior, HANDOFF, self.owner_uid)
                    if existing is None:
                        if published or guard._exists(directory, scope):
                            return _result("blocked")
                        writes_started = True
                        self._write_json(prior, HANDOFF, intent)
                    elif existing != guard.encode_json(intent):
                        return _result("blocked")
                    if not published:
                        os.fsync(prior)
                writes_started = not published
                with guard.directory(scope, self.owner_uid, parent_fd=directory, require_mode=0o700,
                                     create_mode=None if published else 0o700) as scoped:
                    token = self._read_token(scoped, successor)
                    if token is None and not published:
                        token = self._new_token(scoped, successor, request, worker_hash, self._boot_id(), handoff=handoff)
                    if token is None or token.get("handoff") != handoff or token["request"] != request:
                        raise ProxyError()
                    if not published:
                        if token["phase"] != "staging":
                            raise ProxyError()
                        # Make the linked successor durable before replacing the one active reservation.
                        os.fsync(scoped)
                        os.fsync(directory)
                        self._write_json(directory, RECORD, successor)
                    if current["state"] == "released" or token["phase"] != "staging":
                        return self._existing("handoff", directory, scoped, current, token)
                    writes_started = True
                    os.fsync(directory)
                    token = self._stage(scoped, successor, token, request, worker_source, worker_hash)
            return self._dispatch(token, scope)
        except (FileNotFoundError, guard.GuardBusy):
            return _result("blocked")
        except (OSError, ValueError, probe.ProbeError):
            return _result("unknown", changed=writes_started)

    def handle(self, action, installation_id, operation_id, generation=None, *, request=None, worker_source=None,
               predecessor=None):
        submits = action in ("submit", "handoff")
        if (
            action not in ("submit", "observe", "release", "handoff")
            or not _matches(guard.IDENTIFIER, installation_id) or not _matches(guard.IDENTIFIER, operation_id)
            or (generation is not None and not probe._generation(generation))
            or (not submits and worker_source is not None)
            or (action != "handoff" and predecessor is not None)
        ):
            return _result("blocked")
        try:
            request = canonical_request(request) if submits or request is not None else None
            if submits and (
                type(worker_source) is not bytes or not 0 < len(worker_source) <= MAX_WORKER_BYTES
            ):
                raise ProxyError()
            if action == "handoff":
                predecessor = _predecessor(predecessor, installation_id, operation_id, generation, request)
        except ProxyError:
            return _result("blocked")
        if action == "handoff":
            return self._handoff(installation_id, operation_id, generation, request, worker_source, predecessor)
        submitting = action == "submit"
        worker_hash = sha256(worker_source) if submitting else None
        scope = _scope_directory(installation_id, operation_id)
        writes_started = False
        try:
            with self._locked(create=submitting, exclusive=action != "observe") as (directory, reservation):
                if reservation is None or (installation_id, operation_id) != (
                    reservation["installation_id"], reservation["operation_id"],
                ):
                    if not submitting:
                        return _result("empty" if reservation is None and action == "observe" else "blocked")
                    if (
                        reservation is not None and reservation["installation_id"] == installation_id
                        and generation is not None and generation <= reservation["generation"]
                        and not guard._exists(directory, scope)
                    ):
                        # No scope for this ticket was ever staged and its generation cannot be used now.
                        return _result("unadmitted", "stopped", generation=generation)
                    reservation = self._reserve(
                        directory, reservation, installation_id, operation_id, generation, request, worker_hash,
                    )
                    writes_started = reservation is not None
                if (
                    reservation is None or not _matches(UNIT, reservation["scope_id"])
                    or generation not in (None, reservation["generation"])
                ):
                    return _result("blocked")
                generation = reservation["generation"]
                if submitting and reservation["scope_id"] != _unit(installation_id, operation_id, generation, request, worker_hash):
                    return _result("blocked")
                staging = submitting and reservation["state"] == "active"
                try:
                    with guard.directory(scope, self.owner_uid, parent_fd=directory,
                                         create_mode=0o700 if staging else None, require_mode=0o700) as scoped:
                        token = self._read_token(scoped, reservation)
                        if token is not None and request is not None and request != token["request"]:
                            return _result("blocked")
                        if staging and (token is None or token["phase"] == "staging"):
                            writes_started = True
                            os.fsync(directory)
                            token = self._stage(scoped, reservation, token, request, worker_source, worker_hash)
                        elif token is not None:
                            result = self._existing(action, directory, scoped, reservation, token)
                            if result["state"] != "released" or not result["changed"]:
                                return result
                        else:
                            return _result("blocked" if action == "release" else "unknown", generation=generation)
                except FileNotFoundError:
                    return _result("blocked" if action == "release" else "unknown", generation=generation)
            if submitting:
                return self._dispatch(token, scope)
            self.system.stop(token["unit"])
            return result
        except FileNotFoundError:
            return _result("empty" if action == "observe" else "blocked")
        except guard.GuardBusy:
            return _result("blocked")
        except (OSError, ValueError, probe.ProbeError):
            return _result("unknown", changed=writes_started)

    def run_worker(self, generation, adapter):
        if not probe._generation(generation):
            return False
        try:
            with self._locked(exclusive=True, wait=True) as (directory, reservation):
                if (
                    reservation is None or reservation["state"] != "active" or generation != reservation["generation"]
                    or not _matches(UNIT, reservation["scope_id"])
                ):
                    return False
                scope = _scope_directory(reservation["installation_id"], reservation["operation_id"])
                with guard.directory(scope, self.owner_uid, parent_fd=directory, require_mode=0o700) as scoped:
                    token = self._read_token(scoped, reservation)
                    invocation, group = self.system.worker_identity()
                    worker = guard.read_private(scoped, WORKER, self.owner_uid, max_bytes=MAX_WORKER_BYTES)
                    if not (
                        token is not None and token["phase"] == "dispatching" and token["boot_id"] == self.system.boot_id()
                        and worker is not None and sha256(worker) == token["worker_sha256"]
                        and probe._invocation(invocation) and group == probe.group_for(token["unit"])
                    ):
                        return False
                    token.update(phase="running", invocation_id=invocation)
                    self._write_json(scoped, TOKEN, token)
            context = {key: token[key] for key in (
                "installation_id", "operation_id", "generation", "boot_id", "invocation_id", "unit",
            )}
            context.update(binding=_binding(token), request=dict(token["request"]), worker_path=self.path.parent / scope / WORKER)
            try:
                completion = adapter(context)
            except Exception:
                return False
            if not _known_completion(token, completion):
                return False
            with self._locked(exclusive=True, wait=True) as (directory, current_reservation):
                if reservation != current_reservation:
                    return False
                with guard.directory(scope, self.owner_uid, parent_fd=directory, require_mode=0o700) as scoped:
                    if token != self._read_token(scoped, reservation):
                        return False
                    token.update(phase="terminal", completion=completion)
                    self._write_json(scoped, TOKEN, token)
            return True
        except (OSError, ValueError, probe.ProbeError):
            return False
