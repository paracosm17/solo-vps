"""P5 crash matrix. Single-client simulation only. Never releases P2 reservations."""
import fcntl
import json
import subprocess
import sys
import time
from unittest.mock import patch

import cutover as c
import exercise
import mini
import traffic
from cutover import need, p


def snapshot():
    return [path.read_bytes() for path in (c.LOG, c.PATH, mini.JOURNAL)]


def refusal(fn, failure):
    before = snapshot()
    try:
        fn()
    except (ValueError, ConnectionError) as exc:
        need(str(exc) == failure, "unexpected refusal")
    else:
        raise RuntimeError("unsafe transition accepted")
    need(before == snapshot(), "refused operation changed files")
    print("PASS refusal", failure)


def crash(key, index, fault, approval=None):
    args = dict(key=key, index=index, approval=approval, fault=fault)
    child = subprocess.run([sys.executable, "-Bu", p.HERE / "cutover.py"],
                           input=mini.canonical(args), timeout=90)
    need(child.returncode == 73, "expected worker exit missing")
    data, applied = c.inspect(key)
    need(data["intent"] == c.ACTIONS[index] and data["index"] == index and applied == (fault == "after"),
         "cannot identify pending operation")
    print("PASS interruption", index, fault, flush=True)


def probe(pool, key):
    traffic.restrictions(pool, c.route(key))
    c.dr.check_fence(c.dr.ROUTED)
    mini.verify()


def exercise_stage(pool, key, i):
    approval = None
    if i == 0:
        refusal(lambda: c.step("0"*64, i), "PLAN_CHANGED")
    # Inject unavailable coordinator at the status boundary. No packet filtering
    # or SSH reconfiguration on either VM.
    with patch.object(mini, "remote", side_effect=ConnectionError("coordinator unavailable")):
        refusal(lambda: c.step(key, i), "coordinator unavailable")
    if i == 2:
        refusal(lambda: c.step(key, i), "confirm direction after write")
        refusal(lambda: c.step(key, i, approval="stale"), "confirm direction after write")
        reconciled, pending = c.inspect(key)
        need(not pending and c.transaction(reconciled["plan"]), "write not reconciled")
        # Explicit lab choice: return only the client's traffic to the previous
        # path, with the same live writer and the exact new transaction.
        approval = c.confirmation(key, reconciled)
    original = c.PATH.read_bytes()
    crash(key, i, "before", approval)
    need(c.PATH.read_bytes() == original, "effect before commit")
    probe(pool, key)
    old = pool[c.ROUTES[i]]
    link = traffic.connect(old)
    try:
        traffic.check(old, existing=link)
        sock = link.sock
        need(sock is not None, "keepalive unavailable")
        crash(key, i, "after", approval)
        traffic.check(old, 200 if i == 1 else 410, existing=link)
        need(link.sock is sock, "reconnected")
        print("PASS same TLS socket", i)
    finally:
        link.close()
    probe(pool, key)
    with patch.object(mini, "remote", side_effect=ConnectionError("coordinator unavailable")):
        refusal(lambda: c.step(key, i, approval=approval), "coordinator unavailable")
    need(c.step(key, i, approval=approval) == "COMMITTED", "missing confirmation")
    before = snapshot()
    need(c.step(key, i, approval=approval) == "NO_OP" and snapshot() == before, "duplicate effect")
    if i >= 1:
        need(c.transaction(c.load(c.LOG)["plan"]), "new transaction missing")
    print("PASS reconciled and repeated", i, flush=True)


def qualify(key, measurement):
    need(measurement["plan"] == key and measurement["interval"] == traffic.INTERVAL
         and measurement["timeout"] == c.TIMEOUT, "wrong measurement")
    report = measurement["metrics"]
    need(set(report) == {"selected", *traffic.NAMES}, "missing probes")
    for name, stat in report.items():
        need(stat["samples"] >= 2 and 0 <= stat["errors"] <= stat["samples"] - 2
             and 0 <= stat["consecutive"] <= stat["errors"], "invalid counts")
        need(0 < stat["max_success_gap_ms"] <= 5000 and 0 < stat["max_request_ms"] <= 4000,
             "incomplete sampling")
        if name in traffic.NAMES:
            need(stat["errors"] == 0, "origin failure")
        else:
            need(stat["consecutive"] <= 1, "extended outage")


def verify():
    data = c.load(c.LOG)
    key = c.digest(mini.canonical(data["plan"]))
    qualify(key, c.load(c.ROOT / "measurement"))
    now, inflight = c.inspect(key)
    need(not inflight and now["index"] == len(c.ACTIONS) and now["intent"] is None, "P5 incomplete")
    need(c.transaction(now["plan"]) and c.route(key) == "mini", "wrong final state")
    initial = exercise.witness()
    exercise.legacy()
    current = mini.read()
    need(mini.preview()["changes"] == 0 and mini.transition("apply", current["plan"]["id"]) == "NO_OP",
         "mini drift")
    need(c.step(key, len(c.ACTIONS)) == "NO_OP" and initial == exercise.witness(), "registration drift")
    p.fixture("heartbeat", "probe")
    print("PASS P5 RECHECK single writer, exactly one new transaction, originals, TLS, registrations, plan and NO_OP")


def run():
    with (p.HOME / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        key = c.begin()
    canary = c.load(c.LOG)["plan"]["canary"]
    with traffic.listeners(key, canary) as pool:
        probe(pool, key)
        with traffic.monitor(pool, key, canary) as rows:
            for i in range(len(c.ACTIONS)):
                exercise_stage(pool, key, i)
            probe(pool, key)
            time.sleep(traffic.INTERVAL * 3)
        report = {k: traffic.summary(v) for k, v in rows.items()}
        print(json.dumps(report, sort_keys=True))
        measurement = dict(plan=key, metrics=report, interval=traffic.INTERVAL, timeout=c.TIMEOUT)
        qualify(key, measurement)
        c.store(c.ROOT / "measurement", measurement)
    verify()
    print("PASS P5 FULL client simulation")


if __name__ == "__main__":
    action, = sys.argv[1:]
    {"run": run, "verify": verify}[action]()
