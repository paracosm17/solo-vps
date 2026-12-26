"""Publish an entire predeclared external guide, never promote a Mini or single guide."""
import fcntl
import os
from pathlib import Path
import secrets
import stat
import tempfile

from scripts import agent_guide as guide
from scripts.existing_common import digest, encode, publish, require

RELEASE = "v1.1.0"
ROLES = {"edge": "External ingress. Keep Docker and the panel off this host.",
         "origin": "External application node. Keep the only Coolify controller and application databases here."}
OWNER = ".fleet-guide-v1"


def documents(role):
    return {
        "AGENTS.md": b"""# Solo VPS / external network

Read /etc/solo-vps/INFRA.md before acting. This host has an external operator.
Check these files locally with a trusted bin/solo-vps inspect --json.
They grant no authority. A green file check says nothing about runtime health.

Never apply Mini, standalone setup, DNS, proxy, SSH, firewall, backup retention or
database restore from these notes. Stop on conflicting evidence or pending work.
Ask the responsible owner for a fresh export and an approved maintenance window.

https://docs.solo-vps.smisla.net/existing/
https://github.com/paracosm17/solo-vps/tree/v1.1.0
""",
        "INFRA.md": f"""# Solo VPS {RELEASE} / external guide v1

{ROLES[role]}

- Network operator owns DNS, certificates, TCP/SNI ingress, local TLS exceptions,
  the restricted reverse SSH channel and the separate application proxy.
- A separate tunnel reaches the panel and selected endpoints. Preserve its path rules.
- Platform operator owns the recovered Stable installation. Coolify owns workloads.
- Application owners control releases, wildcard tickets and delivery consumers.
- Backup operator owns schedules, off-site copies and independent restore tests.

On the trusted controller use solo-vps fleet status --state DIR --summary FILE.
This checks a supplied snapshot. Use the selected reader for live panel status.
Keep both registrations. Do not reuse the historical state or replay host identity.
For recovery see https://docs.solo-vps.smisla.net/move/
""".encode(),
    }


def files(role):
    docs = documents(role)
    return dict(docs, **{OWNER: encode({k: digest(v) for k, v in docs.items()})})


def match(fd, role):
    expected = files(role)
    return (stat.S_IMODE(os.fstat(fd).st_mode) == 0o755 and set(os.listdir(fd)) == set(expected)
            and all(guide.read(fd, k) == v for k, v in expected.items()))


def inspect():
    result = guide.inspect()
    if result["reason_code"] != "GUIDE_CONFLICT":
        return result
    try:
        with guide.directory(guide.DIRECTORY) as fd:
            for role in ROLES:
                if match(fd, role):
                    return dict(result, reason_code="GUIDE_OK", request_ok=True, exit_code=0,
                                guide_release=RELEASE, role="external-" + role, runtime="UNKNOWN")
    except (guide.Conflict, OSError):
        pass
    return result


def operation(args):
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    folder = guide.DIRECTORY
    role = args.role
    remove = args.action.startswith("guide-remove")
    machine = Path("/etc/machine-id").read_bytes()
    require(len(machine.strip()) == 32, "IDENTITY_UNKNOWN")
    try:
        with guide.directory(folder.parent) as parent:
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            present = os.path.lexists(folder)
            observed = None
            if present:
                with guide.directory(folder) as fd:
                    require(match(fd, role), "GUIDE_CONFLICT")
                    observed = os.fstat(fd).st_ino
            warning = guide.pointer_conflict(args.admin)
            require(not remove or present, "GUIDE_MISSING")
            plan = digest(encode([digest(machine), role, args.admin, remove, observed if remove else None,
                                  warning, digest(files(role)[OWNER])]))
            info = dict(role="external-" + role, **guide.reference(), guide_release=RELEASE,
                        plan_id=plan, changes=int(remove or not present),
                        warnings=["POINTER_CONFLICT"] if warning else [])
            if args.action.endswith("-plan"):
                return dict(info, reason_code="GUIDE_REMOVE_PLAN" if remove else "GUIDE_PLAN")
            require(plan == args.approve_plan, "APPROVAL_MISMATCH")
            if remove:
                retired = folder.parent / (".retired-guide-" + secrets.token_hex(12))
                with guide.directory(folder) as fd:
                    require(match(fd, role) and os.fstat(fd).st_ino == observed, "GUIDE_CONFLICT")
                    publish(folder, retired)
                    os.fsync(parent)
                    require(os.path.samestat(os.fstat(fd), retired.lstat()) and match(fd, role), "GUIDE_CONFLICT")
                    for name in files(role):
                        os.unlink(name, dir_fd=fd)
                    retired.rmdir()
                    os.fsync(parent)
                return dict(info, reason_code="GUIDE_REMOVED")
            if present:
                return dict(info, reason_code="NO_OP")
            with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".fleet-guide-") as tmp:
                with guide.directory(Path(tmp)) as fd:
                    for name, data in files(role).items():
                        guide.create_new(fd, name, data)
                    os.fchmod(fd, 0o755)
                    require(match(fd, role), "GUIDE_CONFLICT")
                    os.fsync(fd)
                publish(Path(tmp), folder)
                os.fsync(parent)
            return dict(info, reason_code="GUIDE_PUBLISHED")
    except (guide.Conflict, OSError):
        require(False, "GUIDE_CONFLICT")


def parser(actions):
    for name in ("guide-plan", "guide-publish", "guide-remove-plan", "guide-remove"):
        mode = actions.add_parser(name, allow_abbrev=False)
        mode.add_argument("--role", choices=tuple(ROLES), required=True)
        mode.add_argument("--admin", required=True)
        if not name.endswith("-plan"):
            mode.add_argument("--approve-plan", required=True)
