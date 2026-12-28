"""Passive Linux samples. No agent, listening socket, Docker call or network client."""
import base64
import math
import os
from pathlib import Path
import re
import time

from scripts import advisor_schema as schema
from scripts.existing_common import require
from scripts.node_inventory import ED25519, fingerprint

PUBLIC = Path("/etc/ssh/ssh_host_ed25519_key.pub")
BOOT = Path("/proc/sys/kernel/random/boot_id")


def host_key():
    require(PUBLIC.is_file() and not PUBLIC.is_symlink(), "HOST_KEY")
    values = PUBLIC.read_bytes().split()
    require(len(values) >= 2 and values[0] == b"ssh-ed25519", "HOST_KEY")
    raw = base64.b64decode(values[1], validate=True)
    require(raw.startswith(ED25519) and len(raw) == len(ED25519) + 32 and any(raw[len(ED25519):]), "HOST_KEY")
    return fingerprint(raw)


def counters(stat, mem, disk):
    cpus = {}
    for row in stat.splitlines():
        match = re.fullmatch(r"cpu([0-9]+)\s+([0-9 ]+)", row)
        if match:
            index = int(match[1])
            # Linux already includes guest time in user/nice. Neither iowait
            # nor steal is schedulable idle capacity.
            fields = tuple(int(k) for k in match[2].split()[:8])
            require(index not in cpus and len(fields) == 8, "CPU_COUNTERS")
            cpus[index] = fields
    require(cpus, "CPU_COUNTERS")
    fields = re.findall(r"^(MemTotal|MemAvailable):\s+([0-9]+) kB$", mem, re.MULTILINE)
    memory = dict(fields)
    require(len(fields) == len(memory) == 2, "MEMORY_COUNTERS")
    unit = disk.f_frsize
    require(unit > 0 and 0 <= disk.f_bavail <= disk.f_blocks and not disk.f_flag & os.ST_RDONLY,
            "STORAGE_COUNTERS")
    total = dict(cpu_m=1000 * len(cpus), ram_mib=int(memory["MemTotal"]) // 1024,
                 disk_mib=disk.f_blocks * unit // (1 << 20))
    free = dict(cpu_m=0, ram_mib=int(memory["MemAvailable"]) // 1024,
                disk_mib=disk.f_bavail * unit // (1 << 20))
    schema.bundle(total, free)
    return cpus, total, free


def idle(previous, current):
    require(previous.keys() == current.keys(), "CPU_CHANGED")
    idle_ticks = total = 0
    for index in current:
        delta = [a - b for a, b in zip(current[index], previous[index])]
        require(min(delta) >= 0 and sum(delta) > 0, "COUNTER_RESET")
        total += sum(delta)
        idle_ticks += delta[3]
    return len(current) * 1000 * idle_ticks // total


def volume(path):
    """Read a local storage directory by descriptor. Reject links and remote/automount paths."""
    require(type(path) is str and path.startswith("/") and len(path) <= 1024 and "\x00" not in path,
            "STORAGE_PATH")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_PATH
    fd = None
    try:
        mounts = {}
        for line in Path("/proc/self/mountinfo").read_bytes().splitlines():
            info, _, details = line.partition(b" - ")
            mounts[info.split()[0]] = details.split()[0]
        for piece in ["/", *([] if path == "/" else path[1:].split("/"))]:
            require(piece not in ("", ".", ".."), "STORAGE_PATH")
            next_fd = os.open(piece, flags, dir_fd=fd)
            if fd is not None:
                os.close(fd)
            fd = next_fd
            match = re.search(rb"^mnt_id:\s*(\d+)$", Path(f"/proc/self/fdinfo/{fd}").read_bytes(), re.MULTILINE)
            require(match and mounts.get(match[1]) in (b"ext4", b"xfs"), "STORAGE_PROFILE")
        node = os.fstat(fd)
        return (node.st_dev, node.st_ino, match[1]), os.fstatvfs(fd)
    except OSError:
        require(False, "STORAGE_PATH")
    finally:
        if fd is not None:
            os.close(fd)


def storage(paths, expected=None):
    require(1 <= len(paths) <= 8 and len(set(paths)) == len(paths), "STORAGE_PATH")
    probes = [volume(path) for path in paths]
    ids = tuple(identity for identity, _ in probes)
    require(expected is None or ids == expected, "STORAGE_CHANGED")
    require(len({identity[0] for identity in ids}) == 1, "SEPARATE_FILESYSTEMS")
    require(not any(stat.f_flag & os.ST_RDONLY for _, stat in probes), "STORAGE_COUNTERS")
    return ids, min((stat for _, stat in probes), key=lambda stat: stat.f_frsize * stat.f_bavail)


def read(disk):
    cpus, total, free = counters(Path("/proc/stat").read_text(), Path("/proc/meminfo").read_text(),
                                 disk)
    require(os.sched_getaffinity(0) == cpus.keys(), "RESTRICTED_CPU")
    return cpus, total, free


def system():
    require(Path("/proc/1/comm").read_text().strip() == "systemd"
            and not Path("/.dockerenv").exists() and not Path("/run/.containerenv").exists(), "HOST_REQUIRED")
    return host_key(), BOOT.read_bytes()


def sample(key, seconds, paths):
    schema.generation(key)
    schema.number(seconds, 120, 5, "INTERVAL_REQUIRED")
    identity = system()
    mounts, disk = storage(paths)
    wall = time.time()
    boot = time.clock_gettime(time.CLOCK_BOOTTIME)
    start = previous = time.monotonic()
    cpu, total, low = read(disk)
    low["cpu_m"] = total["cpu_m"]
    for n in range(1, seconds + 1):
        time.sleep(max(0, start + n - time.monotonic()))
        tick = time.monotonic()
        require(0.75 <= tick - previous <= 1.25, "SAMPLE_GAP")
        next_cpu, capacity, available = read(storage(paths, mounts)[1])
        require(total == capacity, "CAPACITY_CHANGED")
        available["cpu_m"] = idle(cpu, next_cpu)
        low = {k: min(low[k], available[k]) for k in schema.DIM}
        previous, cpu = tick, next_cpu
    require(identity == system(), "HOST_CHANGED")
    observed = time.time()
    elapsed = time.clock_gettime(time.CLOCK_BOOTTIME) - boot
    require(abs(observed - wall - seconds) < 1 and abs(elapsed - seconds) < 1, "SAMPLE_GAP")
    return dict(schema=schema.HOST, round=key, host=schema.host_id(identity[0], key),
                observed=math.floor(observed), seconds=seconds, samples=seconds + 1,
                scope="ONE_LOCAL_FILESYSTEM", **schema.bundle(total, low))
