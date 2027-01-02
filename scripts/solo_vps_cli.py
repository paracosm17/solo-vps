"""Controller commands for the registered Solo VPS installation."""

import argparse
import os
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


# Keep help in the same file as the parser. A launcher installed by 1.9
# copies a fixed set of modules and must also work offline with python -IS.
# These translations never enter the machine-readable result or a plan.
def _language():
    code = os.environ.get("SOLO_VPS_LANG", "").strip().lower().replace("_", "-")
    return {"en": "en", "zh-cn": "zh", "zh": "zh"}.get(code, "ru")


def _text(message):
    if message not in _LABELS or _language() == "en":
        return message
    return _LABELS[message][1 if _language() == "zh" else 0]


class OperatorHelp(argparse.HelpFormatter):
    """Keep command names, arguments, flags and identifiers literal."""

    def _get_help_string(self, action):
        return _text(super()._get_help_string(action))

    def _format_text(self, text):
        return super()._format_text(_text(text))

    def start_section(self, heading):
        super().start_section(_text(heading))

    def add_usage(self, usage, actions, groups, prefix=None):
        if prefix is None:
            prefix = {"ru": "Вызов: ", "en": "usage: ", "zh": "用法："}[_language()]
        super().add_usage(usage, actions, groups, prefix)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv

    class OperatorParser(argparse.ArgumentParser):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("formatter_class", OperatorHelp)
            kwargs.setdefault("epilog", _text("A project by smisla.net studio")
                              + " · https://smisla.net/ · SOLO_VPS_LANG=ru|en|zh-CN")
            super().__init__(*args, **kwargs)

        def error(self, message):
            if argv[:1] == ["agent"]:
                from scripts.operator_next import orientation
                print(query_output(orientation("BAD_ARGUMENTS", ok=False, check="READ_AGENT_HELP"), issue=False))
                self.exit(2)
            if "--issue" in argv:
                self.exit(2, _text("Invalid draft arguments. Choose one read-only query and check its --help.") + "\n")
            if argv and (argv[:2] == ["autopilot", "maintenance"] or argv[0] in ("charts", "advisor", "rebuild", "maintenance", "migrate", "worker", "nodes", "custody", "fleet", "reader", "backup", "diagnose", "rehearse", "watch", "install", "recover-management")):
                self.exit(2, _text("Invalid operator arguments. Check the command help.") + "\n")
            if argv and argv[0] == "move":
                self.exit(2, _text("Invalid move arguments. Quote each file path and check solo-vps move --help.") + "\n")
            # argparse may quote untrusted input. Only repeat a message we supplied.
            safe = message if message in _ARGUMENT_ERRORS else "Invalid arguments. See --help."
            self.print_usage(sys.stderr)
            self.exit(2, _text(safe) + "\n")

    parser = OperatorParser(prog="solo-vps")
    commands = parser.add_subparsers(dest="command", required=True)
    if argv[:1] in (["nat-link"], ["mcp"]):
        names = ("nat_link.py",) if argv[0] == "nat-link" else (
            "operator_mcp.py", "mcp_store.py", "mcp_panel.py", "mcp_host.py", "mcp_tools.py", "mcp_providers.py", "regional.py", "regional_handoff.py", "nat_link.py")
        if not all((ROOT / "scripts" / name).is_file() for name in names):
            print('{"schema":"solo-vps.connector.v1","reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        if argv[0] == "nat-link":
            from scripts import nat_link
            return nat_link.main(argv[1:], OperatorParser)
        from scripts import operator_mcp
        return operator_mcp.main(argv[1:], OperatorParser)
    commands.add_parser("mcp", help="connect an agent to Coolify (full source)")
    commands.add_parser("nat-link", help="verify a private link across providers (full source)")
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
    if argv[:1] == ["charts"]:
        from scripts.operator_next import CHART_FILES
        if not all((ROOT / name).is_file() for name in CHART_FILES):
            print('{"schema":"solo-vps.charts.v1","request_ok":false,"reason_code":"FULL_SOURCE","exit_code":2}')
            return 2
        from scripts import operator_charts
        operator_charts.parser(commands)
        return operator_charts.command(parser.parse_args(argv))
    commands.add_parser("charts", help="CPU and RAM charts for the local server and independent sensors (full source)")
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
                                                 "scripts/rebuild_restore.py", "scripts/rebuild_sensor.py",
                                                 "templates/portable/runner.py")):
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
    auto = commands.add_parser("autopilot", allow_abbrev=False, description="For Ubuntu or Debian security packages see solo-vps autopilot maintenance --help",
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
                print(_text(_REPAIR_CLIENT), file=sys.stderr)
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
                print(_text(_STABLE_TOOLS), file=sys.stderr)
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
        print(_text("Node guide v1") + " · /etc/solo-vps/AGENTS.md · /etc/solo-vps/INFRA.md")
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
            print(OperationRecordStore(directory).latest() or _text("No completed Solo VPS operation report."))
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
            _text("BLOCKED: cannot access operator files, check ownership, permissions and free space"),
            file=sys.stderr,
        )
    return 2


