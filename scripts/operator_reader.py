"""Opt-in, local read-only controller selection. No replacement of either registration."""
from contextlib import ExitStack
import os
from pathlib import Path
import pwd
import re
import subprocess

from scripts import operator_fleet as fleet
from scripts.existing_common import decode, digest, encode, lock, read, reply, require, same_directory, save
from scripts.operator_installation import validate_registration
from scripts.operator_release import REPOSITORY, verify_checkout

LEGACY = "dce771cf9cb6c706d14c91189b59390ad33959da"
ROOT = Path(__file__).resolve().parents[1]
MARK = "reader.json"
SCHEMA = "solo-vps.status-reader.v1"


def registrations(dirs):
    docs = []
    for directory in dirs:
        require(not any(os.path.lexists(directory / n)
                        for n in ("operation-journal.json", "proxy-operation.json")), "REVIEW_JOURNAL")
        record = validate_registration(decode(read(directory / "installation.json")))
        require(record["registration_reported"] and record["pending_operation_id"] is None, "PENDING")
        docs.append(record)
    old, current = docs
    pin = current["ssh_host_pin"]
    release = current["release"]
    require(current["installation_id"] != old["installation_id"] and pin["host"] == "127.0.0.1"
            and pin["port"] == 22 and old.get("ssh_host_pin", {}).get("key") != pin["key"]
            and release["repository"] == REPOSITORY and release["tag"] == "v0.5.0"
            and release["commit"] == LEGACY and release["coolify_version"] == "4.7.10",
            "WRONG_REGISTRATION")
    return docs


def read_status(src, commit, home, state, release):
    require(src.is_relative_to(home) and src.resolve(strict=True) == src and src != home, "UNSAFE_SOURCE")
    verify_checkout(src, commit)
    user = pwd.getpwuid(os.getuid()).pw_name
    env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME=str(home), USER=user, LOGNAME=user,
               LANG="C.UTF-8", SOLO_VPS_STATE_DIR=str(state))
    proc = subprocess.run(["/usr/bin/python3", "-IB", str(src/"bin/solo-vps"), "status", "--json"],
                          env=env, cwd="/", stdin=subprocess.DEVNULL, capture_output=True, timeout=150)
    require(proc.returncode == 0, "STATUS_BLOCKED")
    doc = decode(proc.stdout)
    verify_checkout(src, commit)
    require(doc["reason_code"] == "OK" and doc["channel"] == "stable" and doc["freshness"] == "FRESH"
            and doc["source"] == {"verified": True, "commit": release["commit"], "tag": release["tag"]}
            and doc["reservation"] == "empty" and doc["pending_phase"] is None and not doc["pending_host"]
            and not doc["drift"] and not doc["checks"]["failed"] and set(doc["checks"]["skipped"]) <= {"audit"}
            and set(doc["checks"]["passed"]) == {"managed_marker", "coolify_container", "traefik_container",
                                                 "target_operation_guard"} and doc["coolify"]["health"] == doc["traefik"]["health"] == "healthy",
            "UNVERIFIED_STATUS")
    return {k: doc[k] for k in ("coolify", "traefik", "checks", "source", "channel")}


def audit(record, controller, before, versions):
    from scripts.solo_vps_cli import registered_observation
    from scripts.operator_queries import status_response
    manifest, observation = registered_observation(record, recovered_controller=controller)
    doc = status_response(record["release"], manifest, observation, None, allow_stable=True)
    require(doc["reason_code"] == "OK" and doc.get("channel") == "stable"
            and observation.get("stable") == "verified" and all(doc[k] == v for k, v in before.items())
            and doc["coolify"]["observed"] == versions["coolify"]
            and doc["traefik"]["observed"] == versions["proxy"]
            and observation["sentinel"]["version"] == versions["sentinel"], "LIVE_MISMATCH")


def selection(args, home, dirs, observer, existing):
    from scripts.operator_installation import target_settings
    docs = registrations(dirs)
    current = docs[1]
    fingerprint = digest(encode(docs))
    packet = decode(read(args.summary))
    report, _ = fleet.inspect(packet, observer)
    require(not report["gaps"] and report["source"] == ("SIMULATED" if args.lab else "REPORTED"), "CHECK_EVIDENCE")
    require(packet["inventory"]["pair"] == digest(encode(["observer", fingerprint])), "WRONG_PAIR")
    require(report["versions"]["reader"] == "0.5.0", "UNSUPPORTED_READER")
    src = Path(current["source"])
    cfg = home / ".local/share/solo-vps/config"
    require(current["config"] == str(cfg/"config.yml") and current["inventory"] == str(cfg/"hosts.yml")
            and target_settings(current).binding == current["target_binding"], "CONFIG_MISMATCH")
    inputs = {key: digest(read(Path(current[key]))) for key in ("config", "inventory")}
    key = dict(schema=SCHEMA, previous=LEGACY, selected=args.commit, observer=digest(encode(observer)),
               controller=fingerprint, inputs=inputs)
    if existing:
        require(existing == key, "SELECTION_DRIFT")
    require(re.fullmatch("[0-9a-f]{40}", args.commit) and args.commit != LEGACY, "INVALID_PIN")
    verify_checkout(ROOT, args.commit)
    if args.action == "status":
        reader, pin = (ROOT, args.commit) if existing else (src, LEGACY)
        old = read_status(reader, pin, home, dirs[1].parent, current["release"])
    else:
        old = read_status(src, LEGACY, home, dirs[1].parent, current["release"])
        new = read_status(ROOT, args.commit, home, dirs[1].parent, current["release"])
        require(old == new, "READER_DISAGREEMENT")
    audit(current, fingerprint, old, report["versions"])
    require(registrations(dirs) == docs and all(digest(read(Path(current[k]))) == v for k, v in inputs.items())
            and decode(read(args.summary)) == packet and not fleet.inspect(packet, observer)[0]["gaps"],
            "STATE_CHANGED")
    plan_id = digest(encode(["select", key, old, report["plan_id"]]))
    return key, dict(plan_id=plan_id, selected=args.commit if existing else LEGACY,
                     compared=[] if args.action == "status" else [LEGACY, args.commit], registration=LEGACY, changes=0, scope="STATUS_ONLY",
                     channel="stable", source=report["source"], live_probe=True, audit="SKIPPED",
                     installed=old["coolify"]["observed"], authority="NONE")


