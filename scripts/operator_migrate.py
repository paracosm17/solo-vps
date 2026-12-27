"""A cold transfer between two owner-prepared, privately reachable services."""
import os
from pathlib import Path

from scripts import portable_init
from scripts.existing_common import reply


def parser(commands):
    action = commands.add_parser("migrate", allow_abbrev=False,
                                 help="move one portable service with a dedicated database and files")
    subs = action.add_subparsers(dest="action", required=True)
    for name in ("init-plan", "init"):
        sub = subs.add_parser(name, allow_abbrev=False, help="on one host, prepare a new local service directory")
        sub.add_argument("--mode", choices=("source", "target"), required=True)
        sub.add_argument("--slot", required=True)
        if name == "init":
            sub.add_argument("--approve-plan", required=True)
    for name in ("status", "stage-plan", "stage", "activate-plan", "activate", "return-plan", "return",
                 "archive-plan", "archive"):
        info = {"stage": "close the source, encrypt and verify the transfer",
                "activate": "release the old writer permanently and open the private service",
                "archive": "regenerate a missing local encrypted copy from the fenced source",
                "return": "cancel before release and reopen only the source"}
        write = name in info
        sub = subs.add_parser(name, allow_abbrev=False, help=info.get(name, "read both services over SSH"))
        sub.add_argument("--state", required=True, type=Path, help="private solo-migration directory")
        sub.add_argument("--lab", action="store_true", help="real SSH on loopback ports for disposable guests")
        if write:
            sub.add_argument("--approve-plan", required=True)
            sub.add_argument("--exclusive", required=True, action="store_true",
                             help="other deployments, jobs and routes have been paused")
            if name == "stage":
                sub.add_argument("--restore-tested", required=True, action="store_true",
                                 help="an independent copy has been restored and checked")


def execute(args):
    os.umask(0o077)
    if args.action in ("init", "init-plan"):
        return portable_init.initialize(args)
    from scripts import portable_controller
    return portable_controller.execute(args)


def command(args):
    return reply("migrate", lambda: execute(args))
