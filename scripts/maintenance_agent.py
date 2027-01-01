"""The two exact sudo commands for an unprivileged package agent."""
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    path = Path("/opt/solo-vps-agent/scripts/maintenance_agent.py")
    if (os.getuid() != 0 or not sys.flags.isolated or not sys.dont_write_bytecode or Path(__file__) != path
            or len(sys.argv) != 2 or sys.argv[1] not in ("run", "status")):
        raise SystemExit(2)
    caller = os.environ.get("SUDO_UID", "")
    if not re.fullmatch("[1-9][0-9]{0,8}", caller):
        raise SystemExit(2)
    os.environ.clear()
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME="/root", LANG="C")
    os.chdir("/")
    os.umask(0o077)
    with open(os.devnull, "rb") as unused:
        os.dup2(unused.fileno(), 0)
    sys.path.insert(0, str(path.parents[1]))

from scripts import maintenance_permission as auth, maintenance_host as host
from scripts.existing_common import Stop, reply, require


def observed(uid, *, run):
    with auth.locked() as (_, row):
        require(row, "PERMIT_MISSING")
        request = row["request"]
        if uid is not None:
            require(request["uid"] == uid == auth.agent_uid(request["agent"]), "AGENT_USER")
        if row["phase"] in ("READY", "ADMITTED", "CHECKED"):
            if run:
                auth.signed(row, active=row["phase"] == "READY")
                require(auth.BOOT.read_text().strip() == request["boot"], "NEW_BOOT")
            elif row["phase"] == "READY":
                auth.signed(row, active=False)
        return row


def action(uid, verb):
    require(verb in ("run", "status"), "ACTION_NOT_ALLOWED")
    row = observed(uid, run=verb == "run")
    phase = row["phase"]
    if verb == "status":
        return auth.summary(row)
    require(uid is not None, "AGENT_USER")
    if phase == "DONE":
        return auth.summary(row, "REPEAT")
    require(phase in ("READY", "ADMITTED", "CHECKED"), "NOT_AUTHORIZED")
    req = row["request"]
    op, key = req["operation"], req["plan_id"]
    # Never cross a manual operation on an identical plan. The worker checks
    # the association again inside the host lease before touching APT.
    with host.locked(True) as (fd, session, _, job, current):
        if phase == "READY":
            if job and job.get("permission") == op:
                raise Stop("OWNER_CANCEL_REQUIRED")
            require(not current, "MAINTENANCE_PENDING")
        else:
            require(job and job["key"] == key and job.get("permission") == op, "PERMIT_MISMATCH")
            require(job["state"] in ("INSTALLING", "VERIFIED"), "OWNER_REVIEW_REQUIRED")
            if not current:
                # Only finalize a receipt whose last SSH response went missing
                # after successful verification and release of the host lease.
                require(phase == "CHECKED" and job["state"] == "VERIFIED", "CLAIM_LOST")
                host.confirm_release(fd, session, job)
                auth.outcome(job, released=True)
                result = observed(uid, run=False)
                auth.identify(result, op)
                return auth.summary(result, "RECONCILED")
    mode = "apply" if phase == "READY" else "resume"
    outcome = host.dispatch(mode, auth.component(req), key, permit=op)
    result = observed(uid, run=False)
    auth.identify(result, op)
    require(result["phase"] == "DONE" and outcome.get("installer") == result["installer"],
            "CHECK_MAINTENANCE")
    code = outcome["reason_code"] if mode == "apply" else "RECONCILED"
    return dict(auth.summary(result, code, outcome["changes"] if mode == "apply" else 0), live_probe=True,
                next_action=outcome["next_action"] if result["installer"] == "SUCCESS" else "REVIEW_INSTALLER",
                reboot_pending=outcome["reboot_pending"])


def safe(call):
    try:
        return call()
    except Stop:
        raise
    except host.stable.GuardBusy:
        raise Stop("OPERATION_ACTIVE") from None
    except host.stable.GuardError:
        raise Stop("CHECK_INSTALLATION") from None
    except (host.stable.Blocked, host.host.setup_host.Stop) as error:
        code = str(error)
        raise Stop(code if re.fullmatch("[A-Z][A-Z0-9_]{1,47}", code) else "CHECK_HOST") from None
    except Exception:
        raise Stop("CHECK_DELEGATION") from None


if __name__ == "__main__":
    raise SystemExit(reply("delegation", lambda: safe(lambda: action(int(caller), sys.argv[1]))))
