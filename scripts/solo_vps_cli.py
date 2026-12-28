"""Controller commands for the registered Solo VPS installation."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

from scripts.operator_installation import (
    InstallationError,
    RegistrationRequired,
    installation_lock,
    load,
    owned_path,
    register,
    settings,
    target_settings,
)
from scripts.operation_record import OperationRecordError, OperationRecordStore
from scripts.operator_journal import JournalError, OperationJournal
from scripts.operator_next import agent_brief, diagnosis, diagnosis_text, next_response, next_text
from scripts.operator_observation import ObservationError, observe, pinned_ssh_args, unavailable_observation
from scripts.operator_queries import (
    history_response, plan_response, query_output, response, runtime_checks_passed, status_response, status_text,
)
from scripts.operator_update import PlanError, confirmed_plan_result, make_plan
from scripts.operator_release import GitHubRateLimit, ReleaseError, registered_manifest, verify_release

ROOT = Path(__file__).resolve().parents[1]


def observe_registered(record, *, stable_base=None):
    pin = record.get("ssh_host_pin")
    target = target_settings(record, ssh_host_pin=pin)
    if target.binding != record["target_binding"]:
        raise InstallationError("target identity changed; review the registered inventory and config")
    # A separate directory keeps the original inventory's host_vars and group_vars out of Ansible.
    with tempfile.TemporaryDirectory(prefix="solo-vps-inventory-", dir="/tmp") as directory:
        transport = {"ssh_args": pinned_ssh_args(pin, Path(directory))} if pin is not None else {}
        if stable_base is not None:
            transport["stable_base"] = stable_base
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".yml", dir=directory) as inventory:
            inventory.write(target.inventory)
            inventory.flush()
            observation = observe(
                ROOT,
                Path(record["config"]),
                Path(inventory.name),
                Path(record["playbook"]),
                Path(record["collections"]),
                **transport,
            )
    if target_settings(record, ssh_host_pin=pin) != target:
        raise InstallationError("target configuration changed during observation; repeat the check")
    return observation, target.sentinel_url


def registered_observation(record, *, recovered_controller=None):
    release = record["release"]
    try:
        manifest = registered_manifest(owned_path(Path(record["source"]), directory=True), release)
    except (ReleaseError, InstallationError):
        manifest = None
    # Only status and its read-only consumers ask about Stable. Reviewed plans
    # continue to observe the host against the original registration.
    base = None
    if manifest and manifest.get("version") == "4.7.10":
        base = {"version": manifest["version"], "artifacts": manifest["artifacts"],
                "manifest_sha256": release["manifest_sha256"]}
        if recovered_controller is not None:
            base["recovered_controller"] = recovered_controller
    try:
        result, _ = observe_registered(record, stable_base=base)
    except ObservationError:
        result = unavailable_observation("Target observation could not be started.")
    return manifest, result


def status(directory, record):
    manifest, result = registered_observation(record)
    return status_response(record["release"], manifest, result, journal_phase(directory, record), allow_stable=True)


def journal_phase(directory, record):
    journal = OperationJournal(directory, record["installation_id"]).read()
    pending = record["pending_operation_id"]
    if journal is None:
        if pending:
            raise JournalError("controller registration references a missing recovery journal")
        return None
    phase = journal["phase"]
    if pending is None and phase["last_completed"] == "complete" and journal["report_published"]:
        return None
    if journal["operation_id"] != pending:
        raise JournalError("controller registration and recovery journal require reconciliation")
    return phase["active"] or phase["stopped_at"] or phase["last_completed"] or "plan"


def update_plan(directory, record, tag, *, display=True, for_staging=False):
    from scripts.operator_release import target_release

    if journal_phase(directory, record):
        raise PlanError("a pending controller operation requires reconciliation", "PENDING_OPERATION")
    active = registered_manifest(owned_path(Path(record["source"]), directory=True), record["release"])
    target, manifest = target_release(tag)
    if "proxy" not in manifest:
        raise PlanError("release has no reviewed proxy identity", "RELEASE_UNVERIFIED")
    obs, sentinel_url = observe_registered(record)
    if for_staging:
        from scripts.operator_versions import host_blocker, incomplete, transition

        blocker = incomplete(active) or transition(active, manifest) or host_blocker(
            {}, record, active, obs, None, sentinel_url, (target, manifest), None)
        if blocker:
            raise PlanError(f"staging blocked ({blocker}). Review versions before preparing a candidate")
    plan = make_plan(record, obs, target, manifest, sentinel_url)
    if display:
        preview = plan_response(plan, obs)
        proxy = preview["traefik"]
        print(f"Action: {preview['action']} · observed {preview['observed_at']}")
        print(f"Source: {preview['active_commit']} -> {preview['tag']} ({preview['target_commit']})")
        print(f"Coolify: {preview['from_version']} -> {preview['to_version']}")
        print(f"Traefik: {proxy['version']} {proxy['digest']}")
        for warning in preview["warnings"]:
            print("Warning:", warning)
        if not preview["executable"]:
            print("Preview only: this build cannot apply the transition.")
        print("Plan ID:", preview["plan_id"])
    return plan, obs


def staged_progress(args):
    from scripts.prepare_source_update import SourceUpdateError, candidate_state

    reason = "CANDIDATE_CONFLICT"
    try:
        directory, _ = settings(args)
        record = load(directory)
        if journal_phase(directory, record):
            reason = "PENDING_OPERATION"
        else:
            source = owned_path(Path(record["source"]), directory=True)
            registered_manifest(source, record["release"])
            reason = candidate_state(source, args.tag)
            if load(directory) != record or journal_phase(directory, record):
                reason = "PENDING_OPERATION"
    except (InstallationError, JournalError, OSError, ReleaseError, SourceUpdateError):
        reason = "CHECK_UNAVAILABLE"
    action = {
        "SOURCE_STAGED": "REVIEW_RUNBOOK", "NOT_STAGED": "PREVIEW_PLAN",
        "PENDING_OPERATION": "REVIEW_OPERATION", "CHECK_UNAVAILABLE": "REVIEW_REGISTRATION",
    }.get(reason, "PRESERVE_AND_INSPECT")
    ok = reason in ("SOURCE_STAGED", "NOT_STAGED")
    return {"schema": "solo-vps.staging.v1", "reason_code": reason, "next_action": action,
            "request_ok": ok, "exit_code": 0 if ok else 2, "executable": False, "read_only": True,
            "host_checked": False}


def prepare_update(directory, args):
    from scripts.prepare_source_update import SourceUpdateError, prepare_candidate
    from scripts.operator_release import resolve_release

    if not re.fullmatch("[0-9a-f]{64}", args.prepare):
        raise PlanError("preparation requires the full reviewed plan ID")
    with installation_lock(directory):
        record = load(directory)
        plan, _ = update_plan(directory, record, args.tag, display=False, for_staging=True)
        if (plan["plan_id"] != args.prepare or plan["tag"] != args.tag or plan["action"] == "NO_OP"
                or load(directory) != record or journal_phase(directory, record)):
            raise PlanError("the plan changed or requires no staging")

        def pinned(tag):
            identity = resolve_release(tag)
            if identity["commit"] != plan["target_commit"]:
                raise ReleaseError("published target changed")
            return identity

        print("Preparing verified source only. No host activation.", flush=True)
        try:
            prepare_candidate(Path(record["source"]), args.tag, release_resolver=pinned)
        except (SourceUpdateError, KeyboardInterrupt) as exc:
            raise PlanError("staging stopped. Inspect update --progress with the same tag before retrying") from exc
        if load(directory) != record or journal_phase(directory, record):
            raise PlanError("registration changed. Preserve the candidate and reconcile the operation")
    print("SOURCE_STAGED · source only. Keep the active installation. Use its verified sibling for release checks. Skip make source-update-prepare.")
    return 0


def confirmed_update(directory, args):
    approval = args.approve_plan
    if approval is None:
        plan, _ = update_plan(directory, load(directory), args.tag)
        if not sys.stdin.isatty():
            raise PlanError("non-interactive update requires --approve-plan and the displayed plan ID")
        print("To confirm, enter the displayed plan ID:", flush=True)
        approval = sys.stdin.readline().strip()
        if approval != plan["plan_id"]:
            raise PlanError("the displayed plan was not confirmed")
    if not re.fullmatch("[0-9a-f]{64}", approval):
        raise PlanError("approval requires the full lowercase SHA-256 plan ID")
    with installation_lock(directory):
        plan, obs = update_plan(directory, load(directory), args.tag)
        if approval != plan["plan_id"]:
            raise PlanError("approval does not match the current plan; review the new plan ID")
        result = confirmed_plan_result(plan, obs["observed_at"])
        OperationRecordStore(directory).publish(result)
    if result["outcome"] == "BLOCKED":
        raise PlanError("this transition requires a guarded target executor, unavailable in this build")
    print("NO_OP: the registered source and observed platform already match this release.")
    return 0


def next_step(directory, record, *, explain=False):
    phase = journal_phase(directory, record)
    if phase:
        return {**response("next", "PENDING_OPERATION"), "pending_phase": phase}
    manifest, result = registered_observation(record)
    try:
        history = history_response(OperationRecordStore(directory).latest_entry())
    except OperationRecordError:
        history = response("logs", "REPORT_INVALID")
    # Never combine a probe with a different registration or a newly reserved operation.
    if load(directory) != record:
        return response("next", "REGISTRATION_CHANGED")
    phase = journal_phase(directory, record)
    if phase:
        return {**response("next", "PENDING_OPERATION"), "pending_phase": phase}
    current = status_response(record["release"], manifest, result, phase, allow_stable=True)
    decision = next_response(current, history, runtime_ok=runtime_checks_passed(result), registration=record)
    return diagnosis(decision, current) if explain else decision


def versions(args):
    from scripts.operator_versions import versions_report

    if args.from_tag is not None:
        return versions_report(from_tag=args.from_tag)
    directory, _ = settings(args)
    record = load(directory)
    phase = journal_phase(directory, record)
    try:
        active = registered_manifest(owned_path(Path(record["source"]), directory=True), record["release"])
    except (ReleaseError, InstallationError):
        active = None
    if args.offline:
        return versions_report(record=record, active=active, phase=phase, offline=True)
    try:
        observation, sentinel_url = observe_registered(record)
    except ObservationError:
        observation, sentinel_url = unavailable_observation("Target observation could not be started."), None
    return versions_report(record=record, active=active, observation=observation,
                           phase=phase, sentinel_url=sentinel_url)


def read_json(args):
    """Emit exactly one public response. Exception messages may include private input."""
    query = "plan" if args.command == "update" else args.command
    if query == "diagnose":
        query = "next"
    if query == "plan" and not args.plan:
        return response(query, "PLAN_REQUIRED")
    try:
        if query == "versions":
            return versions(args)
        directory, _ = settings(args)
        record = load(directory)
        if query == "next":
            if args.command == "diagnose":
                return next_step(directory, record, explain=True)
            return next_step(directory, record)
        if query == "status":
            return status(directory, record)
        if query == "logs":
            return history_response(OperationRecordStore(directory).latest_entry())
        plan, obs = update_plan(directory, record, args.tag, display=False)
        return plan_response(plan, obs)
    except RegistrationRequired:
        return response(query, "NOT_REGISTERED")
    except InstallationError:
        return response(query, "INSTALLATION_INVALID")
    except JournalError:
        return response(query, "JOURNAL_INVALID")
    except OperationRecordError:
        return response(query, "REPORT_INVALID")
    except GitHubRateLimit as exc:
        return {**response(query, "GITHUB_RATE_LIMIT"), "github_retry_at": exc.retry_at}
    except ReleaseError:
        return response(query, "RELEASE_UNVERIFIED")
    except ObservationError:
        return response(query, "OBSERVATION_UNAVAILABLE")
    except PlanError as exc:
        return response(query, exc.reason_code)
    except OSError:
        return response(query, "CONTROLLER_IO")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv

    class OperatorParser(argparse.ArgumentParser):
        def error(self, message):
            if argv[:1] == ["agent"]:
                from scripts.operator_next import orientation
                print(query_output(orientation("BAD_ARGUMENTS", ok=False, check="READ_AGENT_HELP"), issue=False))
                self.exit(2)
            if "--issue" in argv:
                self.exit(2, "Invalid draft arguments. Choose one read-only query and check its --help.\n")
            if argv and (argv[:2] == ["autopilot", "maintenance"] or argv[0] in ("advisor", "rebuild", "maintenance", "migrate", "worker", "nodes", "custody", "fleet", "reader", "backup", "diagnose", "rehearse", "watch", "install", "recover-management")):
                self.exit(2, "Invalid operator arguments. Check the command help.\n")
            if argv and argv[0] == "move":
                self.exit(2, "Invalid move arguments. Quote each file path and check solo-vps move --help.\n")
            super().error(message)

    parser = OperatorParser(prog="solo-vps")
    commands = parser.add_subparsers(dest="command", required=True)
    if argv[:2] == ["autopilot", "maintenance"]:
        if not all((ROOT / "scripts" / name).is_file() for name in (
                "operator_delegation.py", "maintenance_permission.py", "maintenance_agent.py",
                "maintenance_arguments.py")):
            print('{"schema":"solo-vps.delegation.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import maintenance_arguments
        return maintenance_arguments.dispatch(parser, commands, argv)
    if argv[:1] == ["agent"]:
        from scripts.operator_next import TOPICS, orient
        start = commands.add_parser("agent", allow_abbrev=False,
                                    description="Offline guide for humans and agents. No authority or live probes.")
        query = start.add_mutually_exclusive_group()
        query.add_argument("--task", choices=list(TOPICS), help="show the responsible operator and task manual")
        query.add_argument("--here", action="store_true", help="identify this role from protected local notes")
        query.add_argument("--result", choices=["-"], help="read one untrusted JSON response from stdin")
        start.add_argument("--json", action="store_true", help="one compact JSON document (default)")
        document = orient(ROOT, parser.parse_args(argv), sys.stdin.buffer)
        print(query_output(document, issue=False))
        return document["exit_code"]
    commands.add_parser("agent", help="start offline, find local guides and interpret a result without credentials")
    if argv[:1] == ["advisor"]:
        if not all((ROOT / "scripts" / p).is_file() for p in (
                "operator_advisor.py", "advisor_schema.py", "advisor_model.py", "advisor_sample.py",
                "node_inventory.py", "existing_common.py")):
            print('{"schema":"solo-vps.advisor.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_advisor
        operator_advisor.parser(commands)
        return operator_advisor.command(parser.parse_args(argv))
    commands.add_parser("advisor", help="compare capacity, price and response times without making changes")
    if argv[:1] == ["rebuild"]:
        if not all((ROOT / p).is_file() for p in ("scripts/operator_rebuild.py", "scripts/rebuild_host.py",
                                                 "scripts/rebuild_restore.py", "templates/portable/runner.py")):
            print('{"schema":"solo-vps.rebuild.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_rebuild
        operator_rebuild.parser(commands)
        return operator_rebuild.command(parser.parse_args(argv))
    commands.add_parser("rebuild", help="capture or recover a guided Portable host (full source checkout only)")
    if argv[:1] == ["maintenance"]:
        if not all((ROOT / p).is_file() for p in ("scripts/operator_maintenance.py", "scripts/maintenance_host.py",
                                                  "scripts/maintenance_arguments.py",
                                                  "scripts/maintenance_packages.py", "scripts/maintenance_source.py")):
            print('{"schema":"solo-vps.maintenance.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import maintenance_arguments
        return maintenance_arguments.dispatch(parser, commands, argv)
    commands.add_parser("maintenance", help="inspect or update one component (full source checkout only)")
    if argv[:1] == ["migrate"]:
        if not (ROOT / "scripts/operator_migrate.py").is_file() or not (ROOT / "templates/portable/runner.py").is_file():
            print('{"schema":"solo-vps.migrate.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_migrate
        operator_migrate.parser(commands)
        return operator_migrate.command(parser.parse_args(argv))
    commands.add_parser("migrate", help="move a portable Coolify service between hosts (full source checkout only)")
    if argv[:1] == ["worker"]:
        if not (ROOT / "ansible/playbooks/worker.yml").is_file() or not (ROOT / "scripts/operator_worker.py").is_file():
            print('{"schema":"solo-vps.worker.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_worker
        operator_worker.parser(commands)
        return operator_worker.command(parser.parse_args(argv))
    commands.add_parser("worker", help="prepare or retire one deployment host (full source checkout only)")
    if argv[:1] == ["nodes"]:
        if not (ROOT / "scripts/operator_nodes.py").is_file():
            print('{"schema":"solo-vps.nodes.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_nodes
        operator_nodes.parser(commands)
        return operator_nodes.command(parser.parse_args(argv))
    commands.add_parser("nodes", help="inventory groups and register prepared Coolify workers (full source checkout only)")
    if argv[:1] in (["custody"], ["fleet"], ["reader"]):
        from scripts.operator_bootstrap import EXISTING_FILES
        if any(not (ROOT / name).is_file() for name in EXISTING_FILES):
            print('{"reason_code":"INCOMPLETE_CONTROLLER","exit_code":2}')
            return 2
    if argv[:1] == ["reader"]:
        from scripts import operator_reader
        operator_reader.parser(commands)
        return operator_reader.command(parser.parse_args(argv))
    commands.add_parser("reader", help="compare or select a status reader for a recovered host")
    if argv[:1] == ["fleet"]:
        from scripts import operator_fleet
        operator_fleet.parser(commands)
        return operator_fleet.command(parser.parse_args(argv))
    commands.add_parser("fleet", help="observe existing infrastructure offline")
    if argv[:1] == ["custody"]:
        try:
            from scripts import operator_custody
        except ImportError:
            print('{"reason_code":"INCOMPLETE_CONTROLLER","exit_code":2}')
            return 2
        operator_custody.parser(commands)
        return operator_custody.command(parser.parse_args(argv))
    commands.add_parser("custody", help="check, seal or restore a recovered control archive")
    auto = commands.add_parser("autopilot", allow_abbrev=False, description="For Ubuntu security packages see solo-vps autopilot maintenance --help",
                               help="owner-signed Mini or maintenance actions")
    auto.add_argument("action", choices=("preview", "plan", "status", "run", "replacement-plan",
                                         "replacement-status", "recover"), default="preview", nargs="?")
    auto.add_argument("--profile", type=Path, required=True)
    auto.add_argument("--permit", type=Path)
    mini = commands.add_parser("mini", allow_abbrev=False, help="plan or operate a protected two-node installation")
    mini.add_argument("action", choices=("preview", "plan", "status", "apply", "resume", "reapprove"))
    mini.add_argument("--profile", type=Path, required=True)
    mini.add_argument("--approve-plan")
    mini.add_argument("--operation")
    setup = commands.add_parser("setup", help="guide a fresh installation from the full VPS checkout")
    setup.add_argument("--check", action="store_true", help="inspect the next step without changes")
    backup = commands.add_parser("backup", help="guide off-site backups, preview by default")
    backup.add_argument("--repository", choices=("new", "existing"))
    backup.add_argument("--schedule", choices=("daily", "manual"))
    backup.add_argument("--postgres", action="store_true", help="include logical dump checks")
    backup.add_argument("--uploads", action="store_true", help="include application file checks")
    backup_mode = backup.add_mutually_exclusive_group()
    backup_mode.add_argument("--json", action="store_true", help="read-only plan")
    backup_mode.add_argument("--run", action="store_true", help="run interactively from the full VPS checkout")
    move = commands.add_parser("move", help="check declared migration inputs offline on the workstation")
    move.add_argument("--init", action="store_true", help="create a private inventory interactively")
    move.add_argument("--inventory", type=Path, help="workstation move.toml file")
    move.add_argument("--kit", type=Path, help="copied recovery kit to verify without extraction")
    move.add_argument("--check-copy", nargs=2, action="append", default=[], metavar=("RESOURCE", "FILE"),
                      help="compare a local dump or volume archive with copy_id, repeat for more files")
    move.add_argument("--brief", action="store_true", help="only counts, first blocker and next step")
    move.add_argument("--plan", action="store_true", help="order the isolated recovery rehearsal")
    installer = commands.add_parser("install", help="install the launcher from a verified CLI release")
    installer.add_argument("--tag", help="exact published release, defaults to latest with --fetch")
    installer.add_argument("--commit", help="optional full commit pin")
    installer.add_argument("--fetch", action="store_true", help="fetch and install the verified launcher only")
    registration = commands.add_parser("register", help="register an existing release and controller state")
    registration.add_argument("--source", required=True, type=Path)
    registration.add_argument("--tag", required=True)
    registration.add_argument("--commit", help="expected full official commit")
    registration.add_argument("--host-public-key", type=Path, help="OpenSSH Ed25519 host public key file")
    registration.add_argument("--confirm-host-key", help="independently verified SHA256 host key fingerprint")
    registration.add_argument("--connect-host", help="literal IP address or DNS name for a pinned connection")
    registration.add_argument("--connect-port", help="SSH port for a pinned connection")
    for key in ("config", "inventory", "playbook", "collections"):
        registration.add_argument("--" + key, type=Path)
    current = commands.add_parser("status", help="check the registered host and pending operations")
    inspect = commands.add_parser("inspect", allow_abbrev=False, help="identify this node from its protected local guide")
    inspect.add_argument("--json", action="store_true", help="report the guide version, paths and role")
    recover = commands.add_parser("recover-management", allow_abbrev=False,
                                  help="rebind a verified Stable installation after a cold move (root checkout)")
    recover.add_argument("--evidence", type=Path, required=True, help="private archived operation-guard directory")
    recover.add_argument("--host", required=True, help="new locally assigned public IPv4 address")
    recover.add_argument("--edge", choices=("direct", "cloudflare-tunnel"), default="direct")
    recover.add_argument("--connector", help="running digest-pinned cloudflared container for Tunnel only")
    action = recover.add_mutually_exclusive_group(required=True)
    action.add_argument("--plan", action="store_true", help="inspect without writing registration or locks")
    action.add_argument("--approve-plan", metavar="PLAN_ID", help="create only the verified management record")
    action.add_argument("--rollback", metavar="ROLLBACK_ID", help="remove only the unchanged recovery record")
    recover.add_argument("--json", action="store_true", help="one read-only response, requires --plan")
    guidance = commands.add_parser("next", help="get one read-only recommendation from status and history")
    explain = commands.add_parser("diagnose", help="explain one blocker with evidence and a safe follow-up")
    explain.add_argument("--json", action="store_true", help="emit one structured explanation")
    explain.add_argument("--brief", action="store_true", help="emit a bounded agent decision as JSON")
    explain.add_argument("--result", choices=["-"], help="read one supported JSON receipt on stdin, no live probe")
    versions_parser = commands.add_parser("versions", help="compare the host, reviewed releases and Coolify upstream")
    versions_parser.add_argument("--channel", choices=("reviewed", "stable"), default="reviewed",
                                 help="stable checks the guided installation locally on the VPS")
    source_mode = versions_parser.add_mutually_exclusive_group()
    source_mode.add_argument("--watch", action="store_true", help="poll three upstreams once against reviewed pins")
    source_mode.add_argument("--from-tag", metavar="TAG", help="compare published releases without contacting a VPS")
    source_mode.add_argument("--offline", action="store_true", help="read only the verified registration, without network")
    history = commands.add_parser("logs", help="read the last completed report (history only)")
    update = commands.add_parser("update", help="plan a reviewed update or opt in to a Coolify Stable patch")
    update.add_argument("--channel", choices=("reviewed", "stable"), default="reviewed",
                        help="opt in to verified upstream patch discovery on this guided VPS")
    mode = update.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="inspect the update without making changes")
    mode.add_argument("--approve-plan", metavar="PLAN_ID", help="confirm the exact plan for the selected channel")
    mode.add_argument("--resume", metavar="PLAN_ID", help="resume a pending Stable patch forward")
    mode.add_argument("--cancel-plan", metavar="PLAN_ID", help="cancel a stopped Stable job before switching")
    mode.add_argument("--prepare", metavar="PLAN_ID", help="stage verified source only, requires --tag")
    mode.add_argument("--progress", action="store_true", help="inspect staged source without a VPS, requires --tag")
    update.add_argument("--tag", help="plan for an exact stable release (default: latest)")
    for command in (setup, move, current, guidance, history, update, versions_parser):
        output = command.add_mutually_exclusive_group()
        suffix = " (requires --plan)" if command is update else ""
        output.add_argument("--json", action="store_true", help="one read-only JSON response"
                            + (" (--plan or --progress)" if command is update else ""))
        output.add_argument("--issue", action="store_true", help="print a read-only Markdown draft without posting" + suffix)
    args = parser.parse_args(argv)
    if args.command in ("mini", "autopilot", "inspect", "status"):
        from scripts.operator_bootstrap import MINI_FILES
        if any(not (ROOT / name).is_file() for name in MINI_FILES):
            if args.command in ("mini", "autopilot") or getattr(args, "json", False):
                print('{"schema":"solo-vps.' + args.command + '.v1","request_ok":false,"exit_code":2,'
                      '"reason_code":"INCOMPLETE_CONTROLLER","next_action":"CHECK_CONTROLLER"}')
            else:
                print("Incomplete launcher. Rerun install --fetch from a verified v1 checkout.", file=sys.stderr)
            return 2
    if args.command == "autopilot":
        from scripts import operator_autopilot
        return operator_autopilot.command(args)
    if args.command == "mini":
        from scripts import operator_mini
        return operator_mini.command(args)
    if args.command == "inspect":
        if (ROOT / "scripts/operator_notes.py").is_file():
            from scripts import operator_notes
            guide = operator_notes.inspect()
        else:
            from scripts import agent_guide
            guide = agent_guide.inspect()
        if args.json:
            print(query_output(guide, issue=False))
        else:
            print(guide["reason_code"], guide.get("role", "unknown"),
                  f"guide v{guide['guide_version']}", guide["guide"], guide["infrastructure"])
        return guide["exit_code"]
    if args.command == "recover-management":
        if ((args.json and not args.plan) or (args.edge == "cloudflare-tunnel") != (args.connector is not None)):
            parser.error("check edge, connector and output options")
        if not (ROOT / "scripts/operator_recovery.py").is_file():
            print('{"schema":"solo-vps.recovery.v1","request_ok":false,"exit_code":2,"reason_code":"FULL_SOURCE"}'
                  if args.json else "Use recover-management from a full, verified root checkout.")
            return 2
        from scripts.operator_recovery import command
        return command(args)
    if args.command in ("versions", "update") and args.channel == "stable":
        if (args.issue or (args.command == "versions" and (args.watch or args.offline or args.from_tag is not None))
                or (args.command == "update" and (args.prepare is not None or args.progress or args.tag is not None
                    or (args.json and not args.plan) or args.approve_plan == "" or args.resume == ""
                    or args.cancel_plan == ""))):
            parser.error("Stable uses the local guided VPS. JSON requires a read-only query.")
        # A launcher fetched by an older installer can lack the extra Stable files.
        try:
            from scripts import operator_stable
        except ImportError:
            if args.json:
                print('{"schema":"solo-vps.stable.v1","channel":"stable","request_ok":false,"exit_code":2,'
                      '"reason_code":"INCOMPLETE_CONTROLLER","next_action":"CHECK_CONTROLLER"}')
            else:
                print("Stable tools unavailable. Use bin/solo-vps from a trusted Stable-aware checkout "
                      "on the guided VPS with python3-yaml installed, or rerun install --fetch from the updated CLI.")
            return 2

        if args.command == "versions":
            args.plan, args.approve_plan, args.resume, args.cancel_plan = True, None, None, None
        return operator_stable.command(args)
    if args.command == "update" and (args.resume is not None or args.cancel_plan is not None):
        parser.error("resume and cancel-plan require --channel stable")
    if args.command == "update" and (args.prepare is not None or args.progress):
        if args.issue or not args.tag or (args.prepare is not None and args.json):
            parser.error("staging needs --tag, JSON is read-only")
        if args.progress:
            doc = staged_progress(args)
            print(query_output(doc, issue=False) if args.json else
                  f"{doc['reason_code']} · {doc['next_action']} · source only, host not checked")
            return doc["exit_code"]
    if args.command == "versions" and args.watch:
        from scripts.operator_versions import watch_report, watch_text

        if args.issue:
            parser.error("watch is advisory only")
        doc = watch_report()
        print(query_output(doc, issue=False) if args.json else watch_text(doc))
        return doc["exit_code"]
    if args.command == "diagnose":
        if args.result:
            from scripts.operator_next import read_receipt
            doc = read_receipt(sys.stdin.buffer)
            print(query_output(doc, issue=False))
            return doc["exit_code"]
        doc = read_json(args)
        if doc["schema"] == "solo-vps.next.v1":
            doc = diagnosis(doc)
        if args.brief:
            doc = agent_brief(doc)
        print(query_output(doc, issue=False) if args.brief or args.json else diagnosis_text(doc))
        return doc["exit_code"]
    if args.command == "backup":
        from scripts.operator_backup import command

        return command(ROOT, args)
    if args.command == "move" and args.plan and (args.init or args.brief or args.issue):
        parser.error("use --plan independently")
    if getattr(args, "issue", False):
        if args.command == "update" and not args.plan:
            parser.error("update --issue requires --plan")
        if args.command == "move" and args.init:
            parser.error("move --issue cannot create an inventory")
    if args.command == "move":
        from scripts.operator_move import move_command

        return move_command(ROOT, args)
    if args.command == "setup":
        from scripts.operator_setup import setup_command

        return setup_command(ROOT, args)
    if args.command == "next" and not (args.json or args.issue):
        document = read_json(args)
        print(next_text(document))
        return document["exit_code"]
    if args.command == "versions" and not (args.json or args.issue):
        from scripts.operator_versions import versions_text

        document = read_json(args)
        print(versions_text(document))
        return document["exit_code"]
    if getattr(args, "json", False) or getattr(args, "issue", False):
        document = read_json(args)
        if args.command == "status" and args.json:
            from scripts.agent_guide import reference
            document["node_guide"] = reference()
        print(query_output(document, issue=args.issue))
        return document["exit_code"]
    if args.command == "status":
        print("Node guide v1 · /etc/solo-vps/AGENTS.md · /etc/solo-vps/INFRA.md")
    try:
        if args.command == "install":
            from scripts.operator_bootstrap import fetch_install, install

            if not args.tag and not args.fetch:
                parser.error("choose a tag or --fetch")
            binary = fetch_install(args.tag, args.commit) if args.fetch else install(ROOT, args.tag, args.commit)
            print("Installed:", binary)
            return 0
        if args.command == "register":
            print("Registered installation:", register(args, verify_release))
            return 0
        directory, _ = settings(args)
        record = load(directory)
        if args.command == "update":
            if args.prepare is not None:
                return prepare_update(directory, args)
            if args.plan:
                update_plan(directory, record, args.tag)
                return 0
            return confirmed_update(directory, args)
        if args.command == "logs":
            print(OperationRecordStore(directory).latest() or "No completed Solo VPS operation report.")
            return 0
        document = status(directory, record)
        print(status_text(document))
        return document["exit_code"]
    except (
        InstallationError,
        JournalError,
        OperationRecordError,
        ReleaseError,
        ObservationError,
        PlanError,
    ) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
    except OSError:
        print(
            "BLOCKED: cannot access operator files; check ownership, permissions and free space",
            file=sys.stderr,
        )
    return 2
