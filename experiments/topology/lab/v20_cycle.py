"""Reboot the newly deployed second worker once in an owned three-guest lab."""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import threading
import time


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def summarize(rows, opening, closed):
    """Check all reads, including the two controls outside the reboot operation."""
    require(0 < opening < closed and len(rows) >= 5, "insufficient samples")
    previous = None
    gaps, inside = [], 0
    for start, end, code in rows:
        require(0 < start <= end and code == "OK", "failed path")
        if previous is not None:
            require(start >= previous and end > previous, "sample order")
            gaps.append(end - previous)
        if opening <= start and end <= closed:
            inside += 1
        previous = end
    require(rows[0][1] <= opening and rows[-1][0] >= closed and inside >= 3, "missing controls")
    require(max(gaps) <= 7000, "probe gap over seven seconds")
    return dict(samples=len(rows), during=inside, errors=0, max_gap_ms=max(gaps))


def compare(before, after):
    # Guards include the two registration receipts, controller process set,
    # first application instance, second application instance and worker claims.
    base, (other, subject) = before
    current, (unchanged, restarted) = after
    require(base and base == current and other == unchanged, "peer or controller drift")
    old_id, old_name, old_image, old_start, _ = subject[0].split()
    new_id, new_name, new_image, new_start, _ = restarted[0].split()
    require(subject[1] == restarted[1] and (old_id, old_name, old_image) == (new_id, new_name, new_image)
            and old_start != new_start, "expected the same application on the rebooted worker")


def now():
    return time.monotonic_ns() // 1_000_000


def sample(name, client, stop, started):
    results = []
    while True:
        begin = now()
        last = stop.is_set()
        code = client.probe(0)
        results.append((begin, now(), code))
        if code != "OK":
            print("FAIL", name, "sample", len(results), "code", code)
            raise RuntimeError("continuity probe")
        started.set()
        if last:
            return results
        stop.wait(max(0, (begin + 1000 - now()) / 1000))


def run():
    import pair
    import v19_soak as soak
    import v20_extra as fleet
    import v20_reports as reports

    fleet.configure()
    reports.p, reports.trio = pair, fleet
    fleet.guest("verify")
    fleet.workloads()
    fleet.authenticate()
    before = reports.guards()
    witnesses = [fleet.worker.witness(node) for node in fleet.LINK]
    clients = {"controller_https": soak.Application(), "first_worker": soak.Worker()}
    stop = threading.Event()
    starts = {name: threading.Event() for name in clients}
    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        pending = {name: pool.submit(sample, name, client, stop, starts[name]) for name, client in clients.items()}
        try:
            require(all(event.wait(20) for event in starts.values())
                    and not any(f.done() for f in pending.values()), "control failed")
            with (pair.HOME / "deployed-reboot").open("x") as marker:
                marker.write("extra\n")
                marker.flush()
                os.fsync(marker.fileno())
            folder = os.open(pair.HOME, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
            opening = now()
            fleet.worker.reboot("extra", enroll=True)
            closed = now()
        finally:
            stop.set()
        for name, future in pending.items():
            print("PASS probes", name, summarize(future.result(), opening, closed))
    print("Worker reboot command through READY in ms", closed - opening)
    online = fleet.workload("extra")
    fleet.authenticate()
    fleet.link.unauthorized("extra")
    fleet.guest("verify")
    fleet.workloads()
    after = reports.guards()
    compare(before, after)
    require(online == after[1][1], "restarted worker changed during recheck")
    require(witnesses == [fleet.worker.witness(node) for node in fleet.LINK], "worker receipt change")
    print("PASS both worker receipts, second application restart, first application and controller unchanged")


if __name__ == "__main__":
    require(sys.argv[1:] == ["reboot-extra"] and not sys.flags.optimize, "explicit private reboot required")
    run()
