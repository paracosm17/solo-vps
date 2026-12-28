"""Qualify a timed lab run from individual responses, including denied connections."""
from collections import Counter
import json
import math
import re

SCHEMA = "solo-vps.lab.soak.v1"
INTERVAL = 15_000
SLOTS = 4 * 3600 * 1000 // INTERVAL
AUDIT = 20
STOP = 301
POWER = STOP + 5
WINDOW = 300_000
START_SLACK = 3000
DEADLINE = 11_000
ROUTES = ("controller", "worker")
REASONS = ("OK", "REFUSED", "SSH", "BOOT", "DOCKER", "TIMEOUT", "NETWORK", "TLS", "BODY",
           "IDENTITY", "PIN", "AUTH", "PORT", "BOOT_ID", "PROBE", "SKIPPED", "SLOW")
MIB = 1 << 20


def need(ok, message):
    if not ok:
        raise ValueError(message)


def phase(slot):
    if slot <= STOP:
        return "BASELINE"
    if slot <= POWER:
        return "SHUTDOWN"
    if slot <= STOP + WINDOW // INTERVAL:
        return "STARTUP"
    return "STEADY"


def read(stream):
    def pairs(items):
        data = dict(items)
        need(len(data) == len(items), "duplicate key")
        return data

    events = []
    for raw in stream:
        need(0 < len(raw) < 4096 and raw.endswith(b"\n") and len(events) < 2*SLOTS + 20, "record")
        events.append(json.loads(raw.decode("ascii"), object_pairs_hook=pairs))
    return events


def integer(v):
    return type(v) is int and v >= 0


def summary(samples, side):
    errors = Counter()
    groups = Counter()
    gap = consecutive = worst = 0
    latencies = []
    intervals = []
    last = None
    for row in samples:
        item = row[side]
        outcome = item["result"]
        if outcome == "OK":
            consecutive = 0
            latencies.append(item["end"] - item["start"])
            if last is not None:
                intervals.append((item["end"] - last, last, item["end"]))
            last = item["end"]
        else:
            errors[outcome] += 1
            groups[phase(row["slot"])] += 1
            consecutive += 1
            worst = max(worst, consecutive)
    latencies.sort()
    gap, left, right = max(intervals, default=(None, None, None))
    return dict(expected=SLOTS+1, rows=len(samples), attempted=len(samples)-errors["SKIPPED"],
                successful=len(latencies), errors=sum(errors.values()), categories=dict(errors), phases=dict(groups),
                consecutive=worst, max_success_gap_ms=gap, gap_from_ms=left, gap_to_ms=right,
                p95_success_ms=latencies[math.ceil(.95*len(latencies))-1] if latencies else None)


def sample(row, index):
    need(set(row) == {"type", "slot", *ROUTES} and row["type"] == "sample"
         and integer(row["slot"]) and row["slot"] == index, "sequence")
    due = index * INTERVAL
    for side in ROUTES:
        data = row[side]
        need(set(data) == {"start", "end", "result"} and data["result"] in REASONS, "classification")
        start, end = data["start"], data["end"]
        need(integer(start) and integer(end) and due <= start <= due+START_SLACK
             and start <= end <= start+DEADLINE and end < due+INTERVAL, "unobserved interval")
        if side == "controller" or phase(index) in ("BASELINE", "STEADY"):
            need(data["result"] == "OK", "unexpected outage")
        else:
            need(data["result"] in ("OK", "REFUSED", "SSH", "BOOT", "TIMEOUT", "NETWORK", "DOCKER"),
                 "unexpected failure")


def audit(row, index):
    need(set(row) == {"type", "slot", "start", "end", "heartbeat_age", "available", "usage", "charged", "disk", "oom",
                      "runtime", "free", "leases"} and row["type"] == "audit" and integer(row["slot"])
         and row["slot"] == index, "missing witness")
    need(all(integer(row[k]) for k in ("start", "end", "heartbeat_age", "available", "usage", "charged", "disk", "free", "oom")),
         "invalid witness")
    due = index*INTERVAL
    need(due <= row["start"] <= due+INTERVAL and row["start"] <= row["end"] < due+120_000, "stale witness")
    need(row["runtime"] is True and row["leases"] is True and row["heartbeat_age"] < 300, "workload drift")
    need(row["available"] >= 1024 and 0 < row["usage"] < 10400 and row["usage"] <= row["charged"] and 0 < row["disk"] <= 24*1024
         and row["free"] >= 8*1024 and row["oom"] == 0, "resource threshold")


