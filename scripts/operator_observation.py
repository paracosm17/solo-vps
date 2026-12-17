"""Read a sanitized target observation through a dedicated Ansible playbook."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import stat
import tempfile
from typing import Any


CALLBACK_PREFIX = "SOLO_VPS_OBSERVATION_JSON="
VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
IMAGE_ID_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
SAFE_WARNING_MESSAGES = {
    "The Solo VPS managed marker is absent or failed its ownership, mode, type, or size checks.",
    "The Coolify container could not be observed as running with an allowlisted image.",
    "The Traefik container could not be observed as running with an allowlisted image.",
    "The managed marker version and running Coolify image version differ.",
    "A target operation is active or its reservation could not be verified.",
    "Target observation timed out.",
    "Target observation could not be started.",
    "Target state could not be observed. Check controller, SSH access, and target privilege.",
    "Target observation ended before all read-only checks completed.",
}
TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CHECKS = {
    "managed_marker", "coolify_container", "traefik_container", "audit", "target_connection",
    "target_operation_guard",
}
PENDING = {"coolify_install", "coolify_upgrade", "coolify_operation_guard"}
TARGET_OPERATION_STATES = {"empty", "released", "active", "unknown"}
STATES = {"running", "created", "restarting", "paused", "exited", "dead", "unknown"}
HEALTH = {"healthy", "unhealthy", "starting", "none", "unknown"}


class ObservationError(ValueError):
    """Raised when a target observation does not match the private callback contract."""


def pinned_ssh_args(pin: dict, directory: Path) -> str:
    """Build OpenSSH options shared by Ansible's SSH, SCP and SFTP transports."""
    alias = "solo-vps-pinned-target"
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", prefix="known_hosts-", dir=directory, delete=False
    ) as known_hosts:
        known_hosts.write(f"{alias} ssh-ed25519 {pin['key']}\n")
    options = (
        f"HostKeyAlias={alias}",
        f'UserKnownHostsFile="{known_hosts.name}"',
        "GlobalKnownHostsFile=none",
        "KnownHostsCommand=none",
        "StrictHostKeyChecking=yes",
        "HostKeyAlgorithms=ssh-ed25519",
        "VerifyHostKeyDNS=no",
        "CheckHostIP=no",
        "UpdateHostKeys=no",
        "ControlMaster=no",
        "ControlPath=none",
        "ControlPersist=no",
        "ProxyCommand=none",
        "ProxyJump=none",
        "BatchMode=yes",
    )
    arguments = ["-C", "-F", "/dev/null"]
    for option in options:
        arguments.extend(("-o", option))
    return shlex.join(arguments)


def validate_controller_paths(
    executable: Path, collections: Path, *, allow_missing: bool = False
) -> None:
    """Reject controller tools that another local user can replace or redirect."""

    for label, path, final_directory in (
        ("Ansible executable", executable, False),
        ("Ansible collections", collections, True),
    ):
        path = path.expanduser().absolute()
        if ".." in path.parts:
            raise ObservationError(f"operator observation {label} path contains parent traversal")
        final_info = None
        for part in (*reversed(path.parents), path):
            try:
                info = part.lstat()
            except FileNotFoundError:
                if allow_missing:
                    continue
                raise ObservationError(f"operator observation {label} path is unavailable") from None
            if stat.S_ISLNK(info.st_mode) or info.st_uid not in (0, os.geteuid()):
                raise ObservationError(f"operator observation {label} path has unsafe ownership or a symlink")
            sticky_root = part != path and info.st_uid == 0 and info.st_mode & stat.S_ISVTX
            if info.st_mode & 0o022 and not sticky_root:
                raise ObservationError(f"operator observation {label} path is writable by another user")
            if part != path and not stat.S_ISDIR(info.st_mode):
                raise ObservationError(f"operator observation {label} path requires a directory")
            if part == path:
                final_info = info

        if final_info is None:
            if allow_missing:
                continue
            raise ObservationError(f"operator observation {label} path is unavailable")
        if final_directory:
            if not stat.S_ISDIR(final_info.st_mode) or final_info.st_uid != os.geteuid():
                raise ObservationError(f"operator observation {label} must be an owned directory")
        elif (
            not stat.S_ISREG(final_info.st_mode)
            or final_info.st_uid != os.geteuid()
            or not final_info.st_mode & 0o100
        ):
            raise ObservationError(f"operator observation {label} must be an owned executable file")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def unavailable_observation(warning: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "observed_at": _now(),
        "managed": False,
        "managed_version": None,
        "target_operation": {"state": "unknown"},
        "runtime": {
            "expected_coolify": None,
            "observed_coolify": None,
            "observation": "UNKNOWN",
            "state": "unknown",
            "health": "unknown",
            "image_id": None,
            "traefik": {
                "observed_version": None,
                "state": "unknown",
                "health": "unknown",
                "digest": None,
                "image_id": None,
            },
        },
        "pending": [],
        "checks": {
            "passed": [],
            "failed": ["target_connection"],
            "skipped": ["managed_marker", "coolify_container", "traefik_container", "audit"],
        },
        "warnings": [warning],
    }


