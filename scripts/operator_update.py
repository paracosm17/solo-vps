"""Compute an update plan from verified source identities and a live host observation."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid

from scripts.coolify_release import release_fingerprint


class PlanError(ValueError):
    def __init__(self, message, reason_code="PLAN_BLOCKED"):
        super().__init__(message)
        self.reason_code = reason_code


def observation_fresh(observed_at, *, now=None):
    """Status and approval use the same five-minute window, including clock skew."""
    try:
        timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        age = ((now or datetime.now(timezone.utc)) - timestamp).total_seconds()
    except (AttributeError, ValueError, TypeError) as exc:
        raise PlanError("invalid observation time", "OBSERVATION_UNAVAILABLE") from exc
    return 0 <= age <= 300


def operation_blocker(pending, observation):
    """A reservation is durable evidence of exclusion, not proof of a live worker."""
    if pending:
        return "PENDING_OPERATION"
    if observation["runtime"]["observation"] != "OBSERVED" and (
        "target_connection" in observation["checks"]["failed"]
    ):
        return "OBSERVATION_UNAVAILABLE"
    reservation = observation.get("target_operation", {}).get("state")
    if reservation == "active":
        return "TARGET_ACTIVE"
    if reservation not in {"empty", "released"}:
        return "RESERVATION_UNKNOWN"
    if observation["pending"]:
        return "PENDING_OPERATION"
    return None


def make_plan(installation, observation, target, manifest, sentinel_url, *, now=None):
    """Return a stateless approval ID. Timestamps and human-readable output are excluded."""
    if (
        target["fingerprint"] != release_fingerprint(manifest)
        or target["coolify_version"] != manifest["version"]
    ):
        raise PlanError("target manifest identity changed", "RELEASE_UNVERIFIED")
    blocker = operation_blocker(installation["pending_operation_id"] is not None, observation)
    if blocker:
        message = {
            "OBSERVATION_UNAVAILABLE": "the target could not be observed",
            "PENDING_OPERATION": "an unfinished operation requires reconciliation",
            "TARGET_ACTIVE": "the target reservation is active",
            "RESERVATION_UNKNOWN": "the target reservation is unknown",
        }[blocker]
        raise PlanError(message, blocker)
    runtime = observation["runtime"]
    if (
        not observation["managed"]
        or runtime["observation"] != "OBSERVED"
        or not runtime["image_id"]
        or observation["checks"]["failed"]
        or set(observation["checks"]["skipped"]) - {"audit"}
    ):
        raise PlanError("a managed, observed host is required", "CHECKS_INCOMPLETE")
    observed = runtime["observed_coolify"]
    if (
        runtime["state"] != "running"
        or runtime["health"] != "healthy"
        or observation["managed_version"] != observed
    ):
        raise PlanError("Coolify health or managed marker does not match the running platform", "COOLIFY_MISMATCH")
    if not observation_fresh(observation["observed_at"], now=now):
        raise PlanError("the host observation is stale", "STALE_OBSERVATION")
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
            f"release requires {expected_proxy['version']} and its reviewed digest; review the proxy separately",
            "PROXY_MISMATCH",
        )
    if proxy["state"] != "running" or proxy["health"] != "healthy" or not proxy["image_id"]:
        raise PlanError("a healthy proxy is required", "PROXY_UNHEALTHY")
    active = installation["release"]
    if active["coolify_version"] != observed:
        raise PlanError("the registered release does not match the observed Coolify version", "COOLIFY_MISMATCH")
    active_version = tuple(map(int, active["tag"].lstrip("v").split(".")))
    target_version = tuple(map(int, target["tag"].lstrip("v").split(".")))
    if target_version < active_version or (
        target_version == active_version and target["commit"] != active["commit"]
    ):
        raise PlanError("source downgrade or a moved release tag", "RELEASE_UNVERIFIED")
    if target["commit"] == active["commit"] and target["fingerprint"] != active["fingerprint"]:
        raise PlanError("registered manifest differs from target", "RELEASE_UNVERIFIED")
    if observed == manifest["version"]:
        action = "NO_OP" if active["commit"] == target["commit"] else "SOURCE_ONLY"
    elif observed == manifest["upgrade_from"]["version"]:
        if not sentinel_url:
            raise PlanError("configure coolify.sentinel_url before planning this platform transition", "SENTINEL_REQUIRED")
        action = "COOLIFY_UPGRADE"
    else:
        raise PlanError("no reviewed direct Coolify transition exists from the observed version", "NO_DIRECT_TRANSITION")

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
