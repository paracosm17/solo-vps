"""Closed, bounded file sets for a dedicated uploads directory. No tar extraction."""
import base64
import os
from pathlib import Path
import stat
import tempfile

from scripts.existing_common import digest, encode, publish, require
from scripts.portable_init import sync
from scripts.portable_model import COUNT, LIMIT, UID


def path_parts(name):
    parts = name.split("/")
    require(1 <= len(parts) <= 16 and len(name.encode()) <= 1024
            and all(part not in ("", ".", "..") and part.isprintable()
                    and "\\" not in part and len(part.encode()) <= 255 for part in parts), "FILE_NAME")
    return parts


def scan(folder):
    root = folder.lstat()
    require(stat.S_ISDIR(root.st_mode) and root.st_uid == root.st_gid == 0
            and stat.S_IMODE(root.st_mode) == 0o700, "FILES_NOT_FENCED")
    entries = {}
    total = 0

    def visit(parent):
        nonlocal total
        before = parent.lstat()
        for path in parent.iterdir():
            require(len(entries) < COUNT, "TOO_MANY_FILES")
            name = path.relative_to(folder).as_posix()
            path_parts(name)
            info = path.lstat()
            mode = stat.S_IMODE(info.st_mode)
            require(info.st_dev == root.st_dev and info.st_uid == info.st_gid == UID and mode <= 0o777
                    and not mode & 0o022, "UNSAFE_UPLOAD")
            if stat.S_ISDIR(info.st_mode):
                require(mode & 0o700 == 0o700, "DIRECTORY_MODE")
                entries[name] = [mode, None]
                visit(path)
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and mode & 0o400, "UNSAFE_UPLOAD")
                total += info.st_size
                require(total <= LIMIT, "TRANSFER_LIMIT")
                fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as file:
                    require(os.path.samestat(info, os.fstat(fd)), "FILES_CHANGED")
                    raw = file.read(info.st_size + 1)
                    require(len(raw) == info.st_size and info.st_ctime_ns == os.fstat(fd).st_ctime_ns, "FILES_CHANGED")
                entries[name] = [mode, base64.b64encode(raw).decode()]
        require(parent.lstat().st_ctime_ns == before.st_ctime_ns, "FILES_CHANGED")

    visit(folder)
    return entries, total


def contents(entries):
    require(type(entries) is dict and len(entries) <= COUNT, "TOO_MANY_FILES")
    result = {}
    total = 0
    for name in sorted(entries):
        parts = path_parts(name)
        item = entries[name]
        require(type(item) is list and len(item) == 2, "INVALID_ENTRY")
        mode, raw = item
        require(type(mode) is int and 0 <= mode <= 0o777 and not mode & 0o022, "UNSAFE_UPLOAD")
        if len(parts) > 1:
            parent = "/".join(parts[:-1])
            require(parent in result and result[parent][1] is None, "DIRECTORY_MISSING")
        if raw is None:
            require(mode & 0o700 == 0o700, "DIRECTORY_MODE")
        else:
            require(mode & 0o400 and isinstance(raw, str), "FILE_MODE")
            raw = base64.b64decode(raw, validate=True)
            total += len(raw)
            require(total <= LIMIT, "TRANSFER_LIMIT")
        result[name] = (mode, raw)
    return result, total


def restore(folder, entries):
    checked, _ = contents(entries)
    if os.path.lexists(folder):
        require(scan(folder)[0] == entries, "TARGET_FILES_DIFFER")
        # An earlier restore can have died after rename and before fsync.
        sync(folder.parent)
        return
    with tempfile.TemporaryDirectory(prefix=".incoming-", dir=folder.parent.parent) as temp:
        stage = Path(temp) / "data"
        stage.mkdir(mode=0o700)
        directories = [stage]
        for name, (mode, data) in checked.items():
            path = stage / name
            if data is None:
                path.mkdir()
                directories.append(path)
                os.chown(path, UID, UID)
                path.chmod(mode)
            else:
                with path.open("xb") as out:
                    out.write(data)
                    out.flush()
                    os.fchown(out.fileno(), UID, UID)
                    os.fchmod(out.fileno(), mode)
                    os.fsync(out.fileno())
        for directory in reversed(directories):
            sync(directory)
        require(scan(stage)[0] == entries, "FILES_CHANGED")
        publish(stage, folder, "TARGET_OCCUPIED")
        sync(folder.parent)


def proof(db, entries):
    require(isinstance(db, str) and len(db) == 64, "DATABASE_PROOF")
    return digest(encode([db, digest(encode(entries))]))
