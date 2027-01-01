"""Bounded private KVM comparison. Read one canary through a fresh TLS connection."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import math
import os
import re
import select
import shlex
import socket
import ssl
import statistics
import subprocess
import time

from scripts import prove_disposable_clean_target as proof
from scripts.solo_lab import GUEST, monitor, private, require

# A short alternating sample can put every minute-bound task in the same arm.
SETTLE = 120
SECONDS = 120
RATE = 5
MEMORY_MIB = 3072
CLIENTS = 4
HOST = "app.solo.test"
NAMES = {"coolify", "coolify-db", "coolify-redis", "coolify-proxy", "coolify-sentinel",
         "coolify-proxy-error-pages", "solo-lab-app", "solo-lab-db"}

# No polls over SSH during a window. Exclude guest/guest_nice, already in user/nice.
SAMPLER = """
import json, os, sys, time

def sample():
    with open("/proc/meminfo") as stream:
        mem = {line.split(":")[0]:int(line.split()[1]) for line in stream}
    with open("/proc/stat") as stream:
        ticks = list(map(int, stream.readline().split()[1:9]))
    disk = os.statvfs("/")
    return [time.monotonic(), ticks, mem["MemTotal"], mem["MemAvailable"],
            (disk.f_blocks - disk.f_bfree) * disk.f_frsize,
            mem["SwapTotal"] - mem["SwapFree"]]

rows = [sample()]
print("READY", flush=True)
for i in range(1, int(sys.argv[1])+1):
    time.sleep(max(0, rows[0][0] + i - time.monotonic()))
    rows.append(sample())
