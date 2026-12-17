"""Narrow repair of the historical Ubuntu 0002 controller layout."""

from pathlib import Path
import os
import stat
import sys


def secure_default(venv, collections, home):
    data = home / ".local/share/solo-vps"
    tools = data / "toolchain"
    if venv != tools / "qa" or collections != tools / "ansible-collections":
        return  # Custom layouts are owner-managed.
    if not os.path.lexists(tools):
        return
    uid = os.geteuid()
    for part in (*reversed(data.parents), data):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (uid, 0)
                or (info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX))):
            raise ValueError()
    root = data.lstat()
    if root.st_uid != uid or stat.S_IMODE(root.st_mode) != 0o700:
        # Owners may have opted into a shared layout. Never repair it automatically.
        return
    changes = []
    binary = venv / "bin/ansible-playbook"
    for part in (tools, collections, venv, venv / "bin", binary):
        if not os.path.lexists(part):
            continue
        info = part.lstat()
        valid = (stat.S_ISREG(info.st_mode) and info.st_nlink == 1) if part == binary else stat.S_ISDIR(info.st_mode)
        if not valid or info.st_uid != uid or info.st_mode & 0o002:
            raise ValueError()
        if info.st_mode & 0o020:
            changes.append((part, info))
    for part, previous in changes:
        fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not os.path.samestat(previous, os.fstat(fd)):
                raise ValueError()
            os.fchmod(fd, stat.S_IMODE(previous.st_mode) & ~0o020)
        finally:
            os.close(fd)


if __name__ == "__main__":
    try:
        secure_default(Path(sys.argv[1]), Path(sys.argv[2]), Path.home())
    except (OSError, ValueError):
        sys.exit("Unsafe controller path. Check ownership before preparing Ansible.")
