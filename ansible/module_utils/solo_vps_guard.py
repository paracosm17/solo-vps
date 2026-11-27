"""Target-side lock and sanitized durable reservation reader."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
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
            yield root_fd, guard_fd


@contextmanager
def private_lock(dir_fd, name, owner_uid, *, exclusive=False, create=False, unless_exists=None):
    """Take a nonblocking flock on a safe, stable inode until the caller exits."""
    with _private_file(dir_fd, name, owner_uid, create=create, unless_exists=unless_exists) as fd:
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise GuardBusy("target operation reservation is active or cannot be verified") from exc
        _check_private_file(dir_fd, name, fd, owner_uid)
        yield


def _reservation_lock(dir_fd, record_name, owner_uid, *, exclusive=False):
    return private_lock(
        dir_fd, f".{record_name}.lock", owner_uid, exclusive=exclusive,
        create=exclusive, unless_exists=record_name,
    )


def _durable_state(dir_fd, name, owner_uid):
    try:
        with _private_file(dir_fd, name, owner_uid) as fd:
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(65537)
    except FileNotFoundError:
        return "empty"
    if len(data) > 65536:
        raise GuardError("operation reservation is too large")
    try:
        record = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise GuardError("operation reservation is malformed") from exc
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
    return record["state"]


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
