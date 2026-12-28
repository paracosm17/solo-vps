"""Integer costs, measured headroom and comparable request timings. No writers."""
import re

from scripts.advisor_schema import (CURRENT, DIM, LIFETIME, MONEY, REQUEST, VIEW, bundle, capacity, exact,
                                    generation, identity, number, observation, resources)
from scripts.existing_common import digest, encode, require
from scripts.node_inventory import ID, inventory

FIELDS = ("current", "clusters", "allow_controller", "workload", "resident_in_sample", "growth", "reserve", "probe",
          "vantage", "timeout_ms", "limit_ms", "currency", "budget", "transfer_gib", "minimum_saving")
EXHAUSTED = ("CPU_MARGIN", "RAM_MARGIN", "DISK_MARGIN")
REVIEWS = ("READY", "PENDING", "PAUSED", "RETIRED", "DRIFT", "UNKNOWN", "UNAVAILABLE")
GAPS = {"NOT_REVIEWED", "PANEL_UNKNOWN", "MISSING_SAMPLE", "NO_TIMINGS", "NO_RATE", "NO_BASE_PRICE"}


def validate_policy(p, nodes):
    exact(p, FIELDS, "POLICY_REQUIRED")
    require(p["current"] is None or (type(p["current"]) is str and p["current"] in nodes
                                    and nodes[p["current"]]["role"] in CURRENT),
            "CURRENT_HOST")
    allowed = p["clusters"]
    require(isinstance(allowed, list) and allowed and all(type(a) is str for a in allowed)
            and len(allowed) == len(set(allowed))
            and set(allowed) <= {n["cluster"] for n in nodes.values()}, "CLUSTER_POLICY")
    require(type(p["allow_controller"]) is bool and p["probe"] == "https"
            and type(p["vantage"]) is str and ID.fullmatch(p["vantage"]), "PATH_POLICY")
    resources(p["workload"], positive=True)
    resident = resources(p["resident_in_sample"])
    require(all(resident[k] <= p["workload"][k] for k in DIM)
            and (p["current"] is not None or not any(resident.values())), "RESIDENT_DEMAND")
    resources(p["reserve"], positive=True)
    resources(p["growth"])
    number(p["limit_ms"], number(p["timeout_ms"], 120000, 1), 1)
    require(type(p["currency"]) is str and re.fullmatch(r"[A-Z]{3}", p["currency"]), "CURRENCY")
    number(p["budget"], MONEY)
    number(p["minimum_saving"], MONEY)
    number(p["transfer_gib"], 1 << 28)