def run(args):
    require(os.getuid() == os.geteuid() != 0, "ADMIN_REQUIRED")
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    require(Path.home() == home, "HOME_MISMATCH")
    location = home/".local/share/solo-vps"
    dirs = [location/k/"cli" for k in ("state", "state-recovered")]
    with ExitStack() as stack:
        if args.action == "identity":
            handles = [stack.enter_context(lock(path)) for path in dirs]
            docs = registrations(dirs)
            for path, handle in zip(dirs, handles):
                same_directory(path, handle)
            return dict(reason_code="LOCAL_BINDING", pair=digest(encode(["observer", digest(encode(docs))])),
                        authority="NONE", live_probe=False)
        fd = stack.enter_context(lock(args.state))
        observer = fleet.receipt(args.state)
        require(observer, "NOT_REGISTERED")
        path = args.state / MARK
        raw = read(path) if os.path.lexists(path) else None
        existing = decode(raw) if raw is not None else None
        if raw is not None:
            fleet.facts.exact(existing, ("schema", "previous", "selected", "observer", "controller", "inputs"))
            fleet.facts.exact(existing["inputs"], ("config", "inventory"))
            for value in [existing["controller"], *existing["inputs"].values()]:
                fleet.facts.token(value)
            require(re.fullmatch("[0-9a-f]{40}", existing["selected"]), "FOREIGN_SELECTION")
            require(raw == encode(existing) and existing["schema"] == SCHEMA and existing["previous"] == LEGACY
                    and existing["observer"] == digest(encode(observer)), "FOREIGN_SELECTION")
        if args.action in ("rollback", "rollback-plan"):
            require(existing, "NO_READER")
            approval = digest(encode(["rollback", existing]))
            if args.action == "rollback-plan":
                return dict(reason_code="ROLLBACK_PLAN", plan_id=approval, scope="STATUS_ONLY")
            require(approval == args.approve_plan and read(path) == raw, "APPROVAL_MISMATCH")
            same_directory(args.state, fd)
            os.unlink(MARK, dir_fd=fd)
            os.fsync(fd)
            return dict(reason_code="READER_REMOVED", live_probe=False, changes=1)
        require((ROOT / ".git").is_dir(), "FULL_SOURCE")
        handles = [stack.enter_context(lock(d)) for d in dirs]
        key, result = selection(args, home, dirs, observer, existing)
        for directory, handle in zip(dirs, handles):
            same_directory(directory, handle)
        if args.action == "status":
            return dict(result, reason_code="READER_OK" if existing else "LEGACY_OK")
        if args.action == "plan":
            return dict(result, reason_code="READER_PLAN", changes=int(not existing))
        require(args.approve_plan == result["plan_id"], "APPROVAL_MISMATCH")
        if existing:
            return dict(result, reason_code="NO_OP")
        require(observer == fleet.receipt(args.state), "OBSERVER_CHANGED")
        same_directory(args.state, fd)
        save(path, encode(key))
        return dict(result, reason_code="READER_SELECTED", selected=args.commit, changes=1)


def parser(commands):
    cli = commands.add_parser("reader", allow_abbrev=False, help="compare pinned loopback status readers as admin")
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("identity", allow_abbrev=False)
    for name in ("plan", "select", "status", "rollback-plan", "rollback"):
        mode = actions.add_parser(name, allow_abbrev=False)
        mode.add_argument("--state", type=Path, required=True)
        if name in ("select", "rollback"):
            mode.add_argument("--approve-plan", required=True)
        if name in ("plan", "select", "status"):
            mode.add_argument("--summary", type=Path, required=True)
            mode.add_argument("--commit", required=True, help="trusted full commit of this controller checkout")
            mode.add_argument("--lab", action="store_true", help="require simulated exports, still probes the host via SSH")


def command(args):
    return reply("reader", lambda: run(args))
