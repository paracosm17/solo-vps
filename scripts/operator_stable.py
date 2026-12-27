"""Opt-in Coolify Stable channel for one guided Ubuntu VPS."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "ansible/module_utils"))
try:
    import solo_vps_stable as reservation
    from solo_vps_guard import GuardBusy, GuardError
finally:
    sys.path.pop(0)

from scripts import stable_host as host
from scripts.stable_release import Blocked, candidate, fingerprint, require

SCHEMA = "solo-vps.stable.v1"
ADVICE = {
    "ON_VPS_ROOT_REQUIRED": "Use sudo with trusted Stable-aware sources on the guided VPS.",
    "REVIEW_INSTALLATION": "Confirm the completed wizard, its private history and the active controller.",
    "RECOVERY_REQUIRED": "Missing guard. After a cold move use recover-management --help from a full checkout.",
    "DEPLOYMENTS_ACTIVE": "Pause new deployments and wait for queued and running jobs.",
    "CHANNEL_MISMATCH": "Check the channel in Coolify Settings → Updates.",
    "AUTOUPDATE_DRIFT": "Check automatic updates in the running container and the managed environment.",
    "COMPONENT_CHANGED": "Inspect Sentinel and Traefik before attempting forward recovery.",
    "RATE_LIMIT": "Retry after the provider limit resets. No alternate release is selected.",
    "PLAN_CHANGED": "Request a new plan and review every change.",
    "RECONCILE_CONTAINER": "Inspect Docker and the checkpoint. Do not recreate the database or delete the marker.",
    "CHECK_OPERATION": "Inspect the Stable plan and check the local operation before retrying.",
    "OPERATION_ACTIVE": "Wait for the current operation. Keep its reservation.",
    "MIGRATIONS_PENDING": "Check database migrations before resuming verification.",
    "CHECKPOINT_INVALID": "Inspect the retained checkpoint and recovery copy. Preserve the transaction.",
    "CANCELLED": "No update was requested.",
    "CANCEL_UNSAFE": "Keep the transaction. Only an unchanged installation before switching can cancel.",
    "INTEGRATION_REVIEW": "This change needs a new Solo VPS integration.",
    "ARTIFACT_REVIEW": "The upstream installation files changed. Wait for compatibility review.",
}
SOURCE_FILES = ("scripts/operator_stable.py", "scripts/stable_release.py", "scripts/stable_host.py",
                "scripts/coolify_upgrade_checkpoint.py", "scripts/inspect_coolify_sentinel.py",
                "scripts/coolify_proxy_policy.py",
                "scripts/inspect_coolify_proxy.py", "scripts/operator_versions.py", "scripts/setup_host.py",
                "ansible/module_utils/solo_vps_stable.py", "ansible/module_utils/solo_vps_guard.py",
                "ansible/module_utils/solo_vps_setup.py", "config/coolify-release.yml",
                "ansible/roles/coolify/templates/docker-compose.solo-vps.yml.j2")


def controller():
    return fingerprint({p: host.setup_host.digest((ROOT / p).read_bytes()) for p in SOURCE_FILES})


def result(code, ok=False, **fields):
    if not ok:
        fields.setdefault("next_action", "REVIEW_OPERATION" if code in (
            "OPERATION_ACTIVE", "CHECK_OPERATION", "RECONCILE_CONTAINER",
            "RESUME_MISMATCH", "TRANSACTION_PENDING", "MIGRATIONS_PENDING") else "REVIEW_STABLE_CHECK")
    return {"schema": SCHEMA, "channel": "stable", "request_ok": ok,
            "exit_code": 0 if ok else 2, "reason_code": code, **fields}


def portable_boundary(target=None):
    """Run under the Stable lease, including the real worker, before any platform effect."""
    if not os.path.lexists("/srv/solo-portable"):
        return
    require((ROOT / "scripts/maintenance_host.py").is_file(), "FULL_SOURCE")
    from scripts.existing_common import Stop
    from scripts.maintenance_host import no_move
    try:
        if no_move() and target is not None:
            # The current portable host handler only knows this Stable version.
            require(target == "4.7.13", "PORTABLE_PROFILE_REVIEW")
    except Stop:
        raise Blocked("CHECK_PORTABLE_STATE") from None


def plan(lease):
    require(not lease.job and not lease.operation, "TRANSACTION_PENDING")
    if lease.active is not None:
        manifest = host.load_release(host.MANIFEST)
        reservation.active_release(lease.active, lease.session, manifest["version"], manifest["artifacts"])
    observed = host.inspect(lease.session, lease.active)
    target = candidate(observed["version"], observed["commit"])
    portable_boundary(target["version"])
    if target["version"] != observed["version"]:
        host.validate_compose(host.image(target["version"], target["digest"]), preview=True)
    return {"origin": observed, "target": target, "session": fingerprint(lease.session),
            "controller": controller(), "previous": fingerprint(lease.active),
            "predecessor": fingerprint(lease.previous)}


def preview():
    path = reservation.setup.PATH
    if not os.path.lexists(path.parent) or (
            path.parent.is_dir() and not path.parent.is_symlink()
            and set(os.listdir(path.parent)) <= {"." + path.name + ".lock"}
            and reservation.guard.read_state(path, 0) == "empty"):
        return result("RECOVERY_REQUIRED", next_action="REVIEW_INSTALLATION")
    with reservation.lease() as lease:
        if lease.job:
            return result("TRANSACTION_PENDING", plan_id=lease.job["id"], phase=lease.job["phase"],
                          next_action="REVIEW_RESUME")
        doc = plan(lease)
    old, target = doc["origin"], doc["target"]
    same = old["version"] == target["version"]
    return result("CURRENT" if same else "STABLE_PATCH", True, installed=old["version"],
                  target=target["version"], migrations=target["migrations"],
                  commit=target.get("commit"), digest=target.get("digest"),
                  traefik=old["components"]["proxy"], sentinel=old["components"]["sentinel"],
                  plan_id=None if same else fingerprint(doc), reviewed=False,
                  next_action="NONE" if same else "REVIEW_STABLE_PATCH")


def check_plan(lease, job):
    session = lease.session
    doc = job["plan"]
    require(job["id"] == fingerprint(doc) and doc["session"] == fingerprint(session)
            and doc["controller"] == controller() and doc["predecessor"] == fingerprint(lease.previous),
            "PLAN_CHANGED")
    if job["phase"] in ("reserved", "pulled", "checkpoint", "switching"):
        require(doc["previous"] == fingerprint(lease.active), "PLAN_CHANGED")


def boundary(lease, job):
    check_plan(lease, job)
    session, doc = lease.session, job["plan"]
    base = host.identify(session)
    require(host.components(session, base) == doc["origin"]["components"], "COMPONENT_CHANGED")


def run_job(lease, key, resume):
    """Only called from inside the matching transient service, under the common lock."""
    session = lease.session
    if resume:
        require(lease.job and lease.job["id"] == key, "RESUME_MISMATCH")
        portable_boundary(lease.job["plan"]["target"]["version"])
        boundary(lease, lease.job)
        lease.reserve(key)
    else:
        doc = plan(lease)
        require(doc["origin"]["version"] != doc["target"]["version"]
                and fingerprint(doc) == key, "PLAN_CHANGED")
        portable_boundary(doc["target"]["version"])
        lease.begin(key, {"id": key, "phase": "reserved", "plan": doc})
    doc = lease.job["plan"]
    target = doc["target"]
    if not resume:
        boundary(lease, lease.job)
    if lease.job["phase"] == "reserved":
        require(host.inspect(session, lease.active) == doc["origin"], "PLAN_CHANGED")
        image_id = host.pull(target)
        require(image_id != doc["origin"]["image_id"], "IMAGE_DRIFT")
        lease.advance("pulled", image_id=image_id)
    if lease.job["phase"] == "pulled":
        require(host.inspect(session, lease.active) == doc["origin"], "PLAN_CHANGED")
        lease.advance("checkpoint", checkpoint=host.prepare_checkpoint())
    require(lease.job["phase"] in ("checkpoint", "switching", "verifying", "verified"), "INVALID_STATE")
    host.verify_checkpoint(lease.job["checkpoint"])
    marker = ("managed_by=solo-vps\nstable_plan=" + key + "\n").encode()
    if lease.job["phase"] == "checkpoint":
        if not os.path.lexists(host.PENDING):
            host.ensure_image(target, lease.job["image_id"])
            require(host.inspect(session, lease.active) == doc["origin"], "PLAN_CHANGED")
            host.atomic(host.PENDING, marker)
        lease.advance("switching")
    if lease.job["phase"] != "verified" or os.path.lexists(host.PENDING):
        require(host.private(host.PENDING, 0) == marker, "TRANSACTION_MISMATCH")
    if lease.job["phase"] == "switching":
        container_id = host.promote(session, doc, lease.job["image_id"])
        lease.advance("verifying", container_id=container_id)
    host.verify(session, doc, lease.job["image_id"], lease.job["container_id"])
    receipt = {"schema": 1, "installation": session["installation_id"], "plan_id": key,
               "version": target["version"], "digest": target["digest"], "commit": target["commit"],
               "image_id": lease.job["image_id"], "checkpoint": lease.job["checkpoint"],
               "artifacts": target["artifacts"]}
    lease.write(reservation.ACTIVE, receipt)
    lease.advance("verified", receipt=receipt)
    if os.path.lexists(host.PENDING):
        require(host.private(host.PENDING, 0) == marker, "TRANSACTION_MISMATCH")
        host.PENDING.unlink()
    fd = os.open(host.DATA, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return result("VERIFIED", True, target=target["version"], plan_id=key,
                  checkpoint=lease.job["checkpoint"])


def scope_empty(unit):
    # --collect removes a finished transient unit. Service exit alone is insufficient.
    state = subprocess.run(["/usr/bin/systemctl", "show", unit, "--property=LoadState", "--value"],
                           capture_output=True, env=host.CLEAN, timeout=15, text=True)
    group = Path("/sys/fs/cgroup/system.slice") / unit
    return (state.returncode in (0, 4) and state.stdout.strip() == "not-found"
            and not os.path.lexists(group) and group.parent.is_dir())


def cancel(key):
    """Release only an untouched pre-switch job after its worker is gone."""
    require(reservation.PLAN.fullmatch(key), "INVALID_PLAN")
    require(scope_empty(reservation.unit(key)), "OPERATION_ACTIVE")
    with reservation.lease(write=True) as lease:
        job = lease.job
        require(job and job["id"] == key and job["phase"] in ("reserved", "pulled", "checkpoint")
                and not os.path.lexists(host.PENDING), "CANCEL_UNSAFE")
        check_plan(lease, job)
        host.check_untouched(lease.session, job["plan"]["origin"])
        require(not os.path.lexists(host.PENDING), "CANCEL_UNSAFE")
        lease.cancel(key, scope_empty)
    return result("PLAN_CANCELLED", True, plan_id=key)


def dispatch(key, resume):
    require(reservation.PLAN.fullmatch(key), "INVALID_PLAN")
    # Reusing the exact unit name prevents adoption while the old cgroup is alive.
    unit = reservation.unit(key)
    require(scope_empty(unit), "OPERATION_ACTIVE")
    process = subprocess.run([
        "/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--unit=" + unit,
        "--property=Type=exec", "--property=ExitType=cgroup", "--property=KillMode=control-group",
        "--property=UMask=0077", "/usr/bin/python3", "-IB", str(ROOT / "scripts/operator_stable.py"),
        "resume" if resume else "apply", key,
    ], env=host.CLEAN, capture_output=True, stdin=subprocess.DEVNULL, text=True)
    require(process.stdout and len(process.stdout) < 2048, "CHECK_OPERATION")
    output = json.loads(process.stdout)
    require(output["schema"] == SCHEMA, "CHECK_OPERATION")
    if process.returncode != 0:
        require(output["exit_code"] == 2, "CHECK_OPERATION")
        return output
    require(output["reason_code"] == "VERIFIED" and output["plan_id"] == key, "CHECK_OPERATION")
    for _ in range(10):
        if scope_empty(unit):
            break
        time.sleep(0.25)
    with reservation.lease(write=True) as lease:
        lease.finish(key, scope_empty)
    return dict(output, reason_code="UPDATED")


def safe(call):
    try:
        return call()
    except (Blocked, host.setup_host.Stop) as exc:
        return result(str(exc))
    except GuardBusy:
        return result("OPERATION_ACTIVE")
    except GuardError:
        return result("REVIEW_INSTALLATION")
    except Exception:
        # Raw subprocess errors, URLs, Compose output and private paths stay on the host.
        return result("CHECK_OPERATION")


def invoke(args):
    require(os.geteuid() == 0, "ON_VPS_ROOT_REQUIRED")
    if args.cancel_plan:
        return cancel(args.cancel_plan)
    if args.resume or args.approve_plan:
        return dispatch(args.resume or args.approve_plan, bool(args.resume))
    doc = preview()
    if not args.plan and not args.json and doc.get("plan_id") and doc["request_ok"]:
        require(sys.stdin.isatty() and sys.stdout.isatty(), "CONFIRMATION_REQUIRED")
        print(summary(doc))
        print("Pause deployments. Confirm your recovery copy. Database migrations may be irreversible.")
        print("The local checkpoint excludes application data. Enter the target version to confirm this plan.")
        require(input("Version > ").strip() == doc["target"], "CANCELLED")
        return dispatch(doc["plan_id"], False)
    return doc


def summary(doc):
    if doc["reason_code"] == "STABLE_PATCH":
        return (f"Coolify Stable {doc['installed']} → {doc['target']} · {doc['migrations']} new migrations\n"
                f"Keep Traefik {doc['traefik']} and Sentinel {doc['sentinel']}. "
                "Upstream patch outside the reviewed release.\n"
                f"https://github.com/coollabsio/coolify/releases/tag/v{doc['target']}\n"
                f"Image {doc['digest']}\nPlan {doc['plan_id']}")
    if doc["reason_code"] == "CURRENT":
        return f"Coolify {doc['installed']} is current on Stable."
    if doc["reason_code"] == "UPDATED":
        return f"Coolify {doc['target']} verified. Local checkpoint {doc['checkpoint']}."
    if doc["reason_code"] == "PLAN_CANCELLED":
        return "Cancelled before switching. Existing checkpoints were retained. Request a fresh plan."
    if doc["reason_code"] == "TRANSACTION_PENDING" and "phase" in doc:
        return f"Pending {doc['phase']}. Review before resuming plan {doc['plan_id']}."
    code = doc["reason_code"]
    return code + " · " + ADVICE.get(code, "Check the installation and run update --channel stable --plan.")


def command(args):
    doc = safe(lambda: invoke(args))
    print(json.dumps(doc, separators=(",", ":")) if args.json else summary(doc))
    return doc["exit_code"]


def worker():
    require(len(sys.argv) == 3 and sys.argv[1] in ("apply", "resume") and os.geteuid() == 0,
            "INVALID_WORKER")
    key = sys.argv[2]
    require(reservation.in_scope(key), "INVALID_SCOPE")
    with reservation.lease(write=True) as lease:
        return run_job(lease, key, sys.argv[1] == "resume")


if __name__ == "__main__":
    output = safe(worker)
    print(json.dumps(output))
    raise SystemExit(output["exit_code"])