def timing(data, name, p, start, now, key):
    if data is None:
        return {}, ["NO_TIMINGS"]
    exact(data, ("round", "node", "started", "observed", "vantage", "probe", "timeout_ms", "values"))
    require(data["node"] == name and data["round"] == key and type(data["timeout_ms"]) is int
            and all(data[k] == p[k] for k in ("probe", "vantage", "timeout_ms")), "PATH_MISMATCH")
    observation(data["observed"], start, now)
    observation(data["started"], start, now)
    require(data["started"] <= data["observed"], "PATH_WINDOW")
    series = data["values"]
    require(type(series) is list and 20 <= len(series) <= 1000, "TIMING_COUNT")
    good = sorted(number(v, p["timeout_ms"], 1) for v in series if v is not None)
    errors = len(series) - len(good)
    # Nearest-rank p95 of successes. A single missing response separately disqualifies the path.
    p95 = good[(95 * len(good) - 1) // 100] if good else None
    reasons = ["PATH_FAILURE"] if errors else []
    if good and p95 > p["limit_ms"]:
        reasons.append("LATENCY_LIMIT")
    return dict(attempts=len(series), errors=errors, p95_ms=p95), reasons


def margin(p, current, profile):
    # Credit only an explicit lower bound for this service throughout the
    # source sample. Zero (the default) assumes no confirmed overlap.
    def room(k):
        available = profile["available"][k]
        overlap = p["resident_in_sample"][k] if current else 0
        return available - (p["workload"][k] - overlap) - p["growth"][k] - p["reserve"][k]

    remaining = {k: room(k) for k in DIM}
    missed = [code for k, code in zip(DIM, EXHAUSTED) if remaining[k] < 0]
    slack = min(remaining[k] * 10000 // profile["total"][k] for k in DIM)
    require(abs(slack) < (1 << 53), "CAPACITY_RANGE")
    return dict(remaining=remaining, slack_bps=slack), missed


def bill(p, row, base, future):
    reasons = []
    if base is None or (future and row["fixed"] is None):
        reasons.append("NO_BASE_PRICE")
    if row["included_gib"] is None or row["overage"] is None:
        reasons.append("NO_RATE")
    if reasons:
        return {}, reasons
    variable = max(0, p["transfer_gib"] - row["included_gib"]) * row["overage"]
    amount = base + variable + (row["fixed"] if future else 0)
    require(amount < (1 << 53), "COST_RANGE")
    return dict(transfer=variable, monthly=amount), (["BUDGET"] if amount > p["budget"] else [])


def shape(hosts, nodes):
    exact(hosts, nodes, "INVENTORY_DRIFT")
    for name, row in hosts.items():
        n = nodes[name]
        base = {"role", "cluster", "fixed"}
        if n["role"] != "ingress":
            base.update(("included_gib", "overage"))
        if n["role"] in CURRENT:
            base.update(("review", "reviewed", "timing"))
        if n["role"] == "planned":
            base.add("forecast")
        exact(row, base)
        require(row["role"] == n["role"] and row["cluster"] == n["cluster"], "INVENTORY_DRIFT")
        for field, maximum in (("fixed", MONEY), ("included_gib", 1 << 28), ("overage", MONEY)):
            if row.get(field) is not None:
                number(row[field], maximum)


def ready(review, nodes, req, now):
    exact(review, ("schema", "source", "round", "inventory", "observed", "states"))
    require(review["schema"] == VIEW and review["source"] in ("OWNER", "COOLIFY")
            and review["round"] == req["round"] and review["inventory"] == req["inventory"], "MIXED_ROUND")
    observation(review["observed"], req["created"], now)
    states = exact(review["states"], (n for n in nodes if nodes[n]["role"] in CURRENT), "MISSING_HOST")
    expected = {n: "CONTROLLER" if nodes[n]["role"] == "controller" else "REGISTERED" for n in states}
    pending = False
    for name, state in states.items():
        require(state in (expected[name], "UNKNOWN", "UNAVAILABLE", "ABSENT", "PENDING"), "PANEL_STATUS")
        pending |= state == "PENDING"
    controller = next(n for n in states if nodes[n]["role"] == "controller")
    reasons = ["PANEL_PENDING"] if pending else []
    if states[controller] != "CONTROLLER" or req["hosts"][controller]["review"] != "READY":
        reasons.append("CONTROLLER_UNVERIFIED")
    return states, expected, reasons


def compare(spec, request, readings, key, now):
    """Evaluate one snapshot. No files, host inspection or fallback to current time."""
    nodes = inventory(spec)
    generation(key)
    req = exact(request, ("schema", "round", "inventory", "created", "policy", "hosts", "panel"))
    start = req["created"]
    require(req["schema"] == REQUEST and req["round"] == key and req["inventory"] == identity(spec, key),
            "MIXED_ROUND")
    observation(start, 1, now)
    p, hosts = req["policy"], req["hosts"]
    validate_policy(p, nodes)
    shape(hosts, nodes)
    panel, required, blockers = ready(req["panel"], nodes, req, now)
    require(type(readings) is dict and readings.keys() <= panel.keys(), "EXTRA_SAMPLE")
    charges = [r["fixed"] for r in hosts.values() if r["role"] != "planned"]
    fixed = None if None in charges else sum(charges)
    if fixed is None:
        blockers.append("NO_BASE_PRICE")
    rows = []
    measured = set()
    for name, item in sorted(hosts.items()):
        role, cluster = item["role"], item["cluster"]
        future, current = role == "planned", name == p["current"]
        row = dict(name=name, cluster=cluster, role=role, eligible=False)
        reasons = []
        rows.append(row)
        if role == "ingress":
            row.update(reasons=["INGRESS_ONLY"])
            continue
        if cluster not in p["clusters"]:
            reasons.append("GROUP_POLICY")
        if role == "controller" and not current and not p["allow_controller"]:
            reasons.append("CONTROLLER_RESERVED")
        in_scope = not reasons
        fees, money_errors = bill(p, item, fixed, future)
        row.update(fees)
        if future:
            forecast = item["forecast"]
            if forecast is None:
                reasons.append("NO_FORECAST")
            else:
                exact(forecast, ("total", "available", "p95_ms"))
                space, missed = margin(p, False, bundle(forecast["total"], forecast["available"]))
                estimate = number(forecast["p95_ms"], p["timeout_ms"], 1)
                row.update(space, estimated_p95_ms=estimate)
                reasons.extend(missed)
                if estimate > p["limit_ms"]:
                    reasons.append("LATENCY_LIMIT")
            reasons.extend(money_errors)
            row.update(forecast_fits=not reasons, reasons=["NOT_PROVISIONED", *reasons])
            continue
        require(item["review"] in REVIEWS, "READINESS")
        if item["review"] != "UNKNOWN" or item["reviewed"] is not None:
            observation(item["reviewed"], start, now)
        if item["review"] != "READY":
            reasons.append("NOT_REVIEWED" if item["review"] == "UNKNOWN" else item["review"])
        if panel[name] != required[name]:
            reasons.append("PANEL_" + panel[name])
        if current and (panel[name] != required[name] or item["review"] != "READY"):
            blockers.append("SOURCE_UNVERIFIED")
        if item["review"] in ("PENDING", "DRIFT"):
            blockers.append("HOST_REVIEW_REQUIRED")
        candidate = not reasons
        if name in readings:
            cap = capacity(readings[name], nodes[name], key, start, now)
            measured.add(name)
            if current and any(p["workload"][k] > cap["total"][k] or
                               p["resident_in_sample"][k] > cap["total"][k] - cap["available"][k]
                               for k in DIM):
                reasons.append("SOURCE_CAPACITY_CONFLICT")
                blockers.append("SOURCE_CAPACITY_CONFLICT")
            space, missed = margin(p, current, cap)
            row.update(space)
            reasons.extend(missed)
        else:
            reasons.append("MISSING_SAMPLE")
        perf, failures = timing(item["timing"], name, p, start, now, key)
        row.update(perf)
        reasons.extend(failures)
        reasons.extend(money_errors)
        if (in_scope and ("NOT_REVIEWED" in reasons or "PANEL_UNKNOWN" in reasons)
                or (candidate or current) and GAPS.intersection(reasons)):
            blockers.append("INCOMPLETE_COMPARISON")
        row.update(reasons=reasons, eligible=not reasons)
    windows = [r["timing"] for r in hosts.values() if r.get("timing") is not None]
    if windows:
        require(max(t["started"] for t in windows) <= min(t["observed"] for t in windows), "PATH_WINDOW")
    options = sorted([r for r in rows if r["eligible"]],
                     key=lambda r: (r["monthly"], r["p95_ms"], -r["slack_bps"], r["name"]))
    keep = next((r for r in options if r["name"] == p["current"]), None)
    best = options[0] if options else None
    savings = None
    if best is not None and keep is not None:
        savings = keep["monthly"] - best["monthly"]
        if savings == 0 or savings < p["minimum_saving"]:
            best = keep
    if blockers:
        reason, best, savings = "REVIEW_EVIDENCE", None, None
    elif best is None:
        reason = "NO_FIT"
    elif best is keep:
        reason = "STAY"
    else:
        reason = "REVIEW_MOVE" if p["current"] else "REVIEW_PLACEMENT"
    return dict(reason_code=reason, authority="NONE", changes=0, live_probe=False, snapshot_only=True,
                source=req["panel"]["source"], currency=p["currency"], fixed_monthly=fixed, budget=p["budget"],
                decision_id=digest(encode([req, readings])), expires=start + LIFETIME,
                current=p["current"], recommended=best["name"] if best else None, measured=len(measured),
                compared=len(panel), possible_saving=savings, issues=sorted(set(blockers)),
                shortlist=[row["name"] for row in options], nodes=rows, exit_code=2 if blockers else 0)
