"""Parse maintenance help before importing host tools, YAML or installer modules."""
import json
from pathlib import Path
import sys


def maintenance_parser(commands):
    task = commands.add_parser("maintenance", allow_abbrev=False,
                               help="inspect software or review one compatible action on a guided host")
    actions = task.add_subparsers(dest="action", required=True)
    for name in ("status", "plan", "apply", "resume", "cancel"):
        step = actions.add_parser(name, allow_abbrev=False)
        if name == "status":
            step.add_argument("component", choices=("host", "solo"), nargs="?", default="host")
        else:
            choices = ("solo", "coolify", "docker", "ubuntu", "debian") if name in ("plan", "apply") else (
                "coolify", "docker", "ubuntu", "debian")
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


def delegation_parser(commands):
    auto = commands.add_parser("autopilot", allow_abbrev=False)
    modes = auto.add_subparsers(dest="mode", required=True)
    maintenance = modes.add_parser("maintenance", allow_abbrev=False, help="one signed Ubuntu or Debian security plan")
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


def dispatch(parser, commands, argv):
    delegated = argv[:2] == ["autopilot", "maintenance"]
    build = delegation_parser if delegated else maintenance_parser
    build(commands)
    args = parser.parse_args(argv)
    try:
        if delegated:
            from scripts.operator_delegation import command
        else:
            from scripts.operator_maintenance import command
    except ModuleNotFoundError as exc:
        if exc.name != "yaml":
            raise
        scope = "delegation" if delegated else "maintenance"
        from scripts.solo_vps_cli import _text
        print(_text("Install python3-yaml for /usr/bin/python3 before retrying."), file=sys.stderr)
        print(json.dumps(dict(schema=f"solo-vps.{scope}.v1", request_ok=False,
                              exit_code=2, reason_code="PREREQUISITES")))
        return 2
    return command(args)
