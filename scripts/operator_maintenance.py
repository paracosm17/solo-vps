"""A single explicit maintenance decision, with execution owned by each subsystem."""
import os
from pathlib import Path
import re

from scripts.existing_common import HEX, Stop, reply, require
from scripts import operator_stable as stable


def parser(commands):
    task = commands.add_parser("maintenance", allow_abbrev=False,
                               help="inspect software or review one compatible action on a guided host")
    actions = task.add_subparsers(dest="action", required=True)
    for name in ("status", "plan", "apply", "resume", "cancel"):
        step = actions.add_parser(name, allow_abbrev=False)
        if name == "status":
            step.add_argument("component", choices=("host", "solo"), nargs="?", default="host")
        else:
            choices = ("solo", "coolify", "docker", "ubuntu") if name in ("plan", "apply") else (
                "coolify", "docker", "ubuntu")
            step.add_argument("component", choices=choices)
        if name in ("plan", "apply"):
            step.add_argument("--checkout", type=Path, help="verified sibling checkout for solo")
            step.add_argument("--tag", help="exact published tag for solo")
        if name in ("apply", "resume", "cancel"):
            step.add_argument("--approve-plan", required=True)
            step.add_argument("--exclusive", action="store_true", required=True, help="other writers are paused")
            step.add_argument("--restore-tested", action="store_true", required=True,
                              help="a separate recovery copy has been restored and checked")
        step.add_argument("--json", action="store_true", help="always returns one JSON document")


def coolify(args):
    from scripts.maintenance_host import no_move
    require(os.geteuid() == 0, "ON_VPS_ROOT_REQUIRED")
    no_move()
    if args.action == "plan":
        result = stable.safe(stable.preview)
    else:
        key = args.approve_plan
        if args.action == "cancel":
            result = stable.safe(lambda: stable.cancel(key))
        elif args.action == "apply":
            result = stable.safe(stable.preview)
            if result["request_ok"]:
                require(result["reason_code"] == "STABLE_PATCH" and result["plan_id"] == key, "PLAN_CHANGED")
                result = stable.safe(lambda: stable.dispatch(key, False))
        else:
            result = stable.safe(lambda: stable.dispatch(key, True))
    doc = {k: v for k, v in result.items() if k not in ("schema", "request_ok")}
    return dict(doc, component="coolify", live_probe=True,
                changes=int(doc["reason_code"] in ("STABLE_PATCH", "UPDATED")))


def execute(args):
    os.umask(0o077)
    if args.action in ("apply", "resume", "cancel"):
        require(HEX.fullmatch(args.approve_plan) and args.exclusive and args.restore_tested, "CONFIRMATION_REQUIRED")
    if args.component == "solo":
        from scripts.maintenance_source import select
        return select(args)
    require(not getattr(args, "tag", None) and not getattr(args, "checkout", None), "UNEXPECTED_SOURCE")
    if args.component == "coolify":
        return coolify(args)
    from scripts import maintenance_host as host
    if args.action in ("plan", "status"):
        return host.describe(None if args.action == "status" else args.component)
    return host.dispatch(args.action, args.component, args.approve_plan)


def command(args):
    def run():
        try:
            return execute(args)
        except Stop:
            raise
        except stable.GuardBusy:
            raise Stop("OPERATION_ACTIVE") from None
        except stable.GuardError:
            raise Stop("CHECK_INSTALLATION") from None
        except (stable.Blocked, stable.host.setup_host.Stop) as error:
            code = str(error)
            raise Stop(code if re.fullmatch(r"[A-Z][A-Z0-9_]{1,47}", code) else "CHECK_HOST") from None
        except Exception:
            raise Stop("CHECK_MAINTENANCE") from None
    return reply("maintenance", run)
