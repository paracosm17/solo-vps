"""Consistent, minimal Sentinel chart archives. No Docker, network or provider credentials."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import time


LIVE = Path("/data/coolify/sentinel/metrics.sqlite")
ARCHIVE = Path("/run/solo-vps-charts/host.sqlite")
DEFAULT_POLICY = Path("/etc/solo-vps-chart-default")
COLUMNS = {"cpu_usage": ("time", "percent"),
           "memory_usage": ("time", "total", "available", "used", "used_percent", "free")}
MAX_BYTES = 64 << 20
MAX_ROWS = 650_000  # more than seven days at 1 Hz
MAX_SKEW = 30_000
MAX_AGE = 180_000


class ChartError(ValueError):
    pass


def require(ok, reason="INVALID_CHART_HISTORY"):
    if not ok:
        raise ChartError(reason)


@dataclass(frozen=True)
class Summary:
    cpu: int
    ram: int
    pairs: int
    first: int
    last: int
    checksum: str


@contextmanager
def exclusive(path: Path):
    """One local writer across projection, upload, validation and pruning."""
    path.parent.mkdir(mode=0o700, exist_ok=True)
    locked = identity(path.parent, os.geteuid(), directory=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(locked == (os.fstat(fd).st_dev, os.fstat(fd).st_ino))
        require(locked == identity(path.parent, os.geteuid(), directory=True))
        yield fd
    finally:
        os.close(fd)


@contextmanager
def stage(path: Path):
    """Never reuse another export after a crash."""
    with exclusive(path) as fd:
        # A hard interruption may leave an old projection in /run. Give each
        # attempt a fresh name and never glob, upload or unlink an older one.
        name = "capture-" + secrets.token_hex(16)
        try:
            os.mkdir(name, 0o700, dir_fd=fd)
        except OSError:
            # The caller can still save core files while holding the lease.
            yield None
            return
        try:
            yield path.parent / name / path.name
        finally:
            try:
                os.rmdir(name, dir_fd=fd)
            except OSError:
                pass  # preserve unexpected contents


def schema(table):
    fields = ["time INTEGER PRIMARY KEY"]
    for field in COLUMNS[table][1:]:
        kind = "REAL" if field.endswith("percent") else "INTEGER"
        fields.append(f"{field} {kind} NOT NULL")
    return f"CREATE TABLE {table} ({', '.join(fields)}) STRICT"


def identity(path, uid, *, directory=False, sensor=False):
    info = path.lstat()
    # Coolify 4.7.10 sets this directory to 9999:root 0750 at first
    # onboarding. The SQLite files must still be private to the sensor.
    private = not info.st_mode & 0o077
    if directory and sensor and info.st_gid == 0 and uid == 9999:
        private = private or stat.S_IMODE(info.st_mode) == 0o750
    require(path.is_absolute() and path.resolve(strict=True) == path and info.st_uid == uid
            and private and (stat.S_ISDIR(info.st_mode) if directory
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1), "UNSAFE_CHART_PATH")
    return info.st_dev, info.st_ino


def live_files(path, uid):
    # Do not create missing SQLite sidecars under the backup operator's UID.
    parent = identity(path.parent, uid, directory=True, sensor=True)
    require(not os.path.lexists(str(path) + "-journal"))
    return parent, tuple(identity(Path(str(path) + suffix), uid) for suffix in ("", "-wal", "-shm"))


@contextmanager
def sensor_uid(uid):
    # Single-threaded host CLI. Keep the live connection under the sensor's UID
    # from open to close, including SQLite's internal lock and WAL housekeeping.
    caller = os.geteuid()
    if uid != caller:
        require(caller == 0 and uid == 9999)
        os.seteuid(uid)
    try:
        yield
    finally:
        if os.geteuid() != caller:
            os.seteuid(caller)


def prepare(db, deadline):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1 << 20)
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 2_000)


def contents(db, captured_ms):
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    require(db.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name").fetchall()
            == [("table", table, schema(table)) for table in sorted(COLUMNS)])
    counts = []
    for table, field in (("cpu_usage", "percent"), ("memory_usage", "used_percent")):
        count, first, last, low, high = db.execute(
            f"SELECT count(*),min(time),max(time),min({field}),max({field}) FROM {table}").fetchone()
        require(3 <= count <= MAX_ROWS and 10**12 <= first < last < 10**13 and 0 <= low <= high <= 100)
        if captured_ms is not None:
            require(last <= captured_ms + MAX_SKEW, "FUTURE_CHARTS")
        counts.append(count)
    require(not db.execute("SELECT 1 FROM memory_usage WHERE total<=0 OR min(used,available,free)<0 "
                           "OR max(used,available,free)>total LIMIT 1").fetchone())
    pairs, first, last = db.execute("SELECT count(*), min(time), max(time) FROM cpu_usage "
                                    "JOIN memory_usage USING(time)").fetchone()
    require(pairs >= 3)
    if captured_ms is not None:
        require(-MAX_SKEW <= captured_ms - last <= MAX_AGE, "STALE_CHARTS")
    return *counts, pairs, first, last


def verify(path: Path, captured_ms=None) -> Summary:
    owner = os.geteuid()
    before = identity(path, owner)
    require(0 < path.stat().st_size <= MAX_BYTES)
    require(all(not os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        prepare(db, time.monotonic() + 60)
        rows = contents(db, captured_ms)
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    require(identity(path, owner) == before)
    return Summary(*rows, checksum)


def project(path: Path, destination: Path, uid: int = 9999) -> Summary:
    """Pin a single WAL read transaction. Never copy pages of other tables."""
    parent = identity(destination.parent, os.geteuid(), directory=True)
    require(not any(destination.parent.iterdir()), "CHECK_CHART_STAGE")
    source = live_files(path, uid)
    deadline = time.monotonic() + 90
    with closing(sqlite3.connect(":memory:")) as clean:
        prepare(clean, deadline)
        clean.execute(f"PRAGMA max_page_count={MAX_BYTES // 4096}")
        with sensor_uid(uid), closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as live:
            prepare(live, deadline)
            live.execute("PRAGMA query_only=ON")
            live.execute("BEGIN")
            require(live.execute("PRAGMA journal_mode").fetchone() == ("wal",))
            require(live_files(path, uid) == source)
            with clean:
                for table, columns in COLUMNS.items():
                    definition = live.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=?",
                                              (table,)).fetchone()
                    require(definition and "".join(definition[0].split()).casefold() ==
                            "".join(schema(table).split()).casefold(), "UNSUPPORTED_CHART_SCHEMA")
                    clean.execute(schema(table))
                    data = live.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY time LIMIT {MAX_ROWS+1}")
                    clean.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in columns)})", data)
        require(live_files(path, uid) == source and time.monotonic() <= deadline)
        stamp = time.time_ns() // 1_000_000
        expected = contents(clean, stamp)
        require(identity(destination.parent, os.geteuid(), directory=True) == parent)
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        original = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(clean.serialize())
                out.flush()
                os.fsync(out)
            result = verify(destination, stamp)
            require(expected == (result.cpu, result.ram, result.pairs, result.first, result.last))
            return result
        except BaseException:
            if os.path.samestat(destination.lstat(), original):
                destination.unlink()
            raise