def effect(index, at, end, last):
    need(integer(at) and integer(end) and last <= at <= end < (index+1)*INTERVAL, "interruption timing")


def recovery(row, actions, recovered, refused):
    """Online and replay checks share the same shutdown and first-response bounds."""
    slot = row["slot"]
    if slot <= STOP:
        return None, False
    need(len(actions) == (1 if slot <= POWER else 2), "missing effect")
    worker = row["worker"]
    stop = actions[0]["at"]
    if slot <= POWER:
        if refused or slot == POWER or worker["start"] >= stop + 60_000:
            need(worker["result"] == "REFUSED", "worker still available")
        return None, worker["result"] == "REFUSED"
    need(refused, "no refusal before power")
    need(worker["start"] >= actions[1]["end"], "probe during power action")
    if recovered is None:
        need(worker["end"] <= stop+WINDOW, "recovery threshold")
        if worker["result"] == "OK":
            return worker, refused
    else:
        need(worker["result"] == "OK", "unstable recovery")
    return recovered, refused


def qualify(events, revision, expected_count):
    need(events and isinstance(revision, str) and re.fullmatch("[0-9a-f]{40}", revision)
         and isinstance(events[0], dict), "missing revision")
    count = events[0].get("reader_files")
    need(integer(count) and count > 0 and integer(expected_count) and count == expected_count, "missing reader proof")
    need(events[0] == dict(type="start", schema=SCHEMA, interval_ms=INTERVAL,
                                     slots=SLOTS, stop=STOP, power=POWER, revision=revision, reader_files=count), "header")
    samples, checks, actions = [], [], []
    recovered, refused = None, False
    for row in events[1:-1]:
        if row["type"] == "sample":
            sample(row, len(samples))
            recovered, refused = recovery(row, actions, recovered, refused)
            samples.append(row)
        elif row["type"] == "audit":
            audit(row, len(checks)*AUDIT)
            checks.append(row)
        else:
            need(len(actions) < 2, "extra effect")
            action, index = (("stop", STOP), ("power", POWER))[len(actions)]
            need(len(samples) == index+1 and set(row) == {"type", "at", "end"} and row["type"] == action,
                 "action order")
            effect(index, row["at"], row["end"], max(samples[-1][key]["end"] for key in ROUTES))
            actions.append(row)
    need(len(samples) == SLOTS+1 and len(actions) == 2 and len(checks) == SLOTS//AUDIT+1, "missing interval")
    finish = events[-1]
    need(set(finish) == {"type", "at", "verified", "revision", "reader_files"} and finish["type"] == "complete"
         and finish["revision"] == revision and integer(finish["reader_files"]) and finish["reader_files"] == count
         and finish["verified"] is True and integer(finish["at"]) and
         max(checks[-1]["end"], *(samples[-1][side]["end"] for side in ROUTES)) <= finish["at"],
         "final check")
    need(recovered is not None, "no recovery")
    return dict(revision=revision, reader_files=count, interval_ms=INTERVAL, elapsed_ms=SLOTS*INTERVAL,
                audits=len(checks),
                worker_stop_to_first_success_ms=recovered["end"] - actions[0]["at"],
                max_disk_mib=max(r["disk"] for r in checks), disk_growth_mib=checks[-1]["disk"]-checks[0]["disk"],
                max_charged_mib=max(r["charged"] for r in checks),
                max_usage_mib=max(r["usage"] for r in checks), min_available_mib=min(r["available"] for r in checks),
                max_heartbeat_age=max(r["heartbeat_age"] for r in checks),
                **{side: summary(samples, side) for side in ROUTES})
