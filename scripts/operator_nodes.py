"""One panel, multiple placement groups, explicit one-node registration receipts."""
from pathlib import Path
import os
import pwd
import secrets
import subprocess
import time

from scripts.coolify_nodes import Panel, check_controller, check_worker, detail, key_identity, observe, require_strict_mode, snapshot
from scripts.existing_common import (HEX, Stop, decode, digest, encode, lock, read, reply, require,
                                     same_directory, save, workspace)
from scripts.node_inventory import UUID, binding, describe, example, inventory, pin


def parser(commands):
    cli = commands.add_parser("nodes", help="inventory clusters and register prepared Coolify workers")
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("demo", help="offline synthetic inventory")
    for name in ("list", "status", "plan", "apply", "absence-plan", "resolve-absent"):
        sub = actions.add_parser(name, help="offline owner inventory" if name == "list"
                                 else "contact local Coolify" + (" and register one worker" if name == "apply" else " read-only"))
        sub.add_argument("--state", type=Path, required=True, help="exclusive private solo-nodes directory")
        if name == "status":
            sub.add_argument("--advisor-round", help="include a private placement view for this observation round")
        if name not in ("list", "status"):
            sub.add_argument("--node", required=True, help="prepared worker alias")
        if name in ("plan", "apply"):
            sub.add_argument("--validate", action="store_true",
                             help="request Coolify validation via root SSH on the new dedicated worker")
        if name in ("apply", "resolve-absent"):
            sub.add_argument("--exclusive", action="store_true", required=True,
                             help="owner confirms other writers paused and external API blocked")
            sub.add_argument("--approve-plan", required=True)
        if name == "resolve-absent":
            sub.add_argument("--confirmed-absent", action="store_true", required=True,
                             help="owner proved prior request terminated without a server or queued work")


def payload(n, marker):
    return dict(name=n["name"], description="Solo VPS " + n["cluster"] + " worker " + marker,
                user=n["user"], ip=n["ip"], port=n["port"], ssh_host_key=n["ssh_host_key"],
                private_key_uuid=n["private_key_uuid"], server_role="deployment", proxy_type="NONE",
                instant_validate=False)


def receipt(path, spec, nodes):
    # The pending journal is durable before the independent dispatch witness.
    # Losing the file must not turn an unanswered POST into a fresh plan.
    witnesses = [p for p in path.parent.iterdir() if p.name.startswith("dispatch-")]
    if not os.path.lexists(path):
        require(not witnesses, "JOURNAL_MISSING")
        return {}, None
    raw = read(path)
    records = decode(raw)
    require(isinstance(records, dict), "JOURNAL_INVALID")
    for alias, item in records.items():
        require(alias in nodes and nodes[alias]["role"] == "worker"
                and set(item) == {"binding", "marker", "uuid", "plan", "key", "expires"}
                and type(item["expires"]) is int and item["binding"] == binding(spec, nodes[alias])
                and all(HEX.fullmatch(item[k]) for k in ("marker", "plan", "key"))
                and (item["uuid"] is None or UUID.fullmatch(item["uuid"])), "MEMBERSHIP_DRIFT")
    require(sum(item["uuid"] is None for item in records.values()) <= 1, "JOURNAL_INVALID")
    active = {item["marker"]: item for item in records.values()}
    known = set()
    for witness in witnesses:
        marker = witness.name[9:-5]
        require(witness.name.endswith(".json") and HEX.fullmatch(marker), "JOURNAL_INVALID")
        item = active.get(marker)
        if item is None:
            archived = path.parent / ("absent-" + marker + ".json")
            require(os.path.lexists(archived), "JOURNAL_MISSING")
            item = decode(read(archived))
        require(item["marker"] == marker and read(witness) == dispatch_proof(item), "JOURNAL_INVALID")
        known.add(marker)
    require(all(not item["uuid"] or item["marker"] in known for item in records.values()), "JOURNAL_MISSING")
    return records, raw


def dispatch_proof(item):
    return encode({k: v for k, v in item.items() if k != "uuid"})


def confirm_dispatch(state, fd, spec, record, journal):
    witness = state / ("dispatch-" + record["marker"] + ".json")
    require(os.path.lexists(witness), "JOURNAL_MISSING")
    require(read(witness) == dispatch_proof(record), "JOURNAL_INVALID")
    require(read(state / "registrations.json") == journal, "JOURNAL_INVALID")
    require(decode(read(state / "registry.json")) == spec, "PLAN_CHANGED")
    same_directory(state, fd)


def readiness(rows):
    """Capture membership plus both flags before any per-worker detail queries."""
    return snapshot(rows), sorted((r["uuid"], r["is_usable"], r["is_reachable"]) for r in rows)


