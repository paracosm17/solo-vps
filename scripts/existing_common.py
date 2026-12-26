"""Local operator files and redacted, single-line replies for the existing-host workflows."""
from contextlib import contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

HEX = re.compile("[a-f0-9]{64}")


class Stop(ValueError):
    """Only constant, public reason codes may be carried here."""


def require(ok, reason="INPUT_INVALID"):
    if not ok:
        raise Stop(reason)


def unique(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs))
    return value


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def private_dir(path):
    require(path.is_absolute() and path != Path("/") and path.resolve(strict=True) == path, "UNSAFE_PATH")
    for parent in (path, *path.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid in (0, os.getuid()), "UNSAFE_PATH")
        if parent == path:
            require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, "UNSAFE_PATH")
        else:
            require(not info.st_mode & 0o022 or (info.st_uid == 0 and info.st_mode & stat.S_ISVTX), "UNSAFE_PATH")
    return path


def workspace(path, purpose):
    private_dir(path)
    excluded = {"solo-vps", "operation-guard", ".git", "coolify", "state", "state-recovered",
                "cli", "solo-custody", "solo-observer", "solo-inputs", "solo-exports", "solo-reader"}
    require(path.name == purpose and not excluded.intersection(path.parent.parts)
            and not path.is_relative_to(Path(__file__).resolve().parents[1])
            and not any(os.path.lexists(parent / ".git") for parent in (path, *path.parents)), "STAGING_REQUIRED")
    return path


def same_directory(path, fd):
    require(os.path.samestat(private_dir(path).stat(), os.fstat(fd)), "DIRECTORY_CHANGED")


def read(path, limit=262144):
    private_dir(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= limit, "UNSAFE_FILE")
        data = stream.read(limit + 1)
        require(len(data) == info.st_size and os.fstat(fd).st_ctime_ns == info.st_ctime_ns, "FILE_CHANGED")
        return data


@contextmanager
def lock(path):
    fd = os.open(private_dir(path), os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("OPERATION_ACTIVE") from None
        yield fd
    finally:
        os.close(fd)


def publish(stage, target, code="PUBLISH_CONFLICT"):
    # Linux AT_FDCWD and RENAME_NOREPLACE, same private directory.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    require(rename(-100, os.fsencode(stage), -100, os.fsencode(target), 1) == 0, code)


def save(path, data, *, previous=None):
    """Create without replacement or replace under the caller's directory lease."""
    private_dir(path.parent)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if previous is None:
            publish(temp, path, "FILE_CONFLICT")
        else:
            require(read(path) == previous, "STATE_CHANGED")
            os.replace(temp, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def reply(scope, call):
    try:
        fields = call()
        code = fields.pop("exit_code", 0)
    except Stop as error:
        fields, code = dict(reason_code=str(error)), 2
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, IndexError,
            RecursionError, subprocess.SubprocessError):
        fields, code = dict(reason_code="CHECK_INPUTS"), 2
    print(encode(dict(schema="solo-vps." + scope + ".v1", request_ok=code == 0, exit_code=code,
                      **fields)).decode(), end="")
    return code