# English argparse labels map to Russian and Simplified Chinese strings.
_REPAIR_CLIENT = (
    "Incomplete launcher. From a trusted full v2.4.1 checkout at the same verified commit, run "
    "bin/solo-vps install --fetch --tag v2.4.1 --commit SHA. Replace SHA with the verified full commit ID."
)
_STABLE_TOOLS = (
    "Stable tools unavailable. Use the original trusted checkout on the guided VPS with python3-yaml. "
    "For an incomplete client, reinstall from the full verified v2.4.1 checkout at the same commit."
)
_LABELS = {
    "connect an agent to Coolify (full source)": (
        "подключить агента к Coolify (полный комплект)", "将智能体连接到 Coolify（完整源码）"),
    "verify a private link across providers (full source)": (
        "проверить закрытый канал между провайдерами (полный комплект)", "验证跨服务商私有链路（完整源码）"),
    "CPU and RAM charts for the local server and independent sensors (full source)": (
        "графики CPU и RAM сервера и отдельных датчиков (полные исходники)", "本机和独立采集器的 CPU 与内存图表（需完整源码）"),
    "verify local charts or pair an independent Linux sensor": (
        "проверить местные графики или подключить отдельный датчик Linux", "检查本机图表或配对独立的 Linux 采集器"),
    "compare Coolify CPU and RAM with the local Sentinel export": (
        "сверить CPU и RAM в Coolify с локальной выгрузкой Sentinel", "将 Coolify 的 CPU 和内存读数与本机 Sentinel 导出比对"),
    "generate two private node files and the owner password offline": (
        "создать два закрытых файла узлов и пароль владельца без сети", "离线生成两个节点专用文件和所有者密码"),
    "inspect one host and plan the chart service or outbound sensor": (
        "проверить узел и спланировать установку графиков или датчика", "检查一台主机并规划图表服务或仅出站的采集器"),
    "install the approved chart role on this host": (
        "установить на этом узле согласованную роль мониторинга", "在此主机上安装已批准的监测角色"),
    "check the installed role and recent samples": (
        "проверить установленную роль и свежие точки", "检查已安装的角色及最近的采样"),
    "verify private access, assets and new CPU and RAM pairs as owner": (
        "от имени владельца проверить защиту, файлы и новые пары CPU и RAM", "以所有者身份检查访问控制、页面资源和最新成对的 CPU 与内存数据"),
    "rebuild a separate sensor database from a private chart archive": (
        "восстановить отдельную базу датчика из закрытой копии", "从私有图表副本还原独立的采集器数据库"),
    "private solo-charts directory for this role": (
        "закрытый каталог solo-charts для этой роли", "此角色专用的私有 solo-charts 目录"),
    "owner confirms no matching service, pending job or in-flight request": (
        "владелец подтвердил отсутствие сервиса, задания в очереди и незавершённого запроса",
        "所有者已确认没有匹配的服务、排队任务或执行中的请求"),
    "short lowercase node alias, for example edge": (
        "короткое имя узла строчными буквами, например edge", "节点短名，使用小写字母，例如 edge"),
    "dedicated DNS name for the HTTPS viewer": (
        "отдельное DNS-имя для страницы графиков по HTTPS", "HTTPS 图表页面专用的 DNS 名称"),
    "role of this host": ("роль этого узла", "此主机的角色"),
    "exact plan_id for this host": ("точный plan_id для этого узла", "此主机对应的完整 plan_id"),
    "owner reserves this host and dedicated DNS name for this change": (
        "владелец выделил узел и DNS-имя для этой операции", "所有者为此次变更独占预留主机及专用 DNS 名称"),
    _REPAIR_CLIENT: (
        "Клиент установлен не полностью. В проверенной полной копии v2.4.1 на том же коммите выполните "
        "bin/solo-vps install --fetch --tag v2.4.1 --commit SHA. Вместо SHA подставьте полный проверенный идентификатор коммита.",
        "客户端不完整。请在同一已验证提交的完整 v2.4.1 源码目录中运行 "
        "bin/solo-vps install --fetch --tag v2.4.1 --commit SHA。将 SHA 替换为已核验的完整提交标识。"),
    _STABLE_TOOLS: (
        "Средства Stable недоступны. На VPS мастера используйте исходную доверенную версию и python3-yaml. "
        "Неполный клиент переустановите из полной проверенной копии v2.4.1 на том же коммите.",
        "Stable 工具不可用。请在向导配置的 VPS 上使用原始受信任的源码和 python3-yaml。"
        "若客户端不完整，请从同一提交的完整已核验 v2.4.1 源码重新安装。"),
    "Install python3-yaml for /usr/bin/python3 before retrying.": (
        "Установите python3-yaml для /usr/bin/python3 и повторите команду.", "请为 /usr/bin/python3 安装 python3-yaml 后重试。"),
    "Install python3-yaml on the VPS before starting setup.": (
        "Перед запуском мастера установите на VPS пакет python3-yaml.", "启动安装向导前，请在 VPS 上安装 python3-yaml。"),
    "Local draft. Nothing was posted.": (
        "Локальный черновик. Публикации не было.", "本地草稿，尚未发布。"),
    "Read-only setup preflight requires python3-yaml on the VPS (exit 2).": (
        "Для проверки без изменений нужен python3-yaml на VPS (код 2).", "只读安装预检需要 VPS 上的 python3-yaml（退出码 2）。"),
    "Offline guide for humans and agents. No authority or live probes.": (
        "Автономная справка для людей и агентов. Не запрашивает права и не подключается к серверам.", "为用户和智能体提供离线指引。不会授权或连接服务器。"),
    "show the responsible operator and task manual": (
        "показать, кто отвечает за задачу, и дать ссылку на инструкцию", "查看任务负责方和操作指南链接"),
    "identify this role from protected local notes": (
        "определить роль узла по защищённым локальным памяткам", "从受保护的本机指南识别节点角色"),
    "read one untrusted JSON response from stdin": (
        "прочитать один недоверенный ответ JSON из стандартного ввода", "从标准输入读取一份不受信任的 JSON 响应"),
    "one compact JSON document (default)": (
        "выдать один компактный документ JSON (по умолчанию)", "输出单个精简 JSON 文档（默认）"),
    "start offline, find local guides and interpret a result without credentials": (
        "найти памятки и разобрать ответ локально без учётных данных", "离线查找指南并解读结果，无需凭据"),
    "compare capacity, price and response times without making changes": (
        "сравнить ресурсы, цены и время ответа без изменений", "比较资源、价格和响应时间，不做更改"),
    "capture or recover a guided Portable host (full source checkout only)": (
        "из полной копии исходников создать резервную копию узла Portable или восстановить узел", "在完整源码目录中备份或恢复通过向导配置的 Portable 主机"),
    "inspect or update one component (full source checkout only)": (
        "проверить или обновить один компонент из полной копии исходников", "在完整源码目录中检查或更新一个组件"),
    "move a portable Coolify service between hosts (full source checkout only)": (
        "перенести сервис Coolify между серверами (нужны полные исходники)", "在完整源码目录中迁移兼容的 Coolify 服务"),
    "prepare or retire one deployment host (full source checkout only)": (
        "подготовить или вывести из эксплуатации сервер приложений (нужны полные исходники)", "在完整源码目录中配置或停用部署主机"),
    "inventory groups and register prepared Coolify workers (full source checkout only)": (
        "проверить группы и добавить готовые узлы в Coolify (нужны полные исходники)", "在完整源码目录中查看分组并注册就绪的 Coolify 工作节点"),
    "compare or select a status reader for a recovered host": (
        "сравнить или выбрать версию для чтения состояния восстановленного узла", "为恢复后的主机比较或选择状态读取版本"),
    "observe existing infrastructure offline": (
        "проверить сведения о существующей инфраструктуре офлайн", "离线查看现有基础设施的信息"),
    "check, seal or restore a recovered control archive": (
        "проверить, зашифровать или восстановить архив управления", "检查、加密或还原管理记录归档"),
    "For Ubuntu or Debian security packages see solo-vps autopilot maintenance --help": (
        "Обновления безопасности Ubuntu и Debian описаны в solo-vps autopilot maintenance --help", "Ubuntu 和 Debian 安全更新请参阅 solo-vps autopilot maintenance --help"),
    "owner-signed Mini or maintenance actions": (
        "выполнить подписанное владельцем действие Mini или обслуживания", "执行所有者签名的 Mini 或维护操作"),
    "plan or operate a protected two-node installation": (
        "проверить план или управлять защищённой парой серверов", "为受保护的双节点部署制定计划或执行操作"),
    "guide a fresh installation from the full VPS checkout": (
        "настроить новый VPS из полной копии исходников на нём", "在新 VPS 上从完整源码运行安装向导"),
    "inspect the next step without changes": (
        "проверить следующий шаг без изменений", "查看下一步，不做更改"),
    "guide off-site backups, preview by default": (
        "настроить внешние копии, по умолчанию только показать план", "配置异地备份，默认只预览计划"),
    "include logical dump checks": (
        "проверить логические дампы", "检查逻辑转储"),
    "include application file checks": (
        "проверить файлы приложений", "检查应用文件"),
    "read-only plan": (
        "прочитать план без изменений", "只读预览计划"),
    "run interactively from the full VPS checkout": (
        "запустить мастер из полной копии исходников на VPS", "在 VPS 上从完整源码启动交互式向导"),
    "check declared migration inputs offline on the workstation": (
        "проверить данные для переезда офлайн на рабочем компьютере", "在工作站离线核对迁移输入"),
    "create a private inventory interactively": (
        "создать закрытую опись в диалоге", "交互式创建私有清单"),
    "workstation move.toml file": (
        "путь к move.toml на рабочем компьютере", "工作站上的 move.toml 文件"),
    "copied recovery kit to verify without extraction": (
        "проверить копию комплекта восстановления без распаковки", "检查复制的恢复包，不解压"),
    "compare a local dump or volume archive with copy_id, repeat for more files": (
        "сопоставить дамп или архив тома с copy_id, ключ можно повторить для других файлов", "将本地转储或卷归档与 copy_id 比对，可重复指定多个文件"),
    "only counts, first blocker and next step": (
        "показать счётчики, первую проблему и следующий шаг", "仅显示计数、首个阻碍和下一步"),
    "order the isolated recovery rehearsal": (
        "вывести порядок действий для изолированной репетиции восстановления", "列出隔离恢复演练的步骤"),
    "install the launcher from a verified CLI release": (
        "установить команду из проверенного выпуска CLI", "从已验证的 CLI 版本安装启动器"),
    "exact published release, defaults to latest with --fetch": (
        "указать опубликованный тег, с --fetch по умолчанию берётся последний выпуск", "指定已发布的标签，使用 --fetch 时默认为最新版本"),
    "optional full commit pin": (
        "при желании зафиксировать полный идентификатор коммита", "可选的完整提交标识"),
    "fetch and install the verified launcher only": (
        "скачать и установить только проверенный клиент", "仅下载和安装已验证的启动器"),
    "register an existing release and controller state": (
        "зарегистрировать существующую версию и состояние контроллера", "注册已有版本及控制器状态"),
    "expected full official commit": (
        "полный идентификатор ожидаемого официального коммита", "预期的完整官方提交标识"),
    "OpenSSH Ed25519 host public key file": (
        "файл открытого ключа узла OpenSSH Ed25519", "OpenSSH Ed25519 主机公钥文件"),
    "independently verified SHA256 host key fingerprint": (
        "отпечаток SHA256 ключа узла, проверенный независимым способом", "经独立核实的主机密钥 SHA256 指纹"),
    "literal IP address or DNS name for a pinned connection": (
        "IP-адрес или DNS-имя для соединения с проверкой ключа", "使用固定主机密钥连接的 IP 地址或 DNS 名称"),
    "SSH port for a pinned connection": (
        "порт SSH для соединения с проверкой ключа", "使用固定主机密钥连接的 SSH 端口"),
    "check the registered host and pending operations": (
        "проверить зарегистрированный узел и незавершённые операции", "检查已注册的主机和未完成的操作"),
    "identify this node from its protected local guide": (
        "определить роль узла по его защищённой памятке", "根据本机受保护的指南识别节点角色"),
    "report the guide version, paths and role": (
        "вывести версию памятки, пути и роль узла", "显示指南版本、路径和节点角色"),
    "rebind a verified Stable installation after a cold move (root checkout)": (
        "вернуть управление Stable после холодного переезда (из копии исходников root)", "冷迁移后，从 root 的源码目录重新绑定已验证的 Stable 安装"),
    "private archived operation-guard directory": (
        "закрытый каталог operation-guard из архива", "已归档的私有 operation-guard 目录"),
    "new locally assigned public IPv4 address": (
        "новый публичный IPv4, назначенный этому узлу", "分配给本机的新公网 IPv4 地址"),
    "running digest-pinned cloudflared container for Tunnel only": (
        "только для Tunnel, работающий контейнер cloudflared с закреплённым дайджестом", "仅用于 Tunnel，指定按摘要固定的运行中 cloudflared 容器"),
    "inspect without writing registration or locks": (
        "проверить без записи регистрации или блокировок", "只检查，不写入注册记录或锁"),
    "create only the verified management record": (
        "создать только проверенную запись управления", "仅创建已验证的管理记录"),
    "remove only the unchanged recovery record": (
        "удалить только неизменённую запись восстановления", "仅移除未经修改的恢复记录"),
    "one read-only response, requires --plan": (
        "вывести один ответ без изменений, требуется --plan", "仅输出一份只读响应，须同时使用 --plan"),
    "get one read-only recommendation from status and history": (
        "получить одну рекомендацию по статусу и истории без изменений", "根据状态和历史记录获取一条只读建议"),
    "explain one blocker with evidence and a safe follow-up": (
        "разобрать одну проблему, показать подтверждения и безопасный следующий шаг", "解释一个阻碍，列出依据及安全的下一步"),
    "emit one structured explanation": (
        "вывести одно структурированное объяснение", "输出一份结构化说明"),
    "emit a bounded agent decision as JSON": (
        "выдать краткое решение для агента в JSON", "输出供智能体使用的精简 JSON 决策"),
    "read one supported JSON receipt on stdin, no live probe": (
        "прочитать одну совместимую квитанцию JSON со стандартного ввода без подключения к узлу", "从标准输入读取一份受支持的 JSON 回执，不连接主机"),
    "compare the host, reviewed releases and Coolify upstream": (
        "сравнить версии узла, проверенных выпусков и Coolify", "比较主机版本、已审核版本和 Coolify 上游版本"),
    "stable checks the guided installation locally on the VPS": (
        "stable проверяет установку мастера на самом VPS", "stable 在 VPS 本机检查通过向导完成的安装"),
    "poll three upstreams once against reviewed pins": (
        "один раз сверить три источника с проверенными версиями", "一次性比对三个上游来源与审核版本"),
    "compare published releases without contacting a VPS": (
        "сравнить опубликованные версии без подключения к VPS", "比较已发布的版本，不连接 VPS"),
    "read only the verified registration, without network": (
        "прочитать только проверенную регистрацию без сети", "离线读取已验证的注册记录"),
    "read the last completed report (history only)": (
        "прочитать последний завершённый отчёт из истории", "从历史记录读取最近一份已完成的报告"),
    "plan a reviewed update or opt in to a Coolify Stable patch": (
        "составить план проверенного обновления или выбрать патч Coolify Stable", "规划已审核的更新或选择 Coolify Stable 补丁"),
    "opt in to verified upstream patch discovery on this guided VPS": (
        "проверить доступность патчей разработчика на узле, настроенном мастером", "在通过向导安装的 VPS 上查询并校验上游补丁"),
    "inspect the update without making changes": (
        "проверить обновление без изменений", "检查更新，不做更改"),
    "confirm the exact plan for the selected channel": (
        "подтвердить точный план выбранного канала", "确认所选渠道的确切计划"),
    "resume a pending Stable patch forward": (
        "продолжить установку начатого патча Stable", "继续完成尚未结束的 Stable 补丁安装"),
    "cancel a stopped Stable job before switching": (
        "отменить остановленное задание Stable до переключения", "切换前取消已暂停的 Stable 任务"),
    "stage verified source only, requires --tag": (
        "подготовить только проверенные исходники, требуется --tag", "仅暂存已验证的源码，须指定 --tag"),
    "inspect staged source without a VPS, requires --tag": (
        "проверить подготовленные исходники без обращения к VPS, требуется --tag", "检查暂存的源码，不访问 VPS，须指定 --tag"),
    "plan for an exact stable release (default: latest)": (
        "указать точную стабильную версию для плана, по умолчанию последнюю", "指定用于计划的稳定版本，默认为最新版本"),
    "one read-only JSON response": (
        "вывести один ответ JSON без изменений", "仅输出一份只读 JSON 响应"),
    "print a read-only Markdown draft without posting": (
        "напечатать черновик Markdown без отправки", "仅打印 Markdown 草稿，不发布"),
    "compare measured application destinations without moving them": (
        "сравнить варианты размещения по замерам без переноса приложения", "根据实测数据比较应用部署位置，不执行迁移"),
    "results use JSON by default, argument errors go to stderr": (
        "результат по умолчанию в JSON, ошибки параметров в stderr", "默认以 JSON 输出结果，参数错误写入 stderr"),
    "private registry.json": (
        "закрытый файл registry.json", "私有 registry.json 文件"),
    "round from the trusted preparation": (
        "идентификатор проверенного этапа подготовки", "受信任的准备步骤生成的轮次标识"),
    "existing absolute data directory, repeat for other workload paths": (
        "абсолютный путь к каталогу данных, можно указать несколько раз", "现有数据目录的绝对路径，可重复指定"),
    "owner confirms all storage for this estimate is on this one filesystem": (
        "владелец подтвердил, что все учитываемые данные находятся на одной файловой системе", "所有者确认估算涉及的全部存储均在同一文件系统"),
    "5 to 120 seconds, one reading per second": (
        "от 5 до 120 секунд, один замер в секунду", "5 至 120 秒，每秒采样一次"),
    "dedicated private solo-advisor directory": (
        "отдельный закрытый каталог solo-advisor", "独立的私有 solo-advisor 目录"),
    "move one portable service with a dedicated database and files": (
        "перенести один совместимый сервис с его базой данных и файлами", "迁移一项兼容服务及其专用数据库和文件"),
    "on one host, prepare a new local service directory": (
        "подготовить каталог нового сервиса на одном узле", "在单台主机上准备新服务目录"),
    "private solo-migration directory": (
        "закрытый каталог solo-migration", "私有 solo-migration 目录"),
    "real SSH on loopback ports for disposable guests": (
        "подключаться к тестовым ВМ по SSH через локальные порты", "通过本机回环端口实际连接临时虚拟机的 SSH 服务"),
    "other deployments, jobs and routes have been paused": (
        "другие выкладки, задания и маршруты приостановлены", "其他部署、任务和路由均已暂停"),
    "an independent copy has been restored and checked": (
        "независимая копия восстановлена и проверена", "已恢复并检查一份独立备份"),
    "inspect software or review one compatible action on a guided host": (
        "проверить ПО или рассмотреть одно совместимое действие на узле, настроенном мастером", "检查软件或核对向导管理主机上的一项兼容操作"),
    "verified sibling checkout for solo": (
        "проверенная соседняя копия исходников для solo", "用于 solo 的已验证同级源码目录"),
    "exact published tag for solo": (
        "точный опубликованный тег для solo", "用于 solo 的确切发布标签"),
    "other writers are paused": (
        "остальные операции записи приостановлены", "其他写入操作均已暂停"),
    "a separate recovery copy has been restored and checked": (
        "отдельная копия для восстановления развёрнута и проверена", "已用独立备份完成恢复检查"),
    "always returns one JSON document": (
        "всегда выводить один документ JSON", "始终输出单个 JSON 文档"),
    "one signed Ubuntu or Debian security plan": (
        "один подписанный план обновлений безопасности Ubuntu или Debian", "一份已签名的 Ubuntu 或 Debian 安全更新计划"),
    "dedicated unprivileged local user": (
        "отдельный локальный пользователь без привилегий", "独立的本机非特权用户"),
    "seconds, maximum 900": (
        "время действия в секундах, максимум 900", "有效期以秒计，最多 900 秒"),
    "operation in the reviewed request": (
        "операция из проверенного запроса", "已审核请求中的操作"),
    "read only an OpenSSH detached signature": (
        "прочитать только отделённую подпись OpenSSH", "仅读取独立的 OpenSSH 签名"),
    "always one JSON document": (
        "всегда один документ JSON", "始终输出单个 JSON 文档"),
    "prepare, verify or retire a dedicated deployment worker": (
        "подготовить, проверить или вывести из работы выделенный сервер приложений", "准备、检查或停用专用部署主机"),
    "pinned SSH to one guest": (
        "проверить один узел по SSH с закреплённым ключом", "通过固定主机密钥的 SSH 连接检查一台虚拟机"),
    "private solo-worker directory": (
        "закрытый каталог solo-worker", "私有 solo-worker 目录"),
    "require loopback forwarding to an isolated live guest": (
        "использовать только проброс с локального адреса на изолированную работающую ВМ", "仅通过回环端口转发连接隔离的运行中虚拟机"),
    "only this operator may change the host": (
        "только этот оператор может менять узел", "仅此操作者可修改主机"),
    "I verified independent recovery access": (
        "я проверил независимый доступ для восстановления", "我已验证独立的恢复入口"),
    "I verified a separate human ops login and sudo with the approved key": (
        "я проверил отдельный вход оператора под ops с одобренным ключом и работу sudo", "我已验证运维人员可用批准的密钥独立登录 ops 并使用 sudo"),
    "deployments and other Coolify jobs are paused": (
        "выкладки и другие задания Coolify приостановлены", "部署和其他 Coolify 任务均已暂停"),
    "I restored a verified backup, drained jobs and removed the panel server and key": (
        "я восстановил и проверил копию, завершил задания, убрал сервер и ключ из панели", "我已恢复并验证备份、排空任务并从面板移除服务器及密钥"),
    "inventory clusters and register prepared Coolify workers": (
        "проверить состав кластеров и зарегистрировать подготовленные узлы Coolify", "查看集群清单并注册准备好的 Coolify 工作节点"),
    "offline synthetic inventory": (
        "пример реестра с вымышленными данными без подключения к сети", "离线查看模拟清单"),
    "offline owner inventory": (
        "реестр владельца без подключения к сети", "离线查看所有者清单"),
    "exclusive private solo-nodes directory": (
        "отдельный закрытый каталог solo-nodes", "独立的私有 solo-nodes 目录"),
    "include a private placement view for this observation round": (
        "добавить закрытые сведения о размещении для этого раунда наблюдения", "为本轮观测附加私有部署信息"),
    "prepared worker alias": (
        "имя подготовленного сервера приложений в реестре", "准备好的工作节点别名"),
    "request Coolify validation via root SSH on the new dedicated worker": (
        "попросить Coolify проверить новый выделенный узел по SSH от root", "请求 Coolify 通过 root SSH 验证新专用工作节点"),
    "owner confirms other writers paused and external API blocked": (
        "владелец подтвердил остановку других операций записи и блокировку внешнего API", "所有者确认其他写入已暂停且外部 API 已被阻断"),
    "owner proved prior request terminated without a server or queued work": (
        "владелец подтвердил завершение прежнего запроса без создания сервера и заданий в очереди", "所有者已证实先前的请求结束，未创建服务器或排队任务"),
    "back up or recover a declared guided host (full source)": (
        "создать копию указанного узла или восстановить его из полной версии инструмента", "在完整源码目录中备份或恢复指定的向导主机"),
    "private solo-rebuild workspace": (
        "закрытый рабочий каталог solo-rebuild", "私有 solo-rebuild 工作目录"),
    "real SSH through a private loopback forward": (
        "реальное подключение по SSH через закрытый локальный проброс", "通过私有回环转发实际连接 SSH"),
    "expected digest from separately trusted records": (
        "ожидаемая контрольная сумма из отдельно проверенной записи", "独立核实的记录中的预期摘要"),
    "off-host age identity, never sent": (
        "ключ age хранится вне узла и не передаётся", "age 身份密钥留在主机外，不会发送"),
    "other writers and jobs have been paused": (
        "другие операции записи и задания приостановлены", "其他写入和任务均已暂停"),
    "independent recovery console tested": (
        "независимая консоль восстановления проверена", "已验证独立恢复控制台"),
    "the old host cannot serve or write, including on restart": (
        "старый узел не сможет обслуживать запросы и писать данные даже после перезапуска", "原主机即使重启也无法提供服务或写入数据"),
    "always prints one redacted JSON document": (
        "всегда выводить один документ JSON без конфиденциальных данных", "始终输出一份已脱敏的 JSON 文档"),
    "check, encrypt or restore staged controller records": (
        "проверить, зашифровать или восстановить подготовленные записи контроллера", "检查、加密或还原暂存的控制器记录"),
    "on-host root, full source checkout only": (
        "только от root на узле из полной копии исходников", "仅限在主机上以 root 从完整源码运行"),
    "compare pinned loopback status readers as admin": (
        "сравнить версии чтения состояния по локальному соединению с закреплённым ключом от администратора", "以管理员身份通过固定密钥的回环连接比对状态读取版本"),
    "trusted full commit of this controller checkout": (
        "полный проверенный идентификатор коммита этой копии контроллера", "此控制器源码的受信任完整提交标识"),
    "require simulated exports, still probes the host via SSH": (
        "использовать имитацию отчётов, опрос узла по SSH остаётся реальным", "仅接受模拟导出，仍会通过 SSH 实际查询主机"),
    "offline evidence for externally owned hosts": (
        "проверить данные узлов с внешним управлением офлайн", "离线核对外部管理主机的记录"),
    "write synthetic owner inputs in an empty solo-inputs directory": (
        "записать пример входных данных владельца в пустой каталог solo-inputs", "将模拟的所有者输入写入空的 solo-inputs 目录"),
    "simulate a private placement comparison": (
        "сравнить варианты размещения на вымышленных данных", "使用模拟数据比较私有部署方案"),
    "make an incomplete request from a private node registry": (
        "создать заготовку запроса по закрытому реестру узлов", "从私有节点清单生成待补全的请求"),
    "sample CPU, RAM and the declared application filesystem locally": (
        "измерить локально ресурсы процессора, память и файловую систему приложения", "在本机采样 CPU、内存和指定的应用文件系统"),
    "evaluate one private round without network or writes": (
        "оценить один набор измерений без сети и записи", "离线评估一轮私有观测，不写入数据"),
    "read both services over SSH": (
        "проверить оба сервиса по SSH", "通过 SSH 查看两项服务"),
    "close the source, encrypt and verify the transfer": (
        "закрыть источник, зашифровать и проверить данные переноса", "关闭源端，加密并验证传输数据"),
    "release the old writer permanently and open the private service": (
        "окончательно запретить запись на источнике и открыть сервис в частной сети", "永久解除源端写入权并开放私有服务"),
    "regenerate a missing local encrypted copy from the fenced source": (
        "заново создать отсутствующую локальную зашифрованную копию с изолированного источника", "从隔离的源端重新生成缺失的本地加密副本"),
    "cancel before release and reopen only the source": (
        "до отказа от записи на источнике отменить перенос и открыть только источник", "在解除源端写入权前取消迁移，仅重新开放源端"),
    "read-only checks over SSH": (
        "проверить по SSH без изменений", "通过 SSH 执行只读检查"),
    "apply an approved host play": (
        "применить одобренный сценарий настройки узла", "执行已批准的主机配置"),
    "contact local Coolify and register one worker": (
        "подключиться к локальной панели Coolify и зарегистрировать один узел", "连接本地 Coolify 并注册一个工作节点"),
    "contact local Coolify read-only": (
        "запросить сведения из локальной панели Coolify без изменений", "以只读方式查询本地 Coolify"),
    "check an exact local copy offline": (
        "сверить точную локальную копию офлайн", "离线检查指定的本地副本"),
    "run an approved step over SSH": (
        "выполнить одобренный шаг по SSH", "通过 SSH 执行已批准的步骤"),
    "read a pinned host over SSH": (
        "опросить узел по SSH с проверкой закреплённого ключа", "用固定主机密钥通过 SSH 查询主机"),
    "one read-only JSON response (--plan or --progress)": (
        "вывести ответ JSON без изменений (--plan или --progress)", "输出只读 JSON 响应（--plan 或 --progress）"),
    "print a read-only Markdown draft without posting (requires --plan)": (
        "напечатать черновик Markdown без отправки (требуется --plan)", "仅打印 Markdown 草稿，不发布（需 --plan）"),
    "show this help message and exit": (
        "показать справку и выйти", "显示此帮助并退出"),
    "positional arguments": (
        "команды и параметры", "位置参数"),
    "options": (
        "параметры", "选项"),
    "optional arguments": (
        "необязательные параметры", "可选参数"),
    "Invalid draft arguments. Choose one read-only query and check its --help.": (
        "Проверьте параметры черновика. Выберите один запрос на чтение и откройте его справку с --help.", "草稿参数无效。请选择一个只读查询并查看其 --help。"),
    "Invalid operator arguments. Check the command help.": (
        "Проверьте параметры команды по справке --help.", "操作参数无效。请查看命令的 --help。"),
    "Invalid move arguments. Quote each file path and check solo-vps move --help.": (
        "Проверьте параметры переезда. Заключите каждый путь в кавычки и сверьтесь с solo-vps move --help.", "迁移参数无效。请用引号包住每个路径并查看 solo-vps move --help。"),
    "Node guide v1": (
        "Памятка узла v1", "节点指南 v1"),
    "No completed Solo VPS operation report.": (
        "Отчётов о завершённых операциях Solo VPS пока нет.", "暂无已完成的 Solo VPS 操作报告。"),
    "BLOCKED: cannot access operator files, check ownership, permissions and free space": (
        "BLOCKED. Нет доступа к файлам оператора. Проверьте владельца, права и свободное место.", "BLOCKED。无法访问操作文件。请检查所有者、权限和可用空间。"),
    "check edge, connector and output options": (
        "Проверьте параметры входа, соединителя и формата вывода.", "请检查入口、连接器及输出参数。"),
    "Stable uses the local guided VPS. JSON requires a read-only query.": (
        "Для Stable нужен локальный VPS, настроенный мастером. JSON доступен при чтении.", "Stable 需要在本机使用向导配置的 VPS。JSON 输出仅适用于只读查询。"),
    "resume and cancel-plan require --channel stable": (
        "Для --resume и --cancel-plan укажите --channel stable.", "--resume 和 --cancel-plan 需要 --channel stable。"),
    "staging needs --tag, JSON is read-only": (
        "Для подготовки укажите --tag. JSON доступен при чтении.", "暂存需要 --tag。JSON 仅用于只读查询。"),
    "watch is advisory only": (
        "Режим --watch используется только для рекомендаций.", "--watch 仅提供建议。"),
    "use --plan independently": (
        "Укажите --plan отдельно.", "请单独使用 --plan。"),
    "update --issue requires --plan": (
        "Для update --issue укажите --plan.", "update --issue 需要 --plan。"),
    "move --issue cannot create an inventory": (
        "Команда move --issue не создаёт опись.", "move --issue 无法创建清单。"),
    "choose a tag or --fetch": (
        "Выберите тег или --fetch.", "请选择标签或 --fetch。"),
    "A project by smisla.net studio": (
        "Проект студии смысла.нет", "smisla.net 工作室出品"),
    "Invalid arguments. See --help.": (
        "Проверьте параметры по справке --help.", "参数无效。请查看 --help。"),
}

_ARGUMENT_ERRORS = frozenset({
    "check edge, connector and output options",
    "Stable uses the local guided VPS. JSON requires a read-only query.",
    "resume and cancel-plan require --channel stable",
    "staging needs --tag, JSON is read-only",
    "watch is advisory only",
    "use --plan independently",
    "update --issue requires --plan",
    "move --issue cannot create an inventory",
    "choose a tag or --fetch",
})
