"""CPU and memory pairs, in UTC milliseconds and hundredths of a percent.

Standard library only. The process which opens a live database owns its private
directory. Do not load a database into the backup operator's process.
"""
from contextlib import closing, contextmanager
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import time

WEEK = 7 * 86_400_000
NODE = re.compile("[a-z][a-z0-9-]{0,30}[a-z0-9]")
GENERATION = re.compile("[0-9a-f]{32}")
MAX_POINTS = 65_000
BATCH = 512
MAX_PAYLOAD = 32_768
POST = "/internal/v1/edge-metrics"
PROBE = "/internal/v1/edge-check"
TABLE = ("CREATE TABLE history (timestamp INTEGER PRIMARY KEY, cpu INTEGER NOT NULL, "
         "ram INTEGER NOT NULL, origin TEXT NOT NULL) STRICT")
META = "CREATE TABLE identity (node TEXT NOT NULL, generation TEXT NOT NULL) STRICT"


class Invalid(ValueError):
    """No exception details are included in responses or service logs."""


def check(ok):
    if not ok:
        raise Invalid("CHECK_HISTORY")


def now():
    return time.time_ns() // 1_000_000


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def encode(data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def private(path, directory=False):
    info = path.lstat()
    check(path.is_absolute() and path.resolve(strict=True) == path and info.st_uid == os.geteuid()
          and info.st_mode & 0o077 == 0)
    if directory:
        check(stat.S_ISDIR(info.st_mode))
    else:
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return info


def secret(path, length):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = private(path)
        check(os.path.samestat(info, os.fstat(fd)) and info.st_size == length
              and stat.S_IMODE(info.st_mode) in (0o400, 0o600))
        value = stream.read(length + 1)
        check(len(value) == length and os.fstat(fd).st_ctime_ns == info.st_ctime_ns)
        return value


def validate(rows, stamp, *, limit=MAX_POINTS):
    check(type(rows) in (list, tuple) and 0 < len(rows) <= limit)
    check(type(stamp) is int and 10**12 <= stamp < 10**13)
    last = stamp - WEEK - 1
    for point in rows:
        check(type(point) in (list, tuple) and len(point) == 4)
        ts, cpu, ram, source = point
        check(type(ts) is int and type(cpu) is int and type(ram) is int and last < ts <= stamp
              and 0 <= cpu <= 10000 and 0 <= ram <= 10000 and source in ("proc", "sysstat"))
        last = ts


def packet(alias, rows, stamp):
    check(NODE.fullmatch(alias))
    validate(rows, stamp, limit=BATCH)
    body = encode(dict(schema=1, node=alias, sent_ms=stamp, points=rows))
    check(len(body) <= MAX_PAYLOAD)
    return body


def sign(key, body):
    check(len(key) == 32 and 0 < len(body) <= MAX_PAYLOAD)
    return "v1=" + hmac.digest(key, ("POST\n" + POST + "\n").encode() + body, "sha256").hex()


def proof(key, body, *, response=False):
    """Bind a read-only probe to a fresh nonce. No signature is a write permission."""
    check(len(key) == 32 and 0 < len(body) <= 512)
    prefix = ("REPLY\n" if response else "POST\n") + PROBE + "\n"
    return "v1=" + hmac.digest(key, prefix.encode() + body, "sha256").hex()


def challenge(alias, key, body, signature, stamp):
    check(signature.isascii() and hmac.compare_digest(proof(key, body), signature))
    data = decode(body)
    check(type(data) is dict and set(data) == {"node", "nonce", "sent_ms", "sample"} and data["node"] == alias)
    check(type(data["sent_ms"]) is int and abs(data["sent_ms"] - stamp) <= 60_000)
    check(GENERATION.fullmatch(data["nonce"]))
    check(data["sample"] is None or re.fullmatch("[0-9a-f]{64}", data["sample"]))
    return data["nonce"], data["sample"]


def authenticate(alias, key, body, signature, stamp):
    check(type(signature) is str and signature.isascii() and hmac.compare_digest(sign(key, body), signature))
    message = decode(body)
    check(type(message) is dict and set(message) == {"node", "points", "sent_ms", "schema"})
    received = message["sent_ms"]
    check(type(message["schema"]) is int and message["schema"] == 1 and message["node"] == alias)
    check(type(received) is int and abs(stamp - received) <= 60_000)
    rows = message["points"]
    validate(rows, received, limit=BATCH)
    check(rows[0][0] >= stamp - WEEK)
    return rows


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def create(path, alias, rows=(), stamp=None):
    """Only first start or an explicit new restore target. Never overwrite a database."""
    private(path.parent, True)
    check(NODE.fullmatch(alias))
    if rows:
        validate(rows, stamp)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / "new.sqlite"
        stage.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute(TABLE)
            db.execute(META)
            db.execute("INSERT INTO identity VALUES (?,?)", (alias, secrets.token_hex(16)))
            db.executemany("INSERT INTO history VALUES (?,?,?,?)", rows)
        with database(stage, alias) as (db, _):
            check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
            check(db.execute("SELECT * FROM history ORDER BY timestamp").fetchall() == list(map(tuple, rows)))
        check(not any(p.name.startswith(path.name + "-") for p in path.parent.iterdir()))
        with stage.open("rb") as stream:
            os.fsync(stream.fileno())
        # Linux RENAME_NOREPLACE publishes a single link even if killed immediately.
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        check(rename(-100, os.fsencode(stage), -100, os.fsencode(path), 1) == 0)
    sync(path.parent)


def reopen(path, alias):
    """A hot rollback journal requires an initial read/write connection after a crash."""
    with database(path, alias, writer=True) as (db, _):
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])


