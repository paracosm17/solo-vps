"""Target-side lock and sanitized durable reservation reader."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat


IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
OPEN_SAFE = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK


class GuardError(ValueError):
    pass


class GuardBusy(GuardError):
    pass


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


def _reservation_lock(dir_fd, record_name, owner_uid, *, exclusive=False, create=None, wait=False):
    return private_lock(
        dir_fd, f".{record_name}.lock", owner_uid, exclusive=exclusive,
        create=exclusive if create is None else create, unless_exists=record_name, wait=wait,
    )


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


def read_reservation(dir_fd, name, owner_uid):
    record = read_private_json(dir_fd, name, owner_uid)
    if record is None and not _exists(dir_fd, name):
        return None
    keys = {"schema_version", "state", "installation_id", "operation_id", "scope_id", "generation"}
    if (
        not isinstance(record, dict)
        or set(record) != keys
        or type(record["schema_version"]) is not int
        or record["schema_version"] != 1
        or record["state"] not in ("active", "released")
        or type(record["generation"]) is not int
        or record["generation"] < 1
    ):
        raise GuardError("operation reservation has an unknown schema")
    for key in ("installation_id", "operation_id", "scope_id"):
        value = record[key]
        if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
            raise GuardError("operation reservation identity is invalid")
    return record


def _durable_state(dir_fd, name, owner_uid):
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
