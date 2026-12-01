"""Compute an update plan from verified source identities and a live host observation."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid

from scripts.coolify_release import release_fingerprint


class PlanError(ValueError):
    pass


def make_plan(installation, observation, target, manifest, sentinel_url, *, now=None):
    """Return a stateless approval ID. Timestamps and human-readable output are excluded."""
    if (
        target["fingerprint"] != release_fingerprint(manifest)
        or target["coolify_version"] != manifest["version"]
    ):
        raise PlanError("target manifest identity changed")
    if installation["pending_operation_id"] is not None or observation["pending"]:
        raise PlanError("an unfinished operation requires reconciliation")
    if observation.get("target_operation", {}).get("state") not in {"empty", "released"}:
        raise PlanError("the target reservation is active or unknown")
    runtime = observation["runtime"]
    if (
        not observation["managed"]
        or runtime["observation"] != "OBSERVED"
        or not runtime["image_id"]
        or observation["checks"]["failed"]
        or set(observation["checks"]["skipped"]) - {"audit"}
    ):
        raise PlanError("a managed, observed host is required")
    observed = runtime["observed_coolify"]
    if (
        runtime["state"] != "running"
        or runtime["health"] != "healthy"
        or observation["managed_version"] != observed
    ):
        raise PlanError("Coolify health or managed marker does not match the running platform")
    try:
        timestamp = datetime.fromisoformat(observation["observed_at"].replace("Z", "+00:00"))
        age = ((now or datetime.now(timezone.utc)) - timestamp).total_seconds()
    except (AttributeError, ValueError, TypeError) as exc:
        raise PlanError("invalid observation time") from exc
    if not 0 <= age <= 300:
        raise PlanError("the host observation is stale")
    proxy = runtime["traefik"]
    expected_proxy = manifest["proxy"]
    expected_digest = expected_proxy["image"].partition("@")[2]
    if (
        not expected_digest
        or proxy["digest"] != expected_digest
        or proxy["observed_version"] != expected_proxy["version"]
    ):
        raise PlanError(
            f"proxy mismatch: observed Traefik {proxy['observed_version'] or 'UNKNOWN'}, "
            f"release requires {expected_proxy['version']} and its reviewed digest; review the proxy separately"
        )
    if proxy["state"] != "running" or proxy["health"] != "healthy" or not proxy["image_id"]:
        raise PlanError("a healthy proxy is required")
    active = installation["release"]
    if active["coolify_version"] != observed:
        raise PlanError("the registered release does not match the observed Coolify version")
    active_version = tuple(map(int, active["tag"].lstrip("v").split(".")))
    target_version = tuple(map(int, target["tag"].lstrip("v").split(".")))
    if target_version < active_version or (
        target_version == active_version and target["commit"] != active["commit"]
    ):
        raise PlanError("source downgrade or a moved release tag")
    if target["commit"] == active["commit"] and target["fingerprint"] != active["fingerprint"]:
        raise PlanError("registered manifest differs from target")
    if observed == manifest["version"]:
        action = "NO_OP" if active["commit"] == target["commit"] else "SOURCE_ONLY"
    elif observed == manifest["upgrade_from"]["version"]:
        if not sentinel_url:
            raise PlanError("configure coolify.sentinel_url before planning this platform transition")
        action = "COOLIFY_UPGRADE"
    else:
        raise PlanError("no reviewed direct Coolify transition exists from the observed version")

    inputs = {
        "schema_version": 1,
        "installation": installation["installation_id"],
        "target_binding": installation["target_binding"],
        "active_commit": active["commit"],
        "active_fingerprint": active["fingerprint"],
        "target_commit": target["commit"],
        "target_tag": target["tag"],
        "manifest_sha256": target["manifest_sha256"],
        "fingerprint": target["fingerprint"],
        "from": observed,
        "to": manifest["version"],
        "observed_image_id": runtime["image_id"],
        "proxy": proxy,
        "expected_proxy_digest": expected_digest,
        "action": action,
        "sentinel_url": sentinel_url,
    }
    if "ssh_host_pin" in installation:
        inputs["ssh_host_pin"] = installation["ssh_host_pin"]
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return {
        "action": action,
        "from_version": observed,
        "to_version": manifest["version"],
        "active_commit": active["commit"],
        "target_commit": target["commit"],
        "tag": target["tag"],
        "plan_id": hashlib.sha256(canonical).hexdigest(),
    }


def confirmed_plan_result(plan, observed_at):
    """Describe the supported no-op or the pre-mutation block on an unavailable executor."""
    matched = plan["action"] == "NO_OP"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "schema_version": 1,
        "operation_id": uuid.uuid4().hex,
        "created_at": timestamp,
        "updated_at": timestamp,
        "execution_state": "STOPPED",
        "outcome": "NO_OP" if matched else "BLOCKED",
        "exit_code": 0 if matched else 2,
        "phase": {
            "active": None,
            "last_completed": "plan",
            "stopped_at": None if matched else "target_reservation",
        },
        "source": {"active_commit": plan["active_commit"], "target_commit": plan["target_commit"]},
        "runtime": {
            "expected_coolify": plan["to_version"],
            "observed_coolify": plan["from_version"],
            "observed_at": observed_at,
            "observation": "OBSERVED",
        },
        "changes": {"source": "UNCHANGED", "host": "NONE" if matched else "NOT_STARTED"},
        "checks": {
            "passed": ["source", "plan", "coolify_container"],
            "failed": [] if matched else ["target_reservation"],
            "skipped": ["host_verification", "audit"],
        },
        "next_action": "NONE" if matched else "REVIEW_PLAN",
        "warnings": [],
    }
