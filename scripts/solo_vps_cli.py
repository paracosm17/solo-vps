"""Controller commands for the registered Solo VPS installation."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import tempfile

from scripts.operator_installation import (
    InstallationError,
    installation_lock,
    load,
    owned_path,
    register,
    settings,
    target_settings,
)
from scripts.operation_record import OperationRecordError, OperationRecordStore
from scripts.operator_journal import JournalError, OperationJournal
from scripts.operator_observation import ObservationError, observe, pinned_ssh_args
from scripts.operator_update import PlanError, confirmed_plan_result, make_plan
from scripts.operator_release import ReleaseError, registered_manifest, verify_release

ROOT = Path(__file__).resolve().parents[1]


def observe_registered(record):
    pin = record.get("ssh_host_pin")
    target = target_settings(record, ssh_host_pin=pin)
    if target.binding != record["target_binding"]:
        raise InstallationError("target identity changed; review the registered inventory and config")
    # A separate directory keeps the original inventory's host_vars and group_vars out of Ansible.
    with tempfile.TemporaryDirectory(prefix="solo-vps-inventory-", dir="/tmp") as directory:
        transport = {"ssh_args": pinned_ssh_args(pin, Path(directory))} if pin is not None else {}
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


def status(record):
    release = record["release"]
    try:
        manifest = registered_manifest(owned_path(Path(record["source"]), directory=True), release)
        checkout = "VERIFIED"
    except (ReleaseError, InstallationError):
        manifest = None
        checkout = "UNVERIFIED"
    print(f"Registered source: {release['tag']} {release['commit']} ({checkout})")
    print(f"Expected Coolify: {release['coolify_version']}")
    print("Pending controller operation:", "yes" if record["pending_operation_id"] else "none")
    try:
        result, _ = observe_registered(record)
    except ObservationError:
        print("Observed Coolify: UNKNOWN (controller observation unavailable)")
        return 2
    runtime = result["runtime"]
    known = runtime["observation"] == "OBSERVED"
    observed_at = result["observed_at"] if known else None
    fresh = False
    if observed_at:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        fresh = 0 <= age.total_seconds() <= 300
    print("Observed Coolify:", runtime["observed_coolify"] if known else "UNKNOWN")
    if observed_at:
        print("Observed at:", observed_at, "UTC" if fresh else "STALE")
    print("Managed marker version:", result["managed_version"] or "UNKNOWN")
    print("Pending host operations:", ", ".join(result["pending"]) or ("none" if known else "UNKNOWN"))
    reservation = result.get("target_operation", {}).get("state", "unknown")
    print("Target reservation:", reservation)
    print("Runtime health:", runtime["health"])
    proxy = runtime.get("traefik", {})
    print(
        "Observed Traefik:",
        proxy.get("observed_version") or "UNKNOWN",
        f"({proxy.get('state', 'unknown')}, {proxy.get('health', 'unknown')})",
    )
    drift = known and (
        runtime["observed_coolify"] != release["coolify_version"]
        or result["managed_version"] != runtime["observed_coolify"]
    )
    if drift:
        print("DRIFT: the registered, managed and observed platform versions disagree.")
    if manifest:
        expected = manifest["proxy"]
        print("Expected Traefik:", expected["version"])
        if (
            proxy.get("digest")
            and proxy.get("observed_version")
            and (
                proxy["observed_version"] != expected["version"]
                or proxy["digest"] != expected["image"].partition("@")[2]
            )
        ):
            print("DRIFT: Traefik differs from the version or digest in the registered release.")
            drift = True
    for warning in result["warnings"]:
        print("Warning:", warning)
    checks = result.get("checks", {})
    healthy = (
        fresh
        and known
        and result["managed"]
        and not drift
        and checkout == "VERIFIED"
        and not record["pending_operation_id"]
        and not result["pending"]
        and reservation in {"empty", "released"}
        and not checks.get("failed")
        and not (set(checks.get("skipped", [])) - {"audit"})
        and runtime.get("state") == "running"
        and runtime["health"] == "healthy"
        and runtime.get("image_id")
        and proxy.get("state") == "running"
        and proxy.get("health") == "healthy"
        and proxy.get("observed_version")
        and proxy.get("image_id")
        and proxy.get("digest")
    )
    if not healthy:
        print("Status: BLOCKED (incomplete, pending, unhealthy or conflicting state)")
    return 0 if healthy else 2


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


def update_plan(directory, record, tag):
    from scripts.operator_release import target_release

    if journal_phase(directory, record):
        raise PlanError("a pending controller operation requires reconciliation")
    registered_manifest(owned_path(Path(record["source"]), directory=True), record["release"])
    target, manifest = target_release(tag)
    obs, sentinel_url = observe_registered(record)
    runtime = obs["runtime"]
    proxy = runtime["traefik"]
    print("Observed at:", obs["observed_at"])
    print("Managed Coolify:", obs["managed_version"] or "UNKNOWN")
    print("Running Coolify:", runtime["observed_coolify"] or "UNKNOWN", runtime["health"])
    print("Traefik:", proxy["observed_version"] or "UNKNOWN", proxy["digest"] or "UNKNOWN", proxy["health"])
    plan = make_plan(record, obs, target, manifest, sentinel_url)
    print(f"Action: {plan['action']}")
    print(f"Source: {plan['active_commit']} -> {plan['tag']} ({plan['target_commit']})")
    print(f"Coolify: {plan['from_version']} -> {plan['to_version']}")
    print("Plan ID:", plan["plan_id"])
    return plan, obs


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


def main(argv=None):
    parser = argparse.ArgumentParser(prog="solo-vps")
    commands = parser.add_subparsers(dest="command", required=True)
    installer = commands.add_parser("install", help="install the launcher from a verified CLI release")
    installer.add_argument("--tag", required=True)
    installer.add_argument("--commit", required=True)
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
    commands.add_parser("status", help="observe the registered target")
    commands.add_parser("logs", help="show the last completed Solo VPS report")
    update = commands.add_parser("update", help="plan a reviewed source or platform update")
    mode = update.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="inspect the update without making changes")
    mode.add_argument("--approve-plan", metavar="PLAN_ID", help="confirm an exact reviewed plan")
    update.add_argument("--tag", help="plan for an exact stable release (default: latest)")
    args = parser.parse_args(argv)
    try:
        if args.command == "install":
            from scripts.operator_bootstrap import install

            print("Installed:", install(ROOT, args.tag, args.commit))
            return 0
        if args.command == "register":
            print("Registered installation:", register(args, verify_release))
            return 0
        directory, _ = settings(args)
        record = load(directory)
        if args.command == "update":
            if args.plan:
                update_plan(directory, record, args.tag)
                return 0
            return confirmed_update(directory, args)
        if args.command == "logs":
            print(OperationRecordStore(directory).latest() or "No completed Solo VPS operation report.")
            return 0
        code = status(record)
        phase = journal_phase(directory, record)
        if phase:
            print("Pending recovery phase:", phase)
            return 2
        return code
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
