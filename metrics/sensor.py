"""Outbound-only Linux collector. A failed delivery never blocks sampling."""
from contextlib import closing
import fcntl
import http.client
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import struct
import sys
import tempfile
import threading
import time

if __package__:
    from . import series as s
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import series as s


def systemd_acl(fd, rights):
    """Ubuntu systemd grants the dynamic user a named ACL, not ordinary group access."""
    uid = os.geteuid()
    info = os.fstat(fd)
    s.check(uid != 0 and info.st_uid == info.st_gid == 0 and stat.S_IMODE(info.st_mode) == rights * 0o110)
    acl = os.getxattr(fd, "system.posix_acl_access")
    unknown = 0xffffffff
    s.check(acl[:4] == struct.pack("<I", 2)
            and list(struct.iter_unpack("<HHI", acl[4:])) == [
                (1, rights, unknown), (2, rights, uid), (4, 0, unknown), (16, rights, unknown), (32, 0, unknown)])


def credential():
    path = Path(os.environ["CREDENTIALS_DIRECTORY"])
    s.check(path == Path("/run/credentials/solo-vps-sensor.service") and path.resolve(strict=True) == path)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        handle = os.open("ingest", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        with os.fdopen(handle, "rb") as stream:
            info = os.fstat(handle)
            s.check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == 32
                    and os.fstatvfs(handle).f_flag & os.ST_RDONLY)
            if info.st_uid == os.geteuid():
                s.check(stat.S_IMODE(info.st_mode) == 0o400)
            else:
                systemd_acl(fd, 5)
                systemd_acl(handle, 4)
            value = stream.read(33)
            s.check(len(value) == 32 and os.fstat(handle).st_ctime_ns == info.st_ctime_ns)
            return value
    finally:
        os.close(fd)


def publish(folder, point, invocation):
    # A short-lived receipt allows the local CLI to check the exact new sample
    # at the peer, without opening this process's SQLite as root.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        name = Path(temp) / "sample"
        with name.open("xb") as stream:
            stream.write(s.encode(dict(invocation=invocation, point=point)))
        os.replace(name, folder / "sample")


def percent(amount, total):
    s.check(0 <= amount <= total and total > 0)
    return (10000 * amount + total // 2) // total


def tick(cpu, meminfo):
    fields = cpu.split()
    s.check(fields[0] == "cpu" and len(fields) >= 9)
    counters = tuple(int(n) for n in fields[1:9])  # guest ticks are already counted
    s.check(min(counters) >= 0)
    ram = s.unique(re.findall(r"^(MemTotal|MemAvailable):[ \t]+([0-9]+) kB$", meminfo, re.M))
    total = int(ram["MemTotal"])
    return counters, percent(total - int(ram["MemAvailable"]), total)


def read():
    with open("/proc/stat", encoding="ascii") as cpu:
        return tick(cpu.readline(), Path("/proc/meminfo").read_text("ascii"))


def sample(before, after, end, elapsed):
    if not 9 <= elapsed <= 15:
        return None
    delta = [b - a for a, b in zip(before[0], after[0], strict=True)]
    total = sum(delta)
    # In particular, iowait can go backwards. Start a new window at a reset.
    if len(delta) != 8 or min(delta) < 0 or not total:
        return None
    return end, percent(total - delta[3] - delta[4], total), after[1], "proc"


def post(site, key, data):
    with closing(http.client.HTTPSConnection(site, port=443, timeout=8,
                                              context=ssl.create_default_context())) as conn:
        conn.request("POST", s.POST, body=data, headers={"Content-Type": "application/json",
                     "X-Edge-Signature": s.sign(key, data)})
        with conn.getresponse() as reply:
            epoch = reply.getheader("X-Edge-Epoch", "")
            s.check(reply.status == 204 and not reply.getheader("Location") and s.GENERATION.fullmatch(epoch))
            return epoch


def deliver(db_path, node, cursor, epoch, send):
    """Deliver recent points first. Resume history only after the receiver acknowledges it."""
    stamp = s.now()
    lower = stamp - s.WEEK + 60_000
    with s.database(db_path, node) as (db, _):
        head = db.execute("SELECT * FROM history WHERE timestamp BETWEEN ? AND ? "
                          "ORDER BY timestamp DESC LIMIT 6", (lower, stamp)).fetchall()
        if not head:
            return cursor, epoch, 10
        batch = db.execute("SELECT * FROM history WHERE timestamp BETWEEN ? AND ? "
                           "ORDER BY timestamp LIMIT ?", (max(cursor + 1, lower), stamp, s.BATCH)).fetchall()
    if not batch or batch[-1][0] != head[0][0]:
        fresh = send(s.packet(node, head[::-1], stamp))
        if epoch and fresh != epoch:
            return 0, fresh, 1
        epoch = fresh
    if not batch:
        return cursor, epoch, 30
    current = send(s.packet(node, batch, stamp))
    if epoch and current != epoch:
        return 0, current, 1
    return batch[-1][0], current, 5 if len(batch) == s.BATCH else 30


def uploader(path, alias, site, key):
    cursor, epoch, failures = 0, None, 0
    while True:
        try:
            cursor, epoch, delay = deliver(path, alias, cursor, epoch, lambda data: post(site, key, data))
            failures = 0
        except (ValueError, OSError, sqlite3.Error, http.client.HTTPException):
            if failures % 15 == 0:
                print("Повтор доставки / Delivery retry / 重试发送", file=sys.stderr, flush=True)
            failures += 1
            delay = min(60, 5 * failures)
        time.sleep(delay)


def main(node, site):
    os.umask(0o077)
    s.check(os.geteuid() != 0 and s.NODE.fullmatch(node) and s.endpoint(site))
    key = credential()
    runtime = Path(os.environ["RUNTIME_DIRECTORY"])
    s.private(runtime, True)
    invocation = os.environ["INVOCATION_ID"]
    s.check(s.GENERATION.fullmatch(invocation))
    # systemd DynamicUser may make /var/lib/NAME a symlink to a private directory.
    folder = Path(os.environ["STATE_DIRECTORY"]).resolve(strict=True)
    s.private(folder, True)
    path = folder / "history.sqlite"
    guard = os.open(folder, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not os.path.lexists(path):
        s.create(path, node)
    s.reopen(path, node)
    sender = threading.Thread(target=uploader, args=(path, node, site, key), daemon=True)
    sender.start()
    previous, last = read(), time.monotonic()
    while True:
        time.sleep(max(0, last + 10 - time.monotonic()))
        s.check(sender.is_alive())
        current, start, stamp = read(), time.monotonic(), s.now()
        point = sample(previous, current, stamp, start - last)
        if point is not None:
            s.accept(path, node, [point], stamp)
            publish(runtime, point, invocation)
        previous, last = current, start


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception:
        sys.exit("Проверьте сбор / Check collector / 请检查采集器")