@contextmanager
def database(path, alias, *, writer=False):
    parent = private(path.parent, True)
    before = private(path)
    check(0 < before.st_size <= 16 << 20)
    mode = "rw" if writer else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=3)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 131072)
        check(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        if writer:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA max_page_count=4096")
        db.execute("BEGIN IMMEDIATE" if writer else "BEGIN")
        check(db.execute("SELECT type,sql FROM sqlite_schema ORDER BY name").fetchall()
              == [("table", TABLE), ("table", META)])
        identity = db.execute("SELECT * FROM identity LIMIT 2").fetchall()
        check(len(identity) == 1 and identity[0][0] == alias and GENERATION.fullmatch(identity[0][1]))
        check(os.path.samestat(before, private(path)))
        yield db, identity[0][1]
        check(os.path.samestat(before, private(path)) and os.path.samestat(parent, private(path.parent, True)))
        if writer:
            db.commit()


def accept(path, alias, rows, stamp):
    """An identical replay is harmless. Any disagreement rolls back the entire batch."""
    with database(path, alias, writer=True) as (db, epoch):
        db.execute("DELETE FROM history WHERE timestamp < ?", (stamp - WEEK,))
        db.executemany("INSERT OR IGNORE INTO history VALUES (?,?,?,?)", rows)
        for row in rows:
            actual = db.execute("SELECT * FROM history WHERE timestamp=?", (row[0],)).fetchone()
            check(actual == tuple(row))
        check(db.execute("SELECT count(*) FROM history").fetchone()[0] <= MAX_POINTS)
    return epoch


def window(path, alias, reading, *, duration=WEEK, archive=False):
    with database(path, alias) as (db, _):
        if archive:
            check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
        points = db.execute("SELECT * FROM history WHERE timestamp BETWEEN ? AND ? "
                            "ORDER BY timestamp LIMIT ?", (reading - duration, reading, MAX_POINTS+1)).fetchall()
    if points:
        validate(points, reading)
    if archive:
        require_fresh(points, reading)
    return dict(schema=1, node=alias, now_ms=reading, points=points)


def require_fresh(points, stamp):
    check(len(points) >= 3 and all(row[3] == "proc" and 0 <= stamp - row[0] <= 180_000 for row in points[-3:]))


def validate_archive(raw, alias):
    check(0 < len(raw) <= 4 << 20)
    result = decode(raw)
    check(type(result) is dict and set(result) == {"schema", "node", "now_ms", "points"}
          and type(result["schema"]) is int and result["schema"] == 1 and result["node"] == alias
          and NODE.fullmatch(alias) and raw == encode(result))
    validate(result["points"], result["now_ms"])
    require_fresh(result["points"], result["now_ms"])
    return result


def digest(data):
    return hashlib.sha256(data).hexdigest()


def endpoint(host):
    return bool(type(host) is str and 0 < len(host) <= 253 and re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?[.])+[a-z]{2,63}", host)
        and not host.endswith((".local", ".localhost", ".internal")))


def export(alias):
    """The backup helper invokes this in a child with only the receiver's UID."""
    check(os.geteuid() == os.getuid() != 0 and not os.getgroups() and NODE.fullmatch(alias))
    path = Path("/opt/solo-vps-charts") / alias / "state/history.sqlite"
    raw = encode(window(path, alias, now(), archive=True))
    check(len(raw) <= 4 << 20)
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    try:
        export(*sys.argv[1:])
    except Exception:
        sys.exit(2)