def _validate_version(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not VERSION_PATTERN.fullmatch(value):
        raise ObservationError(f"invalid {field} in sanitized target observation")
    return value


def _validate_image_id(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not IMAGE_ID_PATTERN.fullmatch(value):
        raise ObservationError("invalid image ID in sanitized target observation")
    return value


def _validate_warning(value: Any) -> str:
    if not isinstance(value, str) or value not in SAFE_WARNING_MESSAGES:
        raise ObservationError("unexpected warning in sanitized target observation")
    return value


def _validate_container(value: Any, label: str, has_digest: bool) -> dict[str, Any]:
    fields = {"version", "state", "health", "image_id"}
    if has_digest:
        fields.add("digest")
    if not isinstance(value, dict) or set(value) != fields:
        raise ObservationError(f"malformed observed {label} container")
    version = _validate_version(value["version"], f"{label} version")
    state = value["state"]
    health = value["health"]
    if not isinstance(state, str) or state not in STATES:
        raise ObservationError(f"invalid {label} runtime state")
    if not isinstance(health, str) or health not in HEALTH:
        raise ObservationError(f"invalid {label} runtime health")
    digest = value.get("digest")
    if digest is not None and (
        not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        raise ObservationError(f"invalid {label} manifest digest")
    return {
        "version": version,
        "state": state,
        "health": health,
        "digest": f"sha256:{digest}" if digest is not None else None,
        "image_id": _validate_image_id(value["image_id"]),
    }


def parse_observation(payload: Any) -> dict[str, Any]:
    """Validate the fixed Ansible callback payload and project public observation fields."""

    required = {
        "schema_version",
        "observed_at",
        "managed",
        "managed_version",
        "target_operation",
        "pending",
        "coolify",
        "traefik",
        "checks",
        "warnings",
    }
    extended = required | {"sentinel", "reboot_required", "architecture"}
    if (not isinstance(payload, dict) or set(payload) not in (required, extended, extended | {"stable"})
            or payload.get("schema_version") != 1):
        raise ObservationError("unsupported or malformed target observation")

    observed_at = payload["observed_at"]
    if not isinstance(observed_at, str) or not TIMESTAMP_PATTERN.fullmatch(observed_at):
        raise ObservationError("invalid observation timestamp")
    try:
        datetime.strptime(observed_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ObservationError("invalid observation timestamp") from exc

    managed = payload["managed"]
    if not isinstance(managed, bool):
        raise ObservationError("invalid managed installation marker state")
    managed_version = _validate_version(payload["managed_version"], "managed version")
    if managed and managed_version is None:
        raise ObservationError("managed marker has no recognized Coolify version")

    target_operation = payload["target_operation"]
    if (
        not isinstance(target_operation, dict)
        or set(target_operation) != {"state"}
        or not isinstance(target_operation["state"], str)
        or target_operation["state"] not in TARGET_OPERATION_STATES
    ):
        raise ObservationError("invalid protected target operation state")

    pending = payload["pending"]
    if not isinstance(pending, list) or any(
        not isinstance(item, str) or item not in PENDING for item in pending
    ):
        raise ObservationError("invalid pending marker state")
    coolify = _validate_container(payload["coolify"], "Coolify", False)
    traefik = _validate_container(payload["traefik"], "Traefik", True)
    additional = {}
    if "sentinel" in payload:
        agent = payload["sentinel"]
        reboot = payload["reboot_required"]
        if not isinstance(agent, dict) or "registry" not in agent or (reboot is not None and type(reboot) is not bool):
            raise ObservationError("malformed Sentinel or reboot observation")
        registry = agent["registry"]
        if registry not in (None, "docker.io", "ghcr.io"):
            raise ObservationError("unexpected Sentinel registry")
        sentinel = _validate_container({k: v for k, v in agent.items() if k != "registry"}, "Sentinel", False)
        if payload["architecture"] not in ("x86_64", "aarch64", "other"):
            raise ObservationError("unexpected target architecture")
        additional = {"sentinel": {**sentinel, "registry": registry}, "reboot_required": reboot,
                      "architecture": payload["architecture"]}
        if "stable" in payload:
            if payload["stable"] not in ("verified", "invalid"):
                raise ObservationError("unexpected Stable observation")
            additional["stable"] = payload["stable"]

    checks = payload["checks"]
    check_fields = {"passed", "failed", "skipped"}
    if not isinstance(checks, dict) or set(checks) != check_fields:
        raise ObservationError("malformed observation check summary")
    for field in check_fields:
        values = checks[field]
        if not isinstance(values, list) or any(
            not isinstance(item, str) or item not in CHECKS for item in values
        ):
            raise ObservationError("invalid observation check list")

    warnings = payload["warnings"]
    if not isinstance(warnings, list):
        raise ObservationError("invalid observation warnings")
    clean_warnings = [_validate_warning(item) for item in warnings]
    check_results = {
        "passed": sorted(set(checks["passed"])),
        "failed": sorted(set(checks["failed"])),
        "skipped": sorted(set(checks["skipped"] + ["audit"])),
    }
    if target_operation["state"] == "unknown":
        check_results["failed"] = sorted(set(check_results["failed"] + ["target_operation_guard"]))
    elif "target_operation_guard" not in check_results["passed"]:
        check_results["skipped"] = sorted(set(check_results["skipped"] + ["target_operation_guard"]))
    pending_operations = sorted(set(pending))
    if target_operation["state"] in {"active", "unknown"}:
        pending_operations = sorted(set(pending_operations + ["coolify_operation_guard"]))
    for name, version in (("coolify_container", coolify["version"]),
                          ("traefik_container", traefik["version"])):
        if version is None and name not in check_results["failed"] + check_results["skipped"]:
            raise ObservationError(f"unobserved {name} is not reported")

    return {
        "schema_version": 1,
        "observed_at": observed_at,
        "managed": managed,
        "managed_version": managed_version,
        **additional,
        "target_operation": dict(target_operation),
        "runtime": {
            "expected_coolify": managed_version,
            "observed_coolify": coolify["version"],
            "observation": "OBSERVED" if coolify["version"] is not None else "UNKNOWN",
            "state": coolify["state"],
            "health": coolify["health"],
            "image_id": coolify["image_id"],
            "traefik": {
                "observed_version": traefik["version"],
                "state": traefik["state"],
                "health": traefik["health"],
                "digest": traefik["digest"],
                "image_id": traefik["image_id"],
            },
        },
        "pending": pending_operations,
        "checks": check_results,
        "warnings": clean_warnings,
    }


def observe(
    source: Path,
    config: Path,
    inventory: Path,
    playbook: Path,
    collections: Path,
    timeout: int = 30,
    *,
    ssh_args: str | None = None,
    stable_base: dict | None = None,
) -> dict[str, Any]:
    """Return current host state without printing or retaining raw Ansible output."""

    source = source.expanduser().absolute()
    config = config.expanduser().absolute()
    inventory = inventory.expanduser().absolute()
    ansible_playbook = playbook.expanduser().absolute()
    playbook = source / "ansible" / "playbooks" / "operator-status.yml"
    collections = collections.expanduser().absolute()
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    paths = (
        ("source", source),
        ("config", config),
        ("inventory", inventory),
        ("Ansible executable", ansible_playbook),
        ("status playbook", playbook),
        ("collections", collections),
    )
    for label, path in paths:
        if not path.exists():
            raise ObservationError(f"operator observation {label} path is unavailable")
    validate_controller_paths(ansible_playbook, collections)

    environment = {
        "PATH": os.defpath,
        "HOME": str(Path.home()),
        "ANSIBLE_CONFIG": str(source / "ansible" / "ansible.cfg"),
        "ANSIBLE_CALLBACK_PLUGINS": str(source / "ansible" / "callback_plugins"),
        "ANSIBLE_STDOUT_CALLBACK": "solo_vps_result",
        "ANSIBLE_COLLECTIONS_PATH": str(collections),
        "ANSIBLE_NOCOLOR": "1",
        "ANSIBLE_RETRY_FILES_ENABLED": "0",
        "ANSIBLE_PIPELINING": "true",
        "ANSIBLE_HOST_KEY_CHECKING": "true",
        "ANSIBLE_SSH_ARGS": (
            ssh_args if ssh_args is not None
            else "-C -o StrictHostKeyChecking=yes -o ControlMaster=no -o ControlPath=none"
        ),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key in ("USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE"):
        if key in os.environ:
            environment[key] = os.environ[key]
    agent = os.environ.get("SSH_AUTH_SOCK")
    if agent:
        try:
            agent_info = Path(agent).lstat()
        except OSError:
            agent_info = None
        if agent_info and stat.S_ISSOCK(agent_info.st_mode) and agent_info.st_uid == os.geteuid():
            environment["SSH_AUTH_SOCK"] = agent
    command = [str(ansible_playbook), "--inventory", str(inventory)]
    if stable_base is not None:
        command.extend(["--extra-vars", json.dumps({"solo_vps_status_base": stable_base})])
    command.append(str(playbook))
    try:
        completed = subprocess.run(
            command,
            cwd=source,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except UnicodeError as exc:
        raise ObservationError("invalid target observation encoding") from exc
    except subprocess.TimeoutExpired:
        return unavailable_observation("Target observation timed out.")
    except OSError:
        return unavailable_observation("Target observation could not be started.")

    payload = None
    for line in completed.stdout.splitlines():
        if line.startswith(CALLBACK_PREFIX):
            try:
                payload = json.loads(line[len(CALLBACK_PREFIX):])
            except json.JSONDecodeError as exc:
                raise ObservationError("malformed target observation callback") from exc
    if payload is None:
        return unavailable_observation("Target state could not be observed. Check controller, SSH access, and target privilege.")
    result = parse_observation(payload)
    if completed.returncode != 0:
        result["warnings"].append("Target observation ended before all read-only checks completed.")
        result["checks"]["failed"] = sorted(set(result["checks"]["failed"] + ["target_connection"]))
    return result
