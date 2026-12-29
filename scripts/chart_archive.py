"""Read registered peripheral charts without running tenant code or SQLite as root."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

if __package__:
    from metrics import series
    from scripts import chart_history as native
elif Path(__file__).with_name("chart_series.py").is_file():
    import chart_series as series
    import chart_history as native
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from metrics import series
    from scripts import chart_history as native

SLOTS = Path("/opt/solo-vps-charts")
LIMIT = 64


@dataclass(frozen=True)
class Slot:
    uid: int
    claim: bytes


def guard(folder):
    st = folder.lstat()
    native.require(folder.resolve(strict=True) == folder and stat.S_ISDIR(st.st_mode)
                   and st.st_uid == 0 and not st.st_mode & 0o022, "CHECK_CHART_REGISTRY")
    return st.st_dev, st.st_ino


def receipt(path):
    before = native.identity(path, 0)
    native.require(path.stat().st_size <= 4096)
    raw = path.read_bytes()
    native.require(len(raw) <= 4096 and before == native.identity(path, 0))
    data = series.decode(raw)
    native.require(type(data) is dict)
    return data, raw


def slot(path):
    guard(path)
    native.identity(path / "receipt", 0, directory=True)
    ticket, a = receipt(path / "receipt/intent")
    saved, b = receipt(path / "receipt/created")
    native.require(type(ticket["schema"]) is int and ticket["schema"] == 1 and ticket["role"] == "viewer"
                   and ticket["node"] == path.name and type(ticket["uid"]) is int
                   and 60001 <= ticket["uid"] <= 60064 and re.fullmatch("[0-9a-f]{64}", ticket["pair"])
                   and saved["pin"] == ticket["pair"] and re.fullmatch("[a-z0-9]{12,64}", saved["uuid"])
                   and re.fullmatch("[0-9a-f]{64}", saved["effective"]), "CHECK_CHART_REGISTRY")
    which = native.identity(path / "state", ticket["uid"], directory=True)
    return Slot(ticket["uid"], hashlib.sha256(a + b + repr(which).encode()).digest())


def inventory():
    try:
        guard(SLOTS.parent)
        if not os.path.lexists(SLOTS):
            return {}
        old = guard(SLOTS)
        entries = sorted(os.listdir(SLOTS))
        native.require(1 <= len(entries) <= LIMIT and all(series.NODE.fullmatch(n) for n in entries))
        slots = {name: slot(SLOTS / name) for name in entries}
        native.require(len({s.uid for s in slots.values()}) == len(slots) and guard(SLOTS) == old
                       and sorted(os.listdir(SLOTS)) == entries)
        return slots
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        raise native.ChartError("CHECK_CHART_REGISTRY") from None


def summary(raw, name, stamp):
    try:
        data = series.validate_archive(raw, name)
        native.require(-native.MAX_SKEW <= stamp - data["now_ms"] <= native.MAX_AGE)
        return hashlib.sha256(raw).hexdigest()
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise native.ChartError("CHECK_SENSOR_ARCHIVE") from None


def verify(path, stamp):
    before = native.identity(path, os.geteuid())
    native.require(0 < path.stat().st_size <= 4 << 20)
    with path.open("rb") as stream:
        raw = stream.read((4 << 20) + 1)
    native.require(native.identity(path, os.geteuid()) == before)
    return summary(raw, path.stem, stamp)


def collect(name, approved):
    """Child sees no restic environment and imports only the shipped standard-library script."""
    try:
        result = subprocess.run(["/usr/bin/python3", "-IB", str(Path(series.__file__).resolve()), name],
                                user=approved.uid, group=approved.uid, extra_groups=(), cwd="/",
                                stdin=subprocess.DEVNULL, env={"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
                                capture_output=True, timeout=15)
    except subprocess.SubprocessError:
        raise native.ChartError("CHECK_SENSOR_ARCHIVE") from None
    native.require(result.returncode == 0 and not result.stderr)
    return result.stdout


def export(path, approved):
    name = path.stem
    native.require(path.name == name + ".json" and series.NODE.fullmatch(name)
                   and slot(SLOTS / name) == approved)
    raw = collect(name, approved)
    native.require(slot(SLOTS / name) == approved)
    stamp = series.now()
    proof = summary(raw, name, stamp)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    st = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        native.require(verify(path, stamp) == proof)
        return proof
    except BaseException:
        if os.path.samestat(path.lstat(), st):
            path.unlink()
        raise
