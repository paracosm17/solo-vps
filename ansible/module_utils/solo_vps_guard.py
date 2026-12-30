"""Target-side lock and sanitized durable reservation reader."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat


IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
OPEN_SAFE = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
MAX_GENERATION = 2**63 - 1
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
PROXY_UNIT = re.compile(r"solo-vps-proxy-[0-9a-f]{64}\.service")
PLATFORM_UNIT = re.compile(r"solo-vps-platform-[0-9a-f]{64}\.service")
SETUP_UNIT = re.compile(r"solo-vps-setup-[0-9a-f]{64}\.service")
MAINTENANCE_UNIT = re.compile(r"solo-vps-maintenance-[0-9a-f]{64}\.service")
REBUILD_UNIT = re.compile(r"solo-vps-rebuild-[0-9a-f]{64}\.service")
SCOPE_UNITS = {"proxy": PROXY_UNIT, "platform": PLATFORM_UNIT, "setup": SETUP_UNIT,
               "maintenance": MAINTENANCE_UNIT, "rebuild": REBUILD_UNIT}
PROXY_NONCE = re.compile(r"[0-9a-f]{64}")
PROXY_ADMIN = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
PROXY_CHECKPOINT = re.compile(r"/var/lib/solo-vps/checkpoints/proxy-[A-Za-z0-9_-]{1,64}")
PROXY_VERSION = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}")
PROXY_MODES = ("upgrade", "resume", "rollback")
PROXY_PHASES = ("staging", "dispatching", "running", "terminal", "release-verified")
TICKET_FIELDS = ("installation_id", "operation_id", "generation")
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
INVOCATION_ID = re.compile(r"[0-9a-f]{32}")


class GuardError(ValueError):
    pass


class GuardBusy(GuardError):
    pass


class ProxyError(GuardError):
    """The fixed proxy request, token or completion could not be verified."""


@contextmanager
def directory(path, owner_uid, *, parent_fd=None, create_mode=None, require_mode=None):
    """Open a real, owner-controlled directory without following its final name."""
    if create_mode is not None:
        try:
            os.mkdir(path, create_mode, dir_fd=parent_fd)
        except FileExistsError:
            pass
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | OPEN_SAFE, dir_fd=parent_fd)
    try:
        info = os.fstat(fd)
        mode = stat.S_IMODE(info.st_mode)
        if info.st_uid != owner_uid or mode & 0o022 or (require_mode is not None and mode != require_mode):
            raise GuardError("operation guard directory ownership or mode is unsafe")
        yield fd
    finally:
        os.close(fd)


def _private(info, owner_uid):
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == owner_uid
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_nlink == 1
    )


@contextmanager
def _private_file(dir_fd, name, owner_uid, *, create=False, unless_exists=None):
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        if not create:
            raise
        if unless_exists is not None and _exists(dir_fd, unless_exists):
            raise GuardError("operation reservation exists without a lock")
        try:
            fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_RDWR | OPEN_SAFE, 0o600, dir_fd=dir_fd)
        except FileExistsError:
            # A competing acquisition may have created the shared inode.
            with _private_file(dir_fd, name, owner_uid) as fd:
                yield fd
            return
    else:
        if not _private(info, owner_uid):
            raise GuardError("operation guard file ownership or mode is unsafe")
        try:
            fd = os.open(name, os.O_RDONLY | OPEN_SAFE, dir_fd=dir_fd)
        except FileNotFoundError as exc:
            raise GuardError("operation guard file changed while opening") from exc
    try:
        _check_private_file(dir_fd, name, fd, owner_uid)
        yield fd
    finally:
        os.close(fd)


def _check_private_file(dir_fd, name, fd, owner_uid):
    current = os.fstat(fd)
    try:
        named = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError as exc:
        raise GuardError("operation guard file was removed") from exc
    if not _private(current, owner_uid) or not os.path.samestat(current, named):
        raise GuardError("operation guard file ownership or mode is unsafe")


def _exists(dir_fd, name):
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


@contextmanager
def _reservation_directory(path, owner_uid, *, create=False):
    root = path.parent.parent
    with ExitStack() as stack:
        if create:
            parent_fd = stack.enter_context(directory(root.parent, owner_uid))
            root_fd = stack.enter_context(directory(root.name, owner_uid, parent_fd=parent_fd, create_mode=0o755))
        else:
            root_fd = stack.enter_context(directory(root, owner_uid))
        with directory(
            path.parent.name, owner_uid, parent_fd=root_fd,
            create_mode=0o700 if create else None, require_mode=0o700,
        ) as guard_fd:
            if create:
                os.fsync(root_fd)
                os.fsync(parent_fd)
            yield root_fd, guard_fd


@contextmanager
def private_lock(dir_fd, name, owner_uid, *, exclusive=False, create=False, unless_exists=None, wait=False):
    """Flock a safe, stable inode until the caller exits."""
    with _private_file(dir_fd, name, owner_uid, create=create, unless_exists=unless_exists) as fd:
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(fd, mode if wait else mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise GuardBusy("target operation reservation is active or cannot be verified") from exc
        _check_private_file(dir_fd, name, fd, owner_uid)
        yield


PLAY_WRITER = "ansible-writer.json"


@contextmanager
def _reservation_lock(dir_fd, record_name, owner_uid, *, exclusive=False, create=None, wait=False,
                      play_transition=False):
    with private_lock(
        dir_fd, f".{record_name}.lock", owner_uid, exclusive=exclusive,
        create=exclusive if create is None else create, unless_exists=record_name, wait=wait,
    ):
        # Ansible uses a new remote process for each task. Keep a separate
        # durable claim across handlers, without hiding the setup receipt.
        if not play_transition and exclusive and _exists(dir_fd, PLAY_WRITER):
            raise GuardBusy("Ansible writer pending")
        yield


def read_private(dir_fd, name, owner_uid, *, max_bytes=65536):
    try:
        with _private_file(dir_fd, name, owner_uid) as fd:
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(max_bytes + 1)
    except FileNotFoundError:
        return None
    if len(data) > max_bytes:
        raise GuardError("private operation file is too large")
    return data


def write_private(dir_fd, name, owner_uid, content):
    temporary = f".{name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | OPEN_SAFE, 0o600, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            if os.fstat(fd).st_uid != owner_uid:
                raise GuardError("private operation file has an unexpected owner")
            os.fchmod(fd, 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(fd)
        os.replace(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        os.fsync(dir_fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=dir_fd)
        except FileNotFoundError:
            pass


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GuardError("private operation record has duplicate fields")
        result[key] = value
    return result


def read_private_json(dir_fd, name, owner_uid):
    data = read_private(dir_fd, name, owner_uid)
    if data is None:
        return None
    try:
        return json.loads(data, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as exc:
        raise GuardError("private operation record is malformed") from exc


def encode_json(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def delegation_settled(job, read):
    """Run under the host lock. A new request also needs that lock.

    Only terminal records are stable while we hold it. An owner's later
    revoked request can supersede an already closed permission for this host.
    This is accounting only. It never authorizes or resumes installation.
    """
    if job is None or "permission" not in job:
        return True
    try:
        raw = read(Path("/var/lib/solo-vps-agent/permission.json"))
        row = json.loads(raw, object_pairs_hook=_unique_fields)
        if (not isinstance(row, dict) or len(raw) > 65536 or encode_json(row) != raw
                or set(row) != {"request", "phase", "installer", "signature"}):
            return False
        req, plan = row["request"], job["plan"]
        target = encode_json([plan[k] for k in ("machine", "installation", "session")])
        component = plan["component"]
        if (component not in ("debian", "ubuntu") or req["schema"] != f"solo-vps-{component}-v1"
                or req["action"] != f"{component}.install-security-plan"
                or req["target"] != hashlib.sha256(target).hexdigest()
                or not all(re.fullmatch("[0-9a-f]{64}", s) for s in (job["permission"], req["operation"]))):
            return False
        if req["operation"] != job["permission"]:
            return (row["phase"] == "REVOKED" and row["installer"] is None
                    and type(req["generation"]) is int and req["generation"] > 1)
        if req["plan_id"] != job["key"] or req["boot"] != plan["boot"] or req["packages"] != plan["changes"]:
            return False
        if job["state"] == "CANCELLED":
            return row["phase"] == "CANCELLED" and row["installer"] is None
        return (job["state"] == "VERIFIED" and row["phase"] == "DONE" and row["installer"] == job["installer"]
                and isinstance(row["signature"], str) and 0 < len(row["signature"]) <= 4096)
    except (GuardError, OSError, KeyError, TypeError, ValueError, RecursionError):
        return False


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def sha256(content):
    return "sha256:" + hashlib.sha256(content).hexdigest()


def proxy_canonical_request(request):
    fields = {"mode", "admin_user", "checkpoint", "manifest_sha256"}
    if not isinstance(request, dict) or request.keys() - {"interrupt"} != fields:
        raise ProxyError()
    mode = request["mode"]
    checkpoint = request["checkpoint"]
    interrupt = request.get("interrupt", False)
    if (
        mode not in PROXY_MODES or not _matches(PROXY_ADMIN, request["admin_user"])
        or not _matches(DIGEST, request["manifest_sha256"])
        or (checkpoint is not None and not _matches(PROXY_CHECKPOINT, checkpoint))
        or (mode == "rollback" and checkpoint is None)
        or (mode == "upgrade" and checkpoint is not None)
        or type(interrupt) is not bool or (interrupt and mode == "rollback")
    ):
        raise ProxyError()
    return {**request, "interrupt": interrupt}


def _generation(value):
    return type(value) is int and 1 <= value <= MAX_GENERATION


def _invocation(value):
    return _matches(INVOCATION_ID, value) and value != "0" * 32


def proxy_scope_directory(installation_id, operation_id):
    digest = hashlib.sha256(encode_json([installation_id, operation_id])).hexdigest()
    return "proxy-" + digest


def proxy_unit(installation_id, operation_id, generation, request, worker_sha256, *,
               handoff=None, reservation_schema=1, predecessor_sha256=None):
    fields = [installation_id, operation_id, generation, request, worker_sha256]
    if handoff is not None:
        fields.append(handoff)
    if reservation_schema == 2:
        fields.append({"reservation_schema": 2, "predecessor_sha256": predecessor_sha256})
    scope = encode_json(fields)
    return "solo-vps-proxy-" + hashlib.sha256(scope).hexdigest() + ".service"


def proxy_binding(token):
    return sha256(encode_json({
        key: value for key, value in token.items() if key not in {"phase", "completion"}
    }))


def proxy_known_completion(token, receipt):
    if (
        not isinstance(receipt, dict) or receipt.keys() != {"schema_version", "binding", "outcome", "evidence"}
        or type(receipt["schema_version"]) is not int or receipt["schema_version"] != 1
        or receipt["binding"] != proxy_binding(token) or not isinstance(receipt["evidence"], dict)
    ):
        return False
    evidence = receipt["evidence"]
    if receipt["outcome"] == "complete":
        return (
            evidence.keys() == {"changed", "version", "checkpoint"} and type(evidence["changed"]) is bool
            and _matches(PROXY_VERSION, evidence["version"])
            and (_matches(PROXY_CHECKPOINT, evidence["checkpoint"]) if evidence["changed"] else evidence["checkpoint"] is None)
            and (token["request"]["checkpoint"] is None or evidence["checkpoint"] == token["request"]["checkpoint"])
        )
    if receipt["outcome"] == "checkpoint-interrupted":
        return (
            token["request"]["mode"] != "rollback" and evidence.keys() == {"checkpoint"}
            and _matches(PROXY_CHECKPOINT, evidence["checkpoint"])
            and (token["request"]["checkpoint"] is None or evidence["checkpoint"] == token["request"]["checkpoint"])
        )
    # A handoff inherits a checkpoint that pre-mutation failure cannot resolve.
    return (
        "handoff" not in token and receipt["outcome"] == "failed-before-dispatch"
        and evidence == {"reason": "pre-mutation-check-failed"}
    )


def read_proxy_token(directory, reservation, owner_uid):
    token = read_private_json(directory, "operation.json", owner_uid)
    if token is None and not _exists(directory, "operation.json"):
        return None
    required = {
        "schema_version", "installation_id", "operation_id", "generation", "unit", "boot_id",
        "nonce", "worker_sha256", "request", "phase", "invocation_id", "completion",
    }
    if (
        not isinstance(token, dict) or token.keys() - {"handoff", "predecessor_sha256", "reservation_schema"} != required
        or type(token["schema_version"]) is not int or token["schema_version"] != 1
        or not _generation(token["generation"])
        or not all(token[key] == reservation[key] for key in TICKET_FIELDS)
        or ("scope_id" in reservation and token["unit"] != reservation["scope_id"])
        or ("reservation_schema" in token and (type(token["reservation_schema"]) is not int
                                                or token["reservation_schema"] != 2))
        or ("predecessor_sha256" in token and (token.get("reservation_schema") != 2
                                              or not _matches(DIGEST, token["predecessor_sha256"])))
        or (token.get("reservation_schema") == 2 and
            (("predecessor_sha256" in token) != (token["generation"] > 1)))
        or ("handoff" in token and (not _matches(DIGEST, token["handoff"]) or
                                    (token.get("reservation_schema") == 2
                                     and token["handoff"] != token.get("predecessor_sha256"))))
        or not _matches(BOOT_ID, token["boot_id"])
        or not _matches(PROXY_NONCE, token["nonce"]) or not _matches(DIGEST, token["worker_sha256"])
        or token["request"] != proxy_canonical_request(token["request"]) or token["phase"] not in PROXY_PHASES
        or token["unit"] != proxy_unit(token["installation_id"], token["operation_id"], token["generation"],
                                   token["request"], token["worker_sha256"], handoff=token.get("handoff"),
                                   reservation_schema=token.get("reservation_schema", 1),
                                   predecessor_sha256=token.get("predecessor_sha256"))
    ):
        raise ProxyError()
    if reservation.get("schema_version") == 2 and (
        reservation["operation_kind"] != "proxy" or token.get("reservation_schema") != 2
        or reservation["request_sha256"] != sha256(encode_json(token["request"]))
        or reservation["predecessor_sha256"] != token.get("predecessor_sha256")
    ):
        raise ProxyError()
    if reservation.get("schema_version") == 1 and "reservation_schema" in token:
        raise ProxyError()
    phase = token["phase"]
    invo = token["invocation_id"]
    if phase in ("staging", "dispatching"):
        valid = invo is None and token["completion"] is None
    elif phase == "running":
        valid = _invocation(invo) and token["completion"] is None
    else:
        valid = _invocation(invo) and proxy_known_completion(token, token["completion"])
    if not valid:
        raise ProxyError()
    return token


def validate_reservation(record):
    """Validate the private shape before any scope-specific interpretation."""
    common = {"schema_version", "state", "installation_id", "operation_id", "scope_id", "generation"}
    if (
        not isinstance(record, dict) or not common <= record.keys()
        or type(record["schema_version"]) is not int
        or record["schema_version"] not in (1, 2)
        or record["state"] not in ("active", "released")
        or not _generation(record["generation"])
        or any(not _matches(IDENTIFIER, record[key]) for key in ("installation_id", "operation_id", "scope_id"))
    ):
        raise GuardError("operation reservation has an unknown schema or identity")
    if record["schema_version"] == 1:
        if record.keys() != common:
            raise GuardError("operation reservation has an unknown schema")
        return record
    required = common | {"operation_kind", "request_sha256", "predecessor_sha256"}
    if record["state"] == "released":
        required.add("release_proof_sha256")
    if (
        record.keys() != required
        or not isinstance(record["operation_kind"], str) or record["operation_kind"] not in SCOPE_UNITS
        or not _matches(SCOPE_UNITS[record["operation_kind"]], record["scope_id"])
        or not _matches(DIGEST, record["request_sha256"])
        or (record["operation_kind"] in ("maintenance", "rebuild") and (
            record["state"] != "active" or record["generation"] != 1
            or record["scope_id"] != "solo-vps-" + record["operation_kind"] + "-" + record["operation_id"] + ".service"
            or record["request_sha256"] != "sha256:" + record["operation_id"]))
        or (record["predecessor_sha256"] is not None and not _matches(DIGEST, record["predecessor_sha256"]))
        or (record["generation"] == 1 and record["predecessor_sha256"] is not None)
        or (record["generation"] > 1 and record["predecessor_sha256"] is None)
        or (record["state"] == "released" and not _matches(DIGEST, record["release_proof_sha256"]))
    ):
        raise GuardError("operation reservation has an unknown schema or scope")
    return record


def verified_release(dir_fd, record, owner_uid):
    """Verify the fixed kind's persisted terminal proof under the common lock.

    Platform completion has no qualified provider yet. Never infer release from
    an arbitrary scope string or a well-formed digest alone.
    """
    validate_reservation(record)
    if record["state"] != "released" or not _matches(PROXY_UNIT, record["scope_id"]):
        raise GuardError("operation reservation has no reviewed release proof")
    scope = proxy_scope_directory(record["installation_id"], record["operation_id"])
    try:
        with directory(scope, owner_uid, parent_fd=dir_fd, require_mode=0o700) as scoped:
            token = read_proxy_token(scoped, record, owner_uid)
    except FileNotFoundError as exc:
        raise GuardError("operation reservation release proof is missing") from exc
    if not (
        token is not None and token["phase"] == "release-verified"
        and token["completion"]["outcome"] != "checkpoint-interrupted"
        and (record["schema_version"] == 1 or record["release_proof_sha256"] == sha256(encode_json(token)))
    ):
        raise GuardError("operation reservation release proof could not be verified")
    return token


def predecessor_digest(dir_fd, record, owner_uid):
    token = verified_release(dir_fd, record, owner_uid)
    return sha256(encode_json({"reservation": record, "token": token}))


def read_reservation(dir_fd, name, owner_uid):
    record = read_private_json(dir_fd, name, owner_uid)
    if record is None and not _exists(dir_fd, name):
        return None
    validate_reservation(record)
    if record["state"] == "released":
        verified_release(dir_fd, record, owner_uid)
    return record


def _durable_state(dir_fd, name, owner_uid):
    if _exists(dir_fd, PLAY_WRITER):
        return "active"
    record = read_reservation(dir_fd, name, owner_uid)
    return "empty" if record is None else record["state"]


def read_state(path: Path, owner_uid: int) -> str:
    """Observe the existing lock and record without creating either on disk."""
    try:
        with _reservation_directory(path, owner_uid) as (_, dir_fd):
            try:
                with _reservation_lock(dir_fd, path.name, owner_uid):
                    return _durable_state(dir_fd, path.name, owner_uid)
            except FileNotFoundError:
                # A record without its lock is inconsistent. On a first-run race,
                # retry if the lock appeared while we checked for the record.
                record_exists = _exists(dir_fd, path.name)
                try:
                    with _reservation_lock(dir_fd, path.name, owner_uid):
                        return _durable_state(dir_fd, path.name, owner_uid)
                except FileNotFoundError:
                    return "unknown" if record_exists else "empty"
    except FileNotFoundError:
        return "empty"
    except GuardBusy:
        return "active"
    except (GuardError, OSError):
        return "unknown"


@contextmanager
def preflight_reservation(path: Path, owner_uid: int):
    """Lease the existing guard inode and refuse an active/invalid durable record."""
    with _reservation_directory(path, owner_uid, create=True) as (root_fd, dir_fd):
        with _reservation_lock(dir_fd, path.name, owner_uid, exclusive=True):
            if _durable_state(dir_fd, path.name, owner_uid) == "active":
                raise GuardBusy("target operation reservation is active or cannot be verified")
            yield root_fd
