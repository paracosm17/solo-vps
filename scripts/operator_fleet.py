"""Observe an existing externally owned pair from a trusted export. No remote writer."""
import os
from pathlib import Path
import time

from scripts import fleet_evidence as facts, operator_notes
from scripts.existing_common import decode, digest, encode, lock, read, reply, require, same_directory, save, workspace

MARK = "observer.json"
SCHEMA = "solo-vps.observer.v1"


def receipt(folder):
    workspace(folder, "solo-observer")
    filename = folder / MARK
    if not os.path.lexists(filename):
        return None
    saved = decode(read(filename))
    facts.exact(saved, ("schema", "baseline", "accepted", "floor", "mode", "source"))
    require(saved["schema"] == SCHEMA and saved["mode"] == "OBSERVE"
            and saved["source"] in ("SIMULATED", "REPORTED"), "OBSERVER_CONFLICT")
    for key in ("baseline", "accepted"):
        facts.token(saved[key])
    facts.exact(saved["floor"], facts.GROUPS)
    for n in saved["floor"].values():
        facts.number(n, 1)
    require(encode(saved) == read(filename), "OBSERVER_CONFLICT")
    return saved


def inspect(data, registration=None):
    detail = facts.evaluate(data)
    baseline = detail.pop("baseline")
    simulated = detail["source"] == "SIMULATED"
    gaps = detail["gaps"]
    if registration and (baseline != registration["baseline"] or detail["source"] != registration["source"]):
        gaps.append("observer.changed")
    stamp = {name: entry["observed"] for name, entry in data.items()}
    if registration and any(stamp[k] < v for k, v in registration["floor"].items()):
        gaps.append("observer.stale")
    if gaps:
        if "observer.changed" in gaps:
            code = "BASELINE_DRIFT"
        elif any(v.endswith((".stale", ".future")) for v in gaps):
            code = "STALE"
        elif any(v.endswith(".FAIL") for v in gaps):
            code = "DRIFT"
        else:
            code = "INCOMPLETE"
    else:
        code = "SIMULATED" if simulated else ("OBSERVED" if registration else "OBSERVATION_PLAN")
    proposed = dict(schema=SCHEMA, baseline=baseline, accepted=detail["plan_id"], mode="OBSERVE", floor=stamp,
                    source=detail["source"])
    return dict(detail, reason_code=code, exit_code=2 if gaps else 0, registered=bool(registration),
                next_action="REFRESH_EVIDENCE" if gaps else "NONE" if registration else "REVIEW_LOCAL_REGISTRATION",
                authority="NONE", live_probe=False, snapshot_only=True), proposed


def observe(args):
    if args.action.startswith("guide-"):
        return operator_notes.operation(args)
    if args.action == "sample":
        workspace(args.into, "solo-inputs")
        with lock(args.into):
            require(not list(args.into.iterdir()), "DESTINATION_EXISTS")
            for key, value in example().items():
                save(args.into / (key + ".json"), encode(value))
        return dict(reason_code="SIMULATED", live_probe=False, changes=len(facts.GROUPS), authority="NONE")
    if args.action == "export":
        workspace(args.out.parent, "solo-exports")
        require(args.out.name.endswith(".json") and args.out.name != MARK
                and not args.inputs.is_relative_to(args.out.parent) and not args.out.is_relative_to(args.inputs),
                "EXPORT_CONFLICT")
        facts_in = facts.adapt(args.inputs)
        display, _ = inspect(facts_in)
        require(facts.adapt(args.inputs) == facts_in, "SOURCE_CHANGED")
        save(args.out, encode(facts_in))
        return dict(display, exported=True)
    if args.action == "plan":
        return inspect(decode(read(args.summary)))[0]
    with lock(args.state) as fd:
        existing = receipt(args.state)
        path = args.state / MARK
        if args.action in ("forget-plan", "forget"):
            require(existing, "NOT_REGISTERED")
            require(not os.path.lexists(args.state / "reader.json"), "READER_SELECTED")
            removal = digest(encode(["forget", existing]))
            if args.action == "forget-plan":
                return dict(reason_code="FORGET_PLAN", plan_id=removal, authority="NONE")
            require(removal == args.approve_plan, "APPROVAL_MISMATCH")
            require(read(path) == encode(existing), "OBSERVER_CONFLICT")
            same_directory(args.state, fd)
            os.unlink(MARK, dir_fd=fd)
            os.fsync(fd)
            return dict(reason_code="OBSERVER_REMOVED", authority="NONE")
        raw = read(args.summary)
        display, proposed = inspect(decode(raw), existing)
        if existing:
            display["registration_plan"] = existing["accepted"]
        if args.action == "status":
            require(existing, "NOT_REGISTERED")
            return display
        if display["gaps"]:
            return display
        require(proposed["accepted"] == args.approve_plan, "APPROVAL_MISMATCH")
        if existing:
            return dict(display, changes=0, reason_code="NO_OP")
        require(receipt(args.state) is None and raw == read(args.summary), "SOURCE_CHANGED")
        same_directory(args.state, fd)
        save(path, encode(proposed))
        return dict(display, registered=True, reason_code="OBSERVER_ADDED", changes=1, next_action="NONE",
                    registration_plan=proposed["accepted"])


