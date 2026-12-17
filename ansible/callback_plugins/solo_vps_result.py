"""Emit only the sanitized observation created by operator-status.yml."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re

from ansible.plugins.callback import CallbackBase


VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
STATES = {"running", "created", "restarting", "paused", "exited", "dead", "unknown"}
HEALTH = {"healthy", "unhealthy", "starting", "none", "unknown"}
WARNINGS = {
    "The Solo VPS managed marker is absent or failed its ownership, mode, type, or size checks.",
    "The Coolify container could not be observed as running with an allowlisted image.",
    "The Traefik container could not be observed as running with an allowlisted image.",
    "The managed marker version and running Coolify image version differ.",
    "A target operation is active or its reservation could not be verified.",
}
OPERATION_STATES = {"empty", "released", "active", "unknown"}


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "stdout"
    CALLBACK_NAME = "solo_vps_result"
    CALLBACK_NEEDS_WHITELIST = False

    def __init__(self):
        super().__init__()
        self.observations = {}
        self.target_operation_states = {}
        self.stable_identities = {}

    def v2_runner_on_ok(self, result):
        if result._task.name == "Read sanitized target operation reservation":
            state = result._result.get("state")
            self.stable_identities[result._host.get_name()] = result._result.get("stable")
            self.target_operation_states[result._host.get_name()] = (
                state if state in OPERATION_STATES else "unknown"
            )
            return
        if result._task.name != "Read and sanitize managed markers and running platform containers":
            return
        try:
            payload = json.loads(result._result.get("stdout", ""))
        except (json.JSONDecodeError, TypeError):
            return
        host = result._host.get_name()
        if not isinstance(payload, dict):
            return
        digest = payload.pop("coolify_digest", None)
        state = self.target_operation_states.get(host, "unknown")
        payload["target_operation"] = {"state": state}
        checks = payload.get("checks")
        if isinstance(checks, dict):
            key = "passed" if state in {"empty", "released"} else "failed"
            checks.setdefault(key, []).append("target_operation_guard")
        warnings = payload.get("warnings")
        if state in {"active", "unknown"} and isinstance(warnings, list):
            warnings.append("A target operation is active or its reservation could not be verified.")
        observation = self._project(payload)
        if observation is not None:
            # Join the two tasks for this host only. No receipt data leaves the callback.
            identity = self.stable_identities.get(host)
            if identity == "pending":
                observation["pending"] = sorted(set(observation["pending"]) | {"coolify_upgrade"})
            elif identity is not None:
                panel = observation["coolify"]
                matched = (
                    isinstance(digest, str) and IMAGE_ID.fullmatch(digest)
                    and panel["version"] and panel["version"] == observation["managed_version"]
                    and panel["image_id"] and identity == {
                        "version": panel["version"], "digest": digest, "image_id": panel["image_id"],
                    }
                )
                observation["stable"] = "verified" if matched else "invalid"
            self.observations[host] = observation

    @staticmethod
    def _project(payload):
        required = {
            "schema_version", "managed", "managed_version", "pending",
            "coolify", "traefik", "checks", "warnings", "target_operation",
        }
        extended = required | {"sentinel", "reboot_required", "architecture"}
        if not isinstance(payload, dict) or set(payload) not in (required, extended) or payload.get("schema_version") != 1:
            return None

        def version(value):
            return value if isinstance(value, str) and VERSION.fullmatch(value) else None

        def image_id(value):
            return value if isinstance(value, str) and IMAGE_ID.fullmatch(value) else None

        def container(value, has_digest):
            fields = {"version", "state", "health", "image_id"}
            if has_digest:
                fields.add("digest")
            if not isinstance(value, dict) or set(value) != fields:
                return None
            state = value["state"]
            health = value["health"]
            if state not in STATES or health not in HEALTH:
                return None
            release = version(value["version"])
            if value["version"] is not None and release is None:
                return None
            identifier = image_id(value["image_id"])
            if value["image_id"] is not None and identifier is None:
                return None
            projected = {
                "version": release,
                "state": state,
                "health": health,
                "image_id": identifier,
            }
            if has_digest:
                digest = value["digest"]
                if digest is not None and (
                    not isinstance(digest, str) or not DIGEST.fullmatch(digest)
                ):
                    return None
                projected["digest"] = digest
            return projected

        managed = payload["managed"]
        managed_version = version(payload["managed_version"])
        if not isinstance(managed, bool) or (payload["managed_version"] is not None and managed_version is None):
            return None
        if managed and managed_version is None:
            return None

        pending = payload["pending"]
        if not isinstance(pending, list) or any(
            item not in {"coolify_install", "coolify_upgrade"} for item in pending
        ):
            return None

        target_operation = payload["target_operation"]
        if (not isinstance(target_operation, dict) or set(target_operation) != {"state"}
                or target_operation["state"] not in OPERATION_STATES):
            return None

        coolify = container(payload["coolify"], False)
        traefik = container(payload["traefik"], True)
        if coolify is None or traefik is None:
            return None
        additional = {}
        if "sentinel" in payload:
            agent = payload["sentinel"]
            reboot = payload["reboot_required"]
            if not isinstance(agent, dict) or "registry" not in agent or (reboot is not None and type(reboot) is not bool):
                return None
            registry = agent["registry"]
            sentinel = container({k: v for k, v in agent.items() if k != "registry"}, False)
            if sentinel is None or registry not in (None, "docker.io", "ghcr.io"):
                return None
            if payload["architecture"] not in ("x86_64", "aarch64", "other"):
                return None
            additional = {"sentinel": {**sentinel, "registry": registry}, "reboot_required": reboot,
                          "architecture": payload["architecture"]}

        checks = payload["checks"]
        fields = {"passed", "failed", "skipped"}
        allowed_checks = {"managed_marker", "coolify_container", "traefik_container", "audit", "target_operation_guard"}
        if not isinstance(checks, dict) or set(checks) != fields:
            return None
        for name in fields:
            values = checks[name]
            if not isinstance(values, list) or any(item not in allowed_checks for item in values):
                return None

        warnings = payload["warnings"]
        if not isinstance(warnings, list) or any(item not in WARNINGS for item in warnings):
            return None
        return {
            "schema_version": 1,
            "observed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "managed": managed,
            "managed_version": managed_version,
            "pending": sorted(set(pending)),
            "target_operation": {"state": target_operation["state"]},
            "coolify": coolify,
            "traefik": traefik,
            **additional,
            "checks": {
                "passed": sorted(set(checks["passed"])),
                "failed": sorted(set(checks["failed"])),
                "skipped": sorted(set(checks["skipped"] + ["audit"])),
            },
            "warnings": warnings,
        }

    def v2_playbook_on_stats(self, stats):
        observation = next(iter(self.observations.values())) if len(self.observations) == 1 else None
        self._display.display("SOLO_VPS_OBSERVATION_JSON=" + json.dumps(observation, separators=(",", ":")))
