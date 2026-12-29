"""Publish an entire predeclared external guide, never promote a Mini or single guide."""
import fcntl
import os
import pwd
import re
from pathlib import Path
import secrets
import stat
import tempfile

from scripts import agent_guide as guide
from scripts.existing_common import digest, encode, publish, require

RELEASE = "v1.1.0"
ROLES = {"edge": "External ingress. Keep Docker and the panel off this host.",
         "origin": "External application node. Keep the only Coolify controller and application databases here."}
OWNER = guide.EXTERNAL_MARKER


def documents(role):
    return {
        "AGENTS.md": b"""# Solo VPS / external network

Read /etc/solo-vps/INFRA.md before acting. This host has an external operator.
Check these files locally with a trusted bin/solo-vps inspect --json.
They grant no authority. A green file check says nothing about runtime health.

Never apply Mini, standalone setup, DNS, proxy, SSH, firewall, backup retention or
database restore from these notes. Stop on conflicting evidence or pending work.
Ask the responsible owner for a fresh export and an approved maintenance window.

https://github.com/smisla-net/solo-vps/blob/v1.1.0/docs/existing.md
https://github.com/smisla-net/solo-vps/tree/v1.1.0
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


# Only the pinned v1.1.0 AGENTS.md text may accompany an older marker.
_PRIOR_EXTERNAL = "7c1e6f32a296943fc6f1555b336bf636a4da0f8d253691746027dd36c581f1a0"


def matched_marker(fd, role):
    docs = documents(role)
    if stat.S_IMODE(os.fstat(fd).st_mode) != 0o755 or set(os.listdir(fd)) != {*docs, OWNER}:
        return None
    actual = {key: guide.read(fd, key) for key in docs}
    if actual["INFRA.md"] != docs["INFRA.md"] or not actual["AGENTS.md"]:
        return None
    if actual != docs and digest(actual["AGENTS.md"]) != _PRIOR_EXTERNAL:
        return None
    marker = encode({k: digest(v) for k, v in actual.items()})
    return marker if guide.read(fd, OWNER) == marker else None


def inspect():
    def external(fd):
        for role in ROLES:
            if matched_marker(fd, role) is not None:
                return "external-" + role, RELEASE
        raise guide.Conflict()

    return guide.inspect(external=external)


def pointers(admin):
    user = pwd.getpwnam(admin)
    require(user.pw_uid != 0 and Path(user.pw_dir) == Path("/home") / admin, "INVALID_ADMIN")
    return {"root": (Path("/root"), 0), "admin": (Path(user.pw_dir), user.pw_uid)}


def pointer_state(home, uid):
    try:
        with guide.directory(home, leaf_uid=uid) as fd:
            data = guide.read(fd, "AGENTS.md")
            if data is None:
                return "MISSING"
            if data == guide.POINTER:
                return "PRESENT"
    except (OSError, guide.Conflict):
        pass
    return "PRESERVED"


def operation(args):
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    folder = guide.DIRECTORY
    role = args.role
    remove = args.action.startswith("guide-remove")
    link = args.action.startswith("guide-link")
    machine = Path("/etc/machine-id").read_bytes()
    require(re.fullmatch(rb"[a-f0-9]{32}\n?", machine) and machine.strip() != b"0"*32, "IDENTITY_UNKNOWN")
    try:
        with guide.directory(folder.parent) as parent:
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            present = os.path.lexists(folder)
            observed = None
            marker = files(role)[OWNER]
            if present:
                with guide.directory(folder) as fd:
                    marker = matched_marker(fd, role)
                    require(marker is not None, "GUIDE_CONFLICT")
                    observed = os.fstat(fd).st_ino
            homes = pointers(args.admin)
            states = {name: pointer_state(*where) for name, where in homes.items()}
            warnings = []
            if "PRESERVED" in states.values():
                warnings.append("POINTER_CONFLICT")
            if "MISSING" in states.values() and not remove:
                warnings.append("POINTER_MISSING")
            if "PRESENT" in states.values() and remove:
                warnings.append("POINTER_WILL_DANGLE")
            require(not (remove or link) or present, "GUIDE_MISSING")
            def token(inode):
                return digest(encode([digest(machine), role, args.admin, remove, link, inode,
                                      states, digest(marker)]))

            plan = token(observed)
            info = dict(role="external-" + role, **guide.reference(), guide_release=RELEASE,
                        plan_id=plan, changes=list(states.values()).count("MISSING") if link else int(remove or not present),
                        pointers=states, warnings=warnings)
            if args.action.endswith("-plan"):
                return dict(info, reason_code="GUIDE_REMOVE_PLAN" if remove else "LINK_PLAN" if link else "GUIDE_PLAN")
            if present and not link and not remove and args.approve_plan == token(None):
                return dict(info, reason_code="NO_OP")
            require(plan == args.approve_plan, "APPROVAL_MISMATCH")
            if link:
                for name, where in homes.items():
                    if states[name] == "MISSING":
                        require(guide.pointer(*where) == "CREATED", "POINTER_CONFLICT")
                        states[name] = "PRESENT"
                if "POINTER_MISSING" in warnings:
                    warnings.remove("POINTER_MISSING")
                return dict(info, reason_code="POINTERS_ADDED" if info["changes"] else "NO_OP")
            if remove:
                retired = folder.parent / (".retired-guide-" + secrets.token_hex(12))
                with guide.directory(folder) as fd:
                    require(matched_marker(fd, role) == marker and os.fstat(fd).st_ino == observed, "GUIDE_CONFLICT")
                    publish(folder, retired)
                    os.fsync(parent)
                    require(os.path.samestat(os.fstat(fd), retired.lstat()) and matched_marker(fd, role) == marker, "GUIDE_CONFLICT")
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
                    require(matched_marker(fd, role) == marker, "GUIDE_CONFLICT")
                    os.fsync(fd)
                publish(Path(tmp), folder)
                os.fsync(parent)
            return dict(info, reason_code="GUIDE_PUBLISHED")
    except (guide.Conflict, OSError):
        require(False, "GUIDE_CONFLICT")


def parser(actions):
    for name in ("guide-plan", "guide-publish", "guide-link-plan", "guide-link", "guide-remove-plan", "guide-remove"):
        mode = actions.add_parser(name, allow_abbrev=False)
        mode.add_argument("--role", choices=tuple(ROLES), required=True)
        mode.add_argument("--admin", required=True)
        if not name.endswith("-plan"):
            mode.add_argument("--approve-plan", required=True)
