"""Owner controls and a fixed, unprivileged client for a single maintenance mandate."""
import os
import subprocess
import sys

from scripts import maintenance_agent as agent, maintenance_permission as auth, maintenance_host as host
from scripts.existing_common import HEX, decode, digest, encode, reply, require


def parser(commands):
    auto = commands.add_parser("autopilot", allow_abbrev=False)
    modes = auto.add_subparsers(dest="mode", required=True)
    maintenance = modes.add_parser("maintenance", allow_abbrev=False, help="one signed Ubuntu security plan")
    actions = maintenance.add_subparsers(dest="action", required=True)
    for name in ("plan", "request", "authorize", "revoke", "finish-receipt", "status", "run"):
        cmd = actions.add_parser(name, allow_abbrev=False)
        if name == "request":
            cmd.add_argument("--agent", required=True, help="dedicated unprivileged local user")
            cmd.add_argument("--lifetime", type=int, default=900, help="seconds, maximum 900")
            cmd.add_argument("--approve-plan", required=True)
            cmd.add_argument("--exclusive", action="store_true", required=True)
            cmd.add_argument("--restore-tested", action="store_true", required=True)
        if name in ("authorize", "revoke", "finish-receipt"):
            cmd.add_argument("--operation", required=True, help="operation in the reviewed request")
        if name == "authorize":
            cmd.add_argument("--signature-stdin", action="store_true", required=True,
                             help="read only an OpenSSH detached signature")
        cmd.add_argument("--json", action="store_true", help="always one JSON document")


def client(verb):
    require(verb in ("run", "status"), "ACTION_NOT_ALLOWED")
    cmd = ["/usr/bin/sudo", "-n", "--", "/usr/bin/python3", "-IB",
           str(auth.EXECUTOR / "scripts/maintenance_agent.py"), verb]
    result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, env=auth.ENV, cwd="/")
    require(result.returncode in (0, 2) and 0 < len(result.stdout) < 8192, "EXECUTOR_UNAVAILABLE")
    response = decode(result.stdout)
    require(response.pop("schema") == "solo-vps.delegation.v1"
            and response.pop("request_ok") is (result.returncode == 0)
            and response["exit_code"] == result.returncode, "CHECK_EXECUTOR")
    return response


def finish_receipt(operation):
    """A host owner may close accounting after a lost acknowledgement, even on a new boot."""
    auth.privileged()
    with host.locked(True) as (guard_fd, session, _, job, current):
        require(not current and job and job.get("permission") == operation
                and job["state"] == "VERIFIED", "REVIEW_BOTH_RECORDS")
        plan = job["plan"]
        host.confirm_release(guard_fd, session, job)
        with auth.locked() as (fd, row):
            auth.expected(row, operation, plan)
            require(row["phase"] in ("CHECKED", "DONE") and row["installer"] == job["installer"],
                    "REVIEW_BOTH_RECORDS")
            # This authenticates the earlier decision, never a new package operation.
            auth.historical_signature(row)
            if row["phase"] == "DONE":
                return auth.summary(row, "REPEAT")
            result = auth.store(fd, row, dict(row, phase="DONE"))
            return auth.summary(result, "RECEIPT_CLOSED", 1)


def execute(args):
    os.umask(0o077)
    if os.geteuid() != 0:
        return client(args.action)
    require(args.action != "run", "RUN_AS_AGENT")
    if args.action == "plan":
        return host.describe("ubuntu")
    require(auth.ROOT == auth.EXECUTOR, "FIXED_EXECUTOR_REQUIRED")
    if args.action == "status":
        return agent.action(None, "status")
    if args.action == "request":
        require(args.exclusive and args.restore_tested, "CONFIRMATION_REQUIRED")
        with host.locked() as (_, session, active, previous, current):
            require(not current, "MAINTENANCE_PENDING")
            auth.accounted(previous)
            require(args.agent != session["admin"], "AGENT_USER")
            with host.packages.database(False) as (cache, api):
                plan = host.snapshot(session, active, cache, api, "ubuntu")
            require(digest(encode(plan)) == args.approve_plan, "PLAN_CHANGED")
            require(plan["changes"], "NO_SECURITY_CHANGES")
            return auth.prepare(plan, args.agent, args.lifetime)
    require(HEX.fullmatch(args.operation), "PERMIT_MISMATCH")
    if args.action == "authorize":
        require(args.signature_stdin and not sys.stdin.isatty(), "SIGNATURE_REQUIRED")
        return auth.authorize(args.operation, sys.stdin.buffer.read(4097))
    if args.action == "finish-receipt":
        return finish_receipt(args.operation)
    return auth.revoke(args.operation)


def command(args):
    return reply("delegation", lambda: agent.safe(lambda: execute(args)))