def parser(commands):
    fleet = commands.add_parser("fleet", allow_abbrev=False, help="offline evidence for externally owned hosts")
    actions = fleet.add_subparsers(dest="action", required=True)
    export = actions.add_parser("export", allow_abbrev=False)
    export.add_argument("--inputs", type=Path, required=True)
    export.add_argument("--out", type=Path, required=True)
    actions.add_parser("demo", allow_abbrev=False)
    sample = actions.add_parser("sample", help="write synthetic owner inputs in an empty solo-inputs directory")
    sample.add_argument("--into", type=Path, required=True)
    operator_notes.parser(actions)
    for name in ("plan", "accept", "status", "forget-plan", "forget"):
        mode = actions.add_parser(name, allow_abbrev=False)
        if name not in ("forget-plan", "forget"):
            mode.add_argument("--summary", type=Path, required=True)
        if name != "plan":
            mode.add_argument("--state", type=Path, required=True)
        if name in ("accept", "forget"):
            mode.add_argument("--approve-plan", required=True)


def demo():
    now = int(time.time())
    packet = {}
    for group in facts.GROUPS:
        packet[group] = dict(schema=facts.SCOPE, group=group, generation=digest(b"sample"),
                             pair=digest(b"fictional"), source="SIMULATED", observed=now,
                             coverage="COMPLETE", checks=dict.fromkeys(facts.CHECKS[group], "PASS"))
    versions = dict(zip(facts.VERSIONS, ("0.5.0", "0.5.0", "4.7.13", "3.8.3", "1.1.10", "3.8.3", "2.8.5")))
    packet["inventory"].update(owners=facts.OWNERS.copy(), projects=2, applications=4, versions=versions,
                               platform="ubuntu24-amd64-recovered-stable")
    packet["routes"]["routes"] = dict(counts=dict.fromkeys(facts.ROUTES, 1), verified="PASS",
                                       policy=digest(b"sample policy"))
    packet["inventory"].update(expected_routes=dict.fromkeys(facts.ROUTES, 1), policy=digest(b"sample policy"))
    packet["backups"]["copies"] = {k: dict(captured=now-180, restored=now-60, proof="PASS")
                                     for k in facts.COPY_CLASSES}
    return packet


def example():
    groups = demo()
    rows = []
    for kind, host, path in (("passthrough", "hub", "/"), ("guest", "guest", "/"),
                             ("wildcard", "*.hub", "/"), ("exception", "preview", "/"),
                             ("panel", "panel", "/"), ("webhook", "hooks", "/events/one"),
                             ("assets", "cdn", "/only/images")):
        rows.append(dict(kind=kind, host=host+".example.org", path=path, proxy_v2=kind == "guest",
                         access={"panel": "owner", "webhook": "signed", "assets": "readonly",
                                 "wildcard": "one_label_tickets"}.get(kind, "public"),
                         tls="edge" if kind == "exception" else "origin",
                         transport="tunnel" if kind in ("panel", "webhook", "assets") else "reverse_ssh",
                         checks=dict.fromkeys(("certificate", "response", "denied", "trusted_hop"), "PASS")))
    groups["routes"]["routes"] = rows
    groups["inventory"]["policy"] = facts.route_summary(rows)["policy"]
    for item in groups["backups"]["copies"].values():
        item.update(snapshot="b"*64, external="b"*64, isolated="b"*64, verified=item.pop("proof"))
    return groups


def command(args):
    return reply("fleet", lambda: inspect(demo())[0] if args.action == "demo" else observe(args))