print(json.dumps(rows))
"""


def inventory(guest):
    fmt = ("{{.Name}} {{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}} "
           '{{.State.Status}} {{.State.OOMKilled}} {{with index .State "Health"}}{{.Status}}{{else}}-{{end}}')
    cmd = "sudo -n docker --host unix:///var/run/docker.sock "
    names = guest.ssh(cmd + "ps -a --format '{{.Names}}'").splitlines()
    require(set(names) == NAMES and len(names) == len(NAMES), "Unmatched service inventory")
    state = {}
    inspect = cmd + "inspect --type container --format " + shlex.quote(fmt) + " " + " ".join(sorted(NAMES))
    for line in guest.ssh(inspect).splitlines():
        name, cid, image, started, restarts, status, oom, health = line.split()
        expected = "-" if name in ("/coolify-proxy-error-pages", "/solo-lab-db") else "healthy"
        require(re.fullmatch(r"[0-9a-f]{64}", cid) and re.fullmatch(r"sha256:[0-9a-f]{64}", image)
                and status == "running" and oom == "false" and health == expected, "Unhealthy service")
        state[name.removeprefix("/")] = [image, cid, started, int(restarts)]
    require(set(state) == NAMES and state["solo-lab-app"][0] == state["coolify"][0]
            and state["solo-lab-db"][0] == state["coolify-db"][0], "Unmatched services")
    return state


def probe(ctx, digest):
    start = time.monotonic()
    with socket.create_connection((GUEST, 443), timeout=3) as tcp, ctx.wrap_socket(tcp, server_hostname=HOST) as tls:
        tls.sendall(f"GET /canary HTTP/1.1\r\nHost: {HOST}\r\nConnection: close\r\n\r\n".encode())
        with http.client.HTTPResponse(tls) as reply:
            reply.begin()
            body = reply.read(33)
            require(reply.status == 200 and len(body) == 32 and hashlib.sha256(body).hexdigest() == digest,
                    "Unexpected application response")
    return 1000 * (time.monotonic() - start)


def stats(rows, elapsed, latencies, rate):
    require(rate in (0, RATE) and len(rows) == SECONDS + 1 and len(latencies) == SECONDS * rate
            and all(len(row[1]) == 8 and row[2] == rows[0][2] and 0 < row[3] <= row[2] for row in rows)
            and all(abs(row[0] - rows[0][0] - i) < 0.25 for i, row in enumerate(rows))
            and all(math.isfinite(ms) and ms > 0 for ms in latencies)
            and (SECONDS - 1 / rate if rate else 0) <= elapsed < SECONDS, "Incomplete sample window")
    delta = [b - a for a, b in zip(rows[0][1], rows[-1][1])]
    busy, total = sum(delta[:3] + delta[5:]), sum(delta)
    require(min(delta) >= 0 and 0 <= busy <= total and total > 0, "Invalid CPU counters")
    result = dict(requests=len(latencies), cpu_pct=round(busy * 100 / total, 3),
                  ram_mib=round(statistics.median(r[2] - r[3] for r in rows) / 1024, 1),
                  min_available_mib=round(min(r[3] for r in rows) / 1024, 1),
                  disk_mib=round(rows[-1][4] / 1048576, 1),
                  peak_swap_mib=round(max(r[-1] for r in rows) / 1024, 1))
    if latencies:
        result["p95_ms"] = round(sorted(latencies)[math.ceil(0.95 * len(latencies))-1], 2)
    return result


def scheduled_probe(ctx, digest, deadline):
    # Measure dispatch at the socket worker, not when the controller enqueues it.
    delta = time.monotonic() - deadline
    require(0 <= delta < 1 / RATE, f"TLS request missed its slot ({delta:.3f} s)")
    return delta, probe(ctx, digest)


def traffic(ctx, digest, start):
    # Bound concurrency and keep the original rate, duration and deadline.
    # A slow TLS response must not shift all later requests.
    futures = []
    with ThreadPoolExecutor(max_workers=CLIENTS) as pool:
        for i in range(SECONDS * RATE):
            deadline = start + i / RATE
            time.sleep(max(0, deadline - time.monotonic()))
            if i >= CLIENTS:
                require(futures[-CLIENTS].done(), "Saturated TLS load generator")
                futures[-CLIENTS].result()
            futures.append(pool.submit(scheduled_probe, ctx, digest, deadline))
        return [task.result() for task in futures]


def window(guest, ctx, digest, rate):
    require(rate in (0, RATE), "Unexpected probe rate")
    remote = shlex.join(["/usr/bin/python3", "-IBc", SAMPLER, str(SECONDS)])
    command = proof.ssh_command(guest.admin, guest.hosts, "ops", GUEST, remote)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) as proc:
        try:
            require(select.select([proc.stdout], [], [], 20)[0] and proc.stdout.readline() == b"READY\n",
                    "Guest sampler unavailable")
            start = time.monotonic()
            requests = traffic(ctx, digest, start) if rate else []
            elapsed = time.monotonic() - start
            data, _ = proc.communicate(timeout=SECONDS + 10)
            require(proc.returncode == 0, "Guest sampler failed")
        finally:
            if proc.poll() is None:
                proc.kill()
    summary = stats(json.loads(data), elapsed, [ms for _, ms in requests], rate)
    if requests:
        summary["max_late_ms"] = max(delay for delay, _ in requests) * 1000
    print("LAB", json.dumps(summary, sort_keys=True), flush=True)
    return summary


def benchmark(guest):
    require(monitor(guest.work, "query-kvm").get("enabled") is True,
            "Resource comparisons require KVM.")
    guest.stamp()
    guest.check_app()
    before = inventory(guest)
    cpus = len(monitor(guest.work, "query-cpus-fast"))
    memory = monitor(guest.work, "query-memory-size-summary")["base-memory"] // 1048576
    require(cpus == 4 and memory == MEMORY_MIB, "Unexpected lab geometry")
    reporting = (guest.work / "page-reporting").read_text()
    require(reporting in ("0", "1"), "Missing memory configuration")
    if reporting == "1":
        require(monitor(guest.work, "query-balloon")["actual"] == memory * 1048576,
                "Guest memory changed")
    ctx = ssl.create_default_context(cafile=str(guest.work / "ca.crt"))
    digest = guest.app_state()["file"]
    boot = guest.ssh("cat /proc/sys/kernel/random/boot_id")
    print("LAB settle", SETTLE, "s, then six windows of", SECONDS, "s", flush=True)
    time.sleep(SETTLE)
    for _ in range(10):
        probe(ctx, digest)
    rounds = [window(guest, ctx, digest, rate) for rate in (0, RATE) * 3]
    guest.check_app()
    require(before == inventory(guest) and boot == guest.ssh("cat /proc/sys/kernel/random/boot_id"),
            "Guest restarted or containers changed")
    require(monitor(guest.work, "query-kvm").get("enabled") is True,
            "KVM was not confirmed after the measurement.")
    record = dict(system=guest.version, guest_commit=(guest.work / "commit").read_text(), accelerator="kvm",
                  kernel=guest.ssh("uname -r"), docker=guest.ssh("sudo -n docker version --format '{{.Server.Version}}'"),
                  vcpus=cpus, memory_mib=memory, page_reporting=reporting == "1",
                  seconds=SECONDS, rate=RATE, settle=SETTLE, clients=CLIENTS, rounds=rounds,
                  images={name: state[0] for name, state in before.items()})
    folder = private(private(guest.root / "results") / guest.token)
    with (folder / "resources.json").open("x") as out:
        json.dump(record, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    print("PASS guest resource windows, fixed inventory and TLS responses")