def examine(api, spec, nodes, records, target, *, rows=None):
    if rows is None:
        rows = observe(api, spec)
    local = next(r for r in rows if r["uuid"] == spec["controller_uuid"])
    expected = {local["uuid"]}
    view = describe(nodes)
    keys = api.request("security/keys") if records or target else None
    details = {}
    for item in view:
        n = nodes[item["name"]]
        if n["role"] == "controller":
            item.update(panel="CONTROLLER", usable=local["is_usable"], reachable=local["is_reachable"])
            continue
        if n["role"] != "worker":
            continue
        record = records.get(n["name"])
        matches = [r for r in rows if r["name"].casefold() == n["name"] or r["ip"] == n["ip"]
                   or (record and record["uuid"] == r["uuid"])]
        if not record:
            require(not matches, "UNOWNED_SERVER")
            item["panel"] = "ABSENT"
            continue
        if not matches and not record["uuid"]:
            raise Stop("OUTCOME_UNKNOWN")
        require(len(matches) == 1, "SERVER_DRIFT")
        row, = matches
        key_id, key_hash = key_identity(keys, n)
        details[row["uuid"]] = verify_row(api, n, record, row, key_id, key_hash)
        require(row["uuid"] not in expected, "SERVER_DRIFT")
        expected.add(row["uuid"])
        item.update(panel="REGISTERED" if record["uuid"] else "RECEIPT_PENDING",
                    usable=row["is_usable"], reachable=row["is_reachable"])
    require(len(expected) == len(rows), "UNMANAGED_SERVERS")
    if not target:
        return view, None, None
    if target["name"] in records:
        return view, next(r["uuid"] for r in rows if r["name"] == target["name"]), None
    require(all(r["uuid"] for r in records.values()), "RECONCILE_FIRST")
    require(local["is_usable"] and local["is_reachable"], "CONTROLLER_NOT_READY")
    require(len(rows) < 128, "PANEL_LIMIT")
    key_id, key_hash = key_identity(keys, target)
    for row in rows:
        server = details.get(row["uuid"]) or detail(api, row)
        require(server["private_key_id"] != key_id, "KEY_REUSED")
        require(pin(target) + " (ssh-ed25519)" not in server["settings"]["ssh_host_key_fingerprints"],
                "HOST_CONFLICT")
    return view, None, (key_id, key_hash, snapshot(rows))


def verify_row(api, node, record, row, key_id, key_hash):
    doc = detail(api, row)
    settings = doc["settings"]
    wanted = payload(node, record["marker"])
    require(record["uuid"] in (None, row["uuid"]) and record["key"] == key_hash
            and doc["private_key_id"] == key_id
            and all(doc[k] == wanted[k] for k in ("user", "ip", "port", "name", "description"))
            and settings["is_ssh_host_key_check_disabled"] is False
            and settings["server_role"] == "deployment" and doc["proxy"]["type"] == "NONE"
            and settings["ssh_host_key_fingerprints"] == [pin(node) + " (ssh-ed25519)"]
            and settings["ssh_host_key_pending_fingerprints"] == [], "SERVER_DRIFT")
    return doc


def canonical_state():
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/solo-nodes"


def absence(args, state, fd, path, api, spec, nodes, records, old):
    # A negative GET alone cannot rule out an in-flight request. Never retry POST here.
    item = records.get(args.node)
    require(item and time.time() > item["expires"] and time.time() > nodes[args.node]["prepared_until"],
            "REVIEW_PENDING")
    remaining = {k: r for k, r in records.items() if k != args.node}
    view, _, _ = examine(api, spec, nodes, remaining, None)
    plan = digest(encode(["close-absent-v1", spec, records, view]))
    if args.action == "absence-plan":
        return dict(reason_code="VERIFY_ABSENCE", plan_id=plan, live_probe=True, changes=0,
                    previously_registered=item["uuid"] is not None)
    require(args.confirmed_absent and args.approve_plan == plan, "PLAN_CHANGED")
    # Retain an immutable local record. A crash after archival can resume this same plan.
    archive = state / ("absent-" + item["marker"] + ".json")
    if os.path.lexists(archive):
        require(read(archive) == encode(item), "ARCHIVE_CONFLICT")
    else:
        same_directory(state, fd)
        save(archive, encode(item))
    persist(state, fd, spec, path, remaining, old)
    return dict(reason_code="ABSENCE_RECORDED", changes=0, live_probe=True)


