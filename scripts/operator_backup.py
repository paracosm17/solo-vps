"""Guide the optional off-site profile. Keep all host operations in their Make targets."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.operator_installation import installation_lock, settings


PREPARE = ("check-backup-policy", "backup-wizard-check", "backup-tooling", "verify-backup-tooling", "backup-readiness",
           "verify-backup-credentials", "backup-runtime", "verify-backup-runtime")
PROVE = ("backup-now", "backup-status", "backup-check", "backup-restore-test")
SCHEDULE = ("backup-schedule-enable", "verify-backup-runtime")
PREREQUISITES = {
    "repository": "Review config.yml and independent storage. Deliver runtime credentials from the workstation.",
    "keys": "Keep the age identity, recovery kit and previous Coolify key separately off the VPS.",
    "control": "Back up the Coolify database separately and test its recovery in isolation.",
    "postgres": "Use Coolify for scheduled logical dumps. Restore a separate database and read back a row.",
    "uploads": "Copy application files independently. Restore an upload in isolation and check its contents.",
}


def plan(repository, schedule, postgres, uploads):
    if repository not in ("new", "existing") or schedule not in ("daily", "manual"):
        raise ValueError("choose repository and schedule")
    connect = "backup-repository-init" if repository == "new" else "backup-repository-adopt"
    steps = [*PREPARE, connect, *PROVE]
    if schedule == "daily":
        steps.extend(SCHEDULE)
    return {
        "schema": "solo-vps.backup.v1", "reason_code": "PLAN_ONLY", "exit_code": 0,
        "request_ok": True, "read_only": True, "recovery_proven": False,
        "repository": repository, "schedule": schedule,
        "owner_checks": ["repository", "keys", "control"] + (["postgres"] if postgres else [])
                        + (["uploads"] if uploads else []),
        "steps": steps, "next_action": "REVIEW_PREREQUISITES",
    }


def describe(doc):
    lines = [f"Off-site restic · {doc['repository']} repository · {doc['schedule']}",
             "Owner checks outside this run"]
    lines.extend("  - " + PREREQUISITES[key] for key in doc["owner_checks"])
    lines.append("On the VPS, after confirmation")
    lines.extend(f"  {i}. {step}" for i, step in enumerate(doc["steps"], 1))
    lines.append("Use backup --run for guarded execution. Keep one operator in charge of setup.")
    lines.append("Active services or enabled timers block setup. Daily enables the timer after a restore test.")
    lines.append("This covers the reviewed filesystem snapshot only. No pruning or application restore.")
    return "\n".join(lines)


def run(root, doc):
    if not (root / "Makefile").is_file() or not (root / "ansible/playbooks/backup-operation.yml").is_file():
        print("Use the reviewed full checkout on the VPS.", file=sys.stderr)
        return 2
    answer = f"{doc['repository']} {doc['schedule']}"
    if input(f"Confirm the VPS, storage, owner checks and writes by typing '{answer}': ").strip() != answer:
        print("Cancelled before the first operation.")
        return 2
    env = {k: v for k, v in os.environ.items() if k not in
           {"MAKEFLAGS", "GNUMAKEFLAGS", "MFLAGS", "MAKEFILES", "MAKEOVERRIDES"}}
    for step in doc["steps"]:
        print(f"Running {step}", flush=True)
        try:
            result = subprocess.run(["/usr/bin/make", "-j1", "BACKUP_WIZARD=1", step], cwd=root, env=env, check=False)
        except (OSError, KeyboardInterrupt):
            result = None
        if result is None or result.returncode:
            print(f"Stopped at {step}. Inspect the actual state before retrying. "
                  "If initialization finished, use existing. No later step was issued.", file=sys.stderr)
            return 2
    print("Filesystem restore test passed. Check database and upload recovery separately.")
    return 0


def command(root: Path, args):
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.json
    try:
        repo, schedule = args.repository, args.schedule
        postgres, uploads = args.postgres, args.uploads
        if interactive:
            repo = repo or input("Independent restic repository [new/existing]: ").strip()
            schedule = schedule or input("Enable daily backups or leave timer untouched [daily/manual]: ").strip()
            if not args.repository or not args.schedule:
                postgres = postgres or input("Include PostgreSQL checks? [Y/n] ").lower().strip() != "n"
                uploads = uploads or input("Include upload checks? [Y/n] ").lower().strip() != "n"
        doc = plan(repo, schedule, postgres, uploads)
        if args.run and not interactive:
            raise ValueError("terminal required")
        print(json.dumps(doc, separators=(",", ":")) if args.json else describe(doc))
        if not args.run:
            return 0
        with installation_lock(settings(None)[0]):
            return run(root, doc)
    except OSError:
        print("Cannot use private controller state. Check permissions and free space.", file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt, ValueError):
        failed = {"schema": "solo-vps.backup.v1", "reason_code": "INPUT_REQUIRED", "request_ok": False,
                  "exit_code": 2, "read_only": True, "next_action": "REVIEW_INPUTS"}
        print(json.dumps(failed) if args.json else
              "Choose --repository new|existing and --schedule daily|manual. Running requires a terminal.")
        return 2