def execute(args):
    if args.action == "demo":
        return dict(reason_code="SIMULATED", nodes=describe(inventory(example())), live_probe=False)
    key = getattr(args, "advisor_round", None)
    if key is not None:
        from scripts import advisor_schema
        require(args.action == "status", "ACTION_NOT_ALLOWED")
        advisor_schema.generation(key)
    state = workspace(args.state, "solo-nodes")
    with lock(state) as fd:
        spec = decode(read(state / "registry.json"))
        nodes = inventory(spec)
        path = state / "registrations.json"
        records, old = receipt(path, spec, nodes)
        if args.action == "list":
            return dict(reason_code="DECLARED", nodes=describe(nodes), live_probe=False,
                        pending=any(not r["uuid"] for r in records.values()))
        require(state == canonical_state(), "CANONICAL_STATE_REQUIRED")
        if args.action in ("apply", "resolve-absent"):
            require(args.exclusive, "EXCLUSIVE_WINDOW_REQUIRED")
        target = None
        if args.action != "status":
            require(args.node in nodes and nodes[args.node]["role"] == "worker", "WORKER_ONLY")
            target = nodes[args.node]
        check_controller(spec)
        api = Panel(state)
        if args.action in ("absence-plan", "resolve-absent"):
            return absence(args, state, fd, path, api, spec, nodes, records, old)
        rows = None
        if key is not None:
            observed = int(time.time())
            rows = observe(api, spec)
            original = readiness(rows)
        view, uuid, proof = examine(api, spec, nodes, records, target, rows=rows)
        if target is None:
            pending = any(not r["uuid"] for r in records.values())
            result = dict(reason_code="RECEIPT_PENDING" if pending else "OBSERVED", nodes=view,
                          live_probe=True, exit_code=2 if pending else 0)
            if key is not None and not pending:
                require_strict_mode(spec, api)
                require(readiness(observe(api, spec)) == original, "PANEL_CHANGED")
                same_directory(state, fd)
                require(decode(read(state / "registry.json")) == spec and receipt(path, spec, nodes)[1] == old,
                        "STATE_CHANGED")
                require(observed <= int(time.time()) < observed + advisor_schema.LIFETIME, "STALE_READING")
                result["advisor"] = advisor_schema.projection(spec, nodes, view, key, observed)
            return result
        record = records.get(args.node)
        if record:
            confirm_dispatch(state, fd, spec, record, old)
            plan = record["plan"]
            operation = "NO_OP" if record["uuid"] else "RECONCILE"
            if args.action == "apply" and not record["uuid"]:
                require(args.approve_plan == plan, "PLAN_CHANGED")
                record["uuid"] = uuid
                updated = persist(state, fd, spec, path, records, old)
                confirm_dispatch(state, fd, spec, record, updated)
                operation = "RECONCILED"
            return dict(reason_code=operation, changes=0, plan_id=plan, live_probe=True)
        now = int(time.time())
        expires = target["prepared_until"]
        require(now < expires <= now + 900, "PREPARATION_REQUIRED")
        require_strict_mode(spec, api)
        check_worker(target)
        plan = digest(encode(["register-worker-v1", spec, args.node, proof, records, args.validate]))
        require(time.time() < expires, "PREPARATION_REQUIRED")
        if args.action == "plan":
            return dict(reason_code="REGISTER_WORKER", node=args.node, cluster=target["cluster"],
                        plan_id=plan, expires=expires, changes=1, live_probe=True,
                        ssh_pin="MATCH", prerequisites="OWNER_ATTESTED", validation_requested=args.validate)
        require(plan == args.approve_plan, "PLAN_CHANGED")
        marker = secrets.token_hex(32)
        record = records[args.node] = dict(binding=binding(spec, target), plan=plan,
                                           marker=marker, key=proof[1], uuid=None, expires=expires)
        require(time.time() < expires, "PREPARATION_REQUIRED")
        pending = persist(state, fd, spec, path, records, old)
        same_directory(state, fd)
        save(state / ("dispatch-" + marker + ".json"), dispatch_proof(record))
        require(receipt(path, spec, nodes)[1] == pending, "JOURNAL_INVALID")
        confirm_dispatch(state, fd, spec, record, pending)
        try:
            require(time.time() < expires, "PREPARATION_REQUIRED")
            result = api.request("servers", payload(target, marker))
            view, uuid, _ = examine(api, spec, nodes, records, target)
            require(uuid == result["uuid"], "SERVER_DRIFT")
            confirm_dispatch(state, fd, spec, record, pending)
            record["uuid"] = uuid
            committed = persist(state, fd, spec, path, records, pending)
            confirm_dispatch(state, fd, spec, record, committed)
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
            raise Stop("OUTCOME_UNKNOWN") from None
        if args.validate:
            # Never issue this RPC on a replay. A lost response requires checking the panel.
            try:
                require_strict_mode(spec, api)
                check_worker(target)
                confirm_dispatch(state, fd, spec, record, committed)
                require(time.time() < expires, "PREPARATION_REQUIRED")
                api.request("servers/" + uuid + "/validate", {"install": False})
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError,
                    subprocess.SubprocessError):
                return dict(reason_code="CHECK_VALIDATION", node=args.node, changes=1,
                            live_probe=True, registered=True, exit_code=2)
        confirm_dispatch(state, fd, spec, record, committed)
        return dict(reason_code="REGISTERED", node=args.node, changes=1, live_probe=True,
                    validation_requested=args.validate)


def persist(state, fd, spec, path, records, old):
    same_directory(state, fd)
    require(decode(read(state / "registry.json")) == spec, "PLAN_CHANGED")
    data = encode(records)
    save(path, data, previous=old)
    return data


def command(args):
    return reply("nodes", lambda: execute(args))
