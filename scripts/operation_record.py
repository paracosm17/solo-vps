#!/usr/bin/env python3
"""Publish and read bounded, private Solo VPS operation reports."""

from __future__ import annotations

from datetime import datetime, timezone
import html
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any, Literal, Mapping, overload
import uuid


SCHEMA_VERSION = 1
MAX_REPORT_BYTES = 256 * 1024
MAX_SIDECAR_BYTES = MAX_REPORT_BYTES + 4096
MAX_REPORTS = 20
MAX_REPORT_AGE = 90 * 24 * 60 * 60
OPERATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PHASES = {
    "registration", "plan", "source_preparation", "controller_reservation",
    "target_reservation", "preflight", "checkpoint", "coolify_upgrade",
    "host_verification", "audit", "source_activation",
    "report_publication", "complete",
}
OUTCOMES = {"SUCCESS", "NO_OP", "BLOCKED", "FAILED", "RESUME_REQUIRED"}
EXIT_CODES = {"SUCCESS": 0, "NO_OP": 0, "BLOCKED": 2, "FAILED": 1, "RESUME_REQUIRED": 3}
SOURCE_CHANGES = {"NOT_STARTED", "STAGED", "ACTIVATED", "UNCHANGED"}
HOST_CHANGES = {"NOT_STARTED", "NONE", "APPLIED", "UNKNOWN"}
OBSERVATIONS = {"OBSERVED", "UNKNOWN"}
NEXT_ACTIONS = {
    "NONE", "REVIEW_PLAN", "RETRY_VERIFICATION", "RECONCILE_AND_RESUME",
    "WAIT_FOR_EXECUTOR",
}
EXECUTION_STATES = {"RUNNING", "STOPPED", "UNKNOWN"}
CHECK_IDS = {
    "registration", "reviewed_transition", "plan", "source", "preflight", "checkpoint",
    "coolify", "coolify_container", "host", "host_verification", "audit",
    "controller_reservation", "target_reservation", "source_activation",
}
SAFE_WARNINGS = {
    "No reviewed direct transition is available.",
    "Coolify reached the expected version. Host audit failed and can be retried.",
    "The interrupted host operation must be reconciled before another mutation.",
}


class OperationRecordError(ValueError):
    """A report is invalid, unsafe to publish, or cannot be read safely."""


def _utc_timestamp(value: datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise OperationRecordError("timestamp must include a timezone")
    return current.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timestamp(value: Any, label: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value):
        raise OperationRecordError(f"{label} must be an RFC 3339 UTC timestamp")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise OperationRecordError(f"{label} must be an RFC 3339 UTC timestamp") from exc
    return value


def _enum(value: Any, choices: set[str], label: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise OperationRecordError(f"{label} has an unsupported value")
    return value


def _validate_id(operation_id: Any) -> str:
    if not isinstance(operation_id, str) or not OPERATION_ID_RE.fullmatch(operation_id):
        raise OperationRecordError("operation ID must contain only letters, digits, '.', '_' or '-'")
    return operation_id


def _safe_directory(path: Path, *, create: bool) -> None:
    if path.is_symlink():
        raise OperationRecordError("refusing a symlinked operation state directory")
    if create:
        try:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise OperationRecordError("cannot create operation state directory") from exc
    if not path.is_dir():
        raise OperationRecordError("operation state directory is unavailable")
    try:
        info = path.stat()
        if info.st_uid != os.geteuid():
            raise OperationRecordError("operation state directory is owned by another user")
        if create:
            os.chmod(path, 0o700)
        elif stat.S_IMODE(info.st_mode) != 0o700:
            raise OperationRecordError("operation state directory permissions are unsafe")
    except OSError as exc:
        raise OperationRecordError("cannot secure operation state directory") from exc


def _atomic_write(directory: Path, destination: Path, content: bytes) -> None:
    temporary_path: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=directory)
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, destination)
        temporary_path = None
        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as exc:
        raise OperationRecordError("cannot publish operation report atomically") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _atomic_create(directory: Path, destination: Path, content: bytes) -> None:
    """Publish an immutable managed file without replacing a foreign collision."""
    temporary_path: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=directory)
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary_path, destination, follow_symlinks=False)
        temporary_path.unlink()
        temporary_path = None
        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except FileExistsError as exc:
        raise OperationRecordError("refusing to replace a foreign or conflicting operation report file") from exc
    except OSError as exc:
        raise OperationRecordError("cannot publish operation report without replacing existing data") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _render(result: Mapping[str, Any]) -> bytes:
    if not isinstance(result, Mapping):
        raise OperationRecordError("operation result must be an object")

    operation_id = _validate_id(result.get("operation_id"))
    schema_version = result.get("schema_version")
    if isinstance(schema_version, bool) or schema_version != SCHEMA_VERSION:
        raise OperationRecordError("unsupported operation result schema version")

    created_at = _timestamp(result.get("created_at"), "created_at")
    updated_at = _timestamp(result.get("updated_at"), "updated_at")
    outcome = _enum(result.get("outcome"), OUTCOMES, "outcome")
    exit_code = result.get("exit_code")
    if isinstance(exit_code, bool) or exit_code != EXIT_CODES[outcome]:
        raise OperationRecordError("exit_code does not match the operation outcome")

    phase = result.get("phase")
    if not isinstance(phase, Mapping):
        raise OperationRecordError("phase must be an object")
    active_phase = phase.get("active")
    last_completed = phase.get("last_completed")
    stopped_at = phase.get("stopped_at")
    if active_phase is not None:
        active_phase = _enum(active_phase, PHASES, "phase.active")
    if last_completed is not None:
        last_completed = _enum(last_completed, PHASES, "phase.last_completed")
    if stopped_at is not None:
        stopped_at = _enum(stopped_at, PHASES, "phase.stopped_at")
    execution_state = _enum(result.get("execution_state"), EXECUTION_STATES, "execution_state")

    source = result.get("source")
    if not isinstance(source, Mapping):
        raise OperationRecordError("source must be an object")
    active_commit = source.get("active_commit")
    target_commit = source.get("target_commit")
    previous_commit = source.get("previous_commit")
    for label, commit in (
        ("source.active_commit", active_commit),
        ("source.target_commit", target_commit),
        ("source.previous_commit", previous_commit),
    ):
        if commit is not None and (not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit)):
            raise OperationRecordError(f"{label} must be a full lowercase Git commit ID")

    runtime = result.get("runtime")
    if not isinstance(runtime, Mapping):
        raise OperationRecordError("runtime must be an object")
    observation = _enum(runtime.get("observation"), OBSERVATIONS, "runtime.observation")
    expected_version = runtime.get("expected_coolify")
    observed_version = runtime.get("observed_coolify")
    if expected_version is not None and (not isinstance(expected_version, str) or not VERSION_RE.fullmatch(expected_version)):
        raise OperationRecordError("runtime.expected_coolify must be a version or null")
    if observed_version is not None and (not isinstance(observed_version, str) or not VERSION_RE.fullmatch(observed_version)):
        raise OperationRecordError("runtime.observed_coolify must be a version or null")
    observed_at = _timestamp(runtime.get("observed_at"), "runtime.observed_at", optional=True)
    has_observation = observed_version is not None and observed_at is not None
    no_observation = observed_version is None and observed_at is None
    if (observation == "OBSERVED" and not has_observation) or (observation == "UNKNOWN" and not no_observation):
        raise OperationRecordError("runtime observation and observed values disagree")

    changes = result.get("changes")
    if not isinstance(changes, Mapping):
        raise OperationRecordError("changes must be an object")
    source_change = _enum(changes.get("source"), SOURCE_CHANGES, "changes.source")
    host_change = _enum(changes.get("host"), HOST_CHANGES, "changes.host")

    checks = result.get("checks")
    if not isinstance(checks, Mapping):
        raise OperationRecordError("checks must be an object")
    rendered_checks: dict[str, list[str]] = {}
    for kind in ("passed", "failed", "skipped"):
        values = checks.get(kind)
        if not isinstance(values, list):
            raise OperationRecordError(f"checks.{kind} must be a list")
        clean: list[str] = []
        for value in values:
            if not isinstance(value, str) or value not in CHECK_IDS:
                raise OperationRecordError(f"checks.{kind} contains an invalid check name")
            clean.append(value)
        rendered_checks[kind] = clean

    next_action = _enum(result.get("next_action"), NEXT_ACTIONS, "next_action")
    warnings = result.get("warnings")
    if not isinstance(warnings, list):
        raise OperationRecordError("warnings must be a list")
    if any(not isinstance(item, str) or item not in SAFE_WARNINGS for item in warnings):
        raise OperationRecordError("warnings contains an unsupported message")
    clean_warnings = [html.escape(item, quote=True) for item in warnings]

    lines = [
        f"# Solo VPS operation {operation_id}",
        "",
        f"- Outcome: **{outcome}** (exit {exit_code})",
        f"- Created: {created_at}",
        f"- Updated: {updated_at}",
        f"- Phase: active={active_phase or 'none'}, last completed={last_completed or 'none'}, stopped at={stopped_at or 'none'}",
        f"- Execution: {execution_state}",
        f"- Source: active={active_commit or 'unknown'}, target={target_commit or 'unknown'}, change={source_change}",
        f"- Host change: {host_change}",
        f"- Coolify: expected={expected_version or 'unknown'}, observed={observed_version or 'unknown'}, observation={observation}, observed at={observed_at or 'unknown'}",
        f"- Next action: {next_action}",
        "",
        "## Checks",
        "",
    ]
    for kind in ("passed", "failed", "skipped"):
        values = rendered_checks[kind]
        lines.append(f"- {kind.title()}: {', '.join(values) if values else 'none'}")
    lines.extend(["", "## Warnings", ""])
    lines.extend(f"- {warning}" for warning in clean_warnings)
    if not clean_warnings:
        lines.append("- None")
    rendered = ("\n".join(lines) + "\n").encode("utf-8")
    if len(rendered) > MAX_REPORT_BYTES:
        raise OperationRecordError("operation report exceeds the 256 KiB size limit")
    return rendered


def _project_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Return only the v1 public result fields after validating their values."""
    _render(result)
    source = result["source"]
    runtime = result["runtime"]
    changes = result["changes"]
    checks = result["checks"]
    phase = result["phase"]
    projected = {
        "schema_version": SCHEMA_VERSION,
        "operation_id": result["operation_id"],
        "created_at": result["created_at"],
        "updated_at": result["updated_at"],
        "outcome": result["outcome"],
        "exit_code": result["exit_code"],
        "phase": {key: phase.get(key) for key in ("active", "last_completed", "stopped_at")},
        "execution_state": result["execution_state"],
        "source": {key: source.get(key) for key in ("active_commit", "target_commit", "previous_commit")},
        "runtime": {key: runtime.get(key) for key in ("expected_coolify", "observed_coolify", "observation", "observed_at")},
        "changes": {key: changes.get(key) for key in ("source", "host")},
        "checks": {kind: list(checks[kind]) for kind in ("passed", "failed", "skipped")},
        "next_action": result["next_action"],
        "warnings": list(result["warnings"]),
    }
    encoded = (json.dumps(projected, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise OperationRecordError("structured operation result exceeds the 256 KiB size limit")
    return projected


def matches_registration(entry: dict, registration: dict) -> bool:
    """Match the original, host-neutral report even after a compatible source selection."""
    try:
        if registration["registration_reported"] is not True or not registration.get("registered_at"):
            return False
        expected = registration_result(
            entry["source"]["active_commit"],
            registration["release"]["coolify_version"],
            registration["registration_operation_id"],
            registration["registered_at"],
        )
        return entry == _project_result(expected)
    except (KeyError, TypeError, OperationRecordError):
        return False


def registration_result(
    commit: str,
    expected_coolify: str,
    operation_id: str,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Build the stable first-registration result published by CLI-05."""
    _validate_id(operation_id)
    if not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        raise OperationRecordError("registration commit must be a full lowercase Git commit ID")
    if not isinstance(expected_coolify, str) or not VERSION_RE.fullmatch(expected_coolify):
        raise OperationRecordError("expected Coolify version must be a semantic version")
    timestamp = created_at or _utc_timestamp()
    _timestamp(timestamp, "created_at")
    return {
        "schema_version": SCHEMA_VERSION,
        "operation_id": operation_id,
        "created_at": timestamp,
        "updated_at": timestamp,
        "outcome": "SUCCESS",
        "exit_code": 0,
        "phase": {"active": None, "last_completed": "registration", "stopped_at": None},
        "execution_state": "STOPPED",
        "source": {"active_commit": commit, "target_commit": commit},
        "runtime": {
            "expected_coolify": expected_coolify,
            "observed_coolify": None,
            "observation": "UNKNOWN",
            "observed_at": None,
        },
        "changes": {"source": "UNCHANGED", "host": "NOT_STARTED"},
        "checks": {"passed": ["registration"], "failed": [], "skipped": ["coolify", "host", "audit"]},
        "next_action": "NONE",
        "warnings": [],
    }


class OperationRecordStore:
    """Store report artifacts under a caller-selected per-installation CLI directory."""

    def __init__(self, cli_directory: Path | str):
        self.root = Path(cli_directory).expanduser()
        self.reports = self.root / "reports"
        self.pointer = self.root / "latest"
        self.metadata = self.reports / ".metadata"
        self.marker = self.root / ".solo-vps-report-store.json"
        self.lock_path = self.root / ".solo-vps-report-store.lock"

    @overload
    def _private_file(self, path: Path, *, required: Literal[True] = True) -> bytes: ...

    @overload
    def _private_file(self, path: Path, *, required: bool) -> bytes | None: ...

    def _private_file(self, path: Path, *, required: bool = True) -> bytes | None:
        if path.is_symlink():
            raise OperationRecordError("refusing a symlinked operation report file")
        if not path.exists():
            if required:
                raise OperationRecordError("operation report metadata is unavailable")
            return None
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise OperationRecordError("operation report file permissions or ownership are unsafe")
        size_limit = MAX_SIDECAR_BYTES if path.parent == self.metadata else MAX_REPORT_BYTES
        if info.st_size > size_limit:
            raise OperationRecordError("operation report file is too large")
        return path.read_bytes()

    def _store_id(self, *, create: bool) -> str | None:
        raw = self._private_file(self.marker, required=False)
        if raw is None:
            if not create:
                return None
            store_id = uuid.uuid4().hex
            payload = json.dumps({"schema_version": 1, "store_id": store_id}, sort_keys=True).encode() + b"\n"
            _atomic_create(self.root, self.marker, payload)
            return store_id
        try:
            value = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise OperationRecordError("operation report store marker is invalid") from exc
        if not isinstance(value, dict) or set(value) != {"schema_version", "store_id"} or value.get("schema_version") != 1 or not isinstance(value.get("store_id"), str) or not re.fullmatch(r"[0-9a-f]{32}", value["store_id"]):
            raise OperationRecordError("operation report store marker is invalid")
        return value["store_id"]

    def _lock(self, *, exclusive: bool, create: bool):
        if create:
            if not self.lock_path.exists() and not self.lock_path.is_symlink():
                try:
                    descriptor = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.close(descriptor)
            self._private_file(self.lock_path)
        else:
            self._private_file(self.lock_path, required=False)
            if not self.lock_path.exists():
                return None
        descriptor = os.open(self.lock_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
            os.close(descriptor)
            raise OperationRecordError("operation report lock is unsafe")
        fcntl.flock(descriptor, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        return descriptor

    @staticmethod
    def _unlock(descriptor: int | None) -> None:
        if descriptor is not None:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def publish(self, result: Mapping[str, Any], *, now: datetime | None = None) -> Path:
        structured_result = _project_result(result)
        report = _render(structured_result)
        operation_id = _validate_id(result.get("operation_id"))
        lock_fd = None
        try:
            _safe_directory(self.root, create=True)
            _safe_directory(self.reports, create=True)
            _safe_directory(self.metadata, create=True)
            lock_fd = self._lock(exclusive=True, create=True)
            store_id = self._store_id(create=True)
            digest = hashlib.sha256(report).hexdigest()
            report_name = f"{operation_id}.{digest}.md"
            report_path = self.reports / report_name
            marker_path = self.metadata / f"{report_name}.json"
            marker_data = {
                "schema_version": 1,
                "store_id": store_id,
                "operation_id": operation_id,
                "report": report_name,
                "sha256": digest,
                "result": structured_result,
            }
            marker_payload = json.dumps(marker_data, sort_keys=True, separators=(",", ":")).encode() + b"\n"
            for path, expected in ((report_path, report), (marker_path, marker_payload)):
                existing = self._private_file(path, required=False)
                if existing is not None and path == report_path and existing != expected:
                    raise OperationRecordError("refusing to replace a foreign or conflicting operation report file")
                if existing is not None and path == marker_path:
                    try:
                        marker = json.loads(existing)
                    except (UnicodeError, json.JSONDecodeError) as exc:
                        raise OperationRecordError("operation report ownership marker is invalid") from exc
                    if not isinstance(marker, dict):
                        raise OperationRecordError("operation report ownership marker is invalid")
                    base_keys = {"schema_version", "store_id", "operation_id", "report", "sha256"}
                    # Existing Markdown-only metadata remains readable and can
                    # be upgraded in place only when it already owns this exact
                    # report artifact.
                    if marker != marker_data and not (
                        set(marker) == base_keys
                        and all(marker.get(key) == marker_data[key] for key in base_keys)
                    ):
                        raise OperationRecordError("refusing to replace a foreign or conflicting operation report marker")
            if not report_path.exists():
                _atomic_create(self.reports, report_path, report)
            if not marker_path.exists():
                _atomic_create(self.metadata, marker_path, marker_payload)
            else:
                existing_marker = self._private_file(marker_path)
                try:
                    old_marker = json.loads(existing_marker)
                except (UnicodeError, json.JSONDecodeError) as exc:
                    raise OperationRecordError("operation report ownership marker is invalid") from exc
                if "result" not in old_marker:
                    _atomic_write(self.metadata, marker_path, marker_payload)
            timestamp = now or datetime.now(timezone.utc)
            if timestamp.tzinfo is None:
                raise OperationRecordError("retention time must include a timezone")
            publication_time = timestamp.timestamp()
            os.utime(report_path, (publication_time, publication_time))
            pointer_payload = json.dumps({"schema_version": 1, "store_id": store_id, "operation_id": operation_id, "report": report_name, "sha256": digest}, sort_keys=True).encode() + b"\n"
            # A private store marker alone does not prove that an existing pointer
            # belongs to this store. Verify pointer, ownership marker and report
            # before replacing it; a symlink or foreign/stale pointer is preserved.
            if self.pointer.exists() or self.pointer.is_symlink():
                self._latest_locked()
            _atomic_write(self.root, self.pointer, pointer_payload)
            self._prune(now=timestamp)
            return report_path
        except OperationRecordError:
            raise
        except OSError as exc:
            raise OperationRecordError("cannot access operation report storage") from exc
        finally:
            self._unlock(lock_fd)

    def _latest_locked(self) -> tuple[str, Path, dict[str, Any] | None] | None:
        if self.root.is_symlink() or not self.root.exists():
            return None
        _safe_directory(self.root, create=False)
        store_id = self._store_id(create=False)
        if store_id is None:
            return None
        raw = self._private_file(self.pointer, required=False)
        if raw is None:
            return None
        try:
            pointer = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise OperationRecordError("latest-report pointer is invalid") from exc
        if not isinstance(pointer, dict) or pointer.get("schema_version") != 1 or pointer.get("store_id") != store_id:
            raise OperationRecordError("latest-report pointer is invalid")
        operation_id = _validate_id(pointer.get("operation_id"))
        name = pointer.get("report")
        digest = pointer.get("sha256")
        if not isinstance(name, str) or not re.fullmatch(rf"{re.escape(operation_id)}\.[0-9a-f]{{64}}\.md", name) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise OperationRecordError("latest-report pointer is invalid")
        _safe_directory(self.reports, create=False)
        _safe_directory(self.metadata, create=False)
        report_path = self.reports / name
        marker_path = self.metadata / f"{name}.json"
        report = self._private_file(report_path)
        marker_raw = self._private_file(marker_path)
        if hashlib.sha256(report).hexdigest() != digest:
            raise OperationRecordError("latest operation report failed integrity verification")
        try:
            marker = json.loads(marker_raw)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise OperationRecordError("operation report ownership marker is invalid") from exc
        base_marker = {"operation_id": operation_id, "report": name, "schema_version": 1, "sha256": digest, "store_id": store_id}
        if not isinstance(marker, dict):
            raise OperationRecordError("operation report ownership marker is invalid")
        if any(marker.get(key) != value for key, value in base_marker.items()) or set(marker) not in (set(base_marker), set(base_marker) | {"result"}):
            raise OperationRecordError("operation report ownership marker is invalid")
        projected = None
        if "result" in marker:
            projected = _project_result(marker["result"])
            if projected != marker["result"] or _render(projected) != report:
                raise OperationRecordError("structured operation result does not match its Markdown report")
        return operation_id, report_path, projected

    def latest_id(self) -> str | None:
        lock_fd = None
        try:
            if not self.root.exists():
                return None
            _safe_directory(self.root, create=False)
            lock_fd = self._lock(exclusive=False, create=False)
            latest = self._latest_locked()
            return latest[0] if latest else None
        except OSError as exc:
            raise OperationRecordError("cannot read latest operation report") from exc
        finally:
            self._unlock(lock_fd)

    def latest(self) -> str | None:
        lock_fd = None
        try:
            if not self.root.exists():
                return None
            _safe_directory(self.root, create=False)
            lock_fd = self._lock(exclusive=False, create=False)
            latest = self._latest_locked()
            if latest is None:
                return None
            return latest[1].read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise OperationRecordError("cannot read latest operation report") from exc
        finally:
            self._unlock(lock_fd)

    def latest_result(self) -> dict[str, Any] | None:
        """Read the sanitized structured result, or None for legacy Markdown-only data."""
        latest = self.latest_entry()
        return latest[1] if latest else None

    def latest_entry(self) -> tuple[str, dict[str, Any] | None] | None:
        """Distinguish an empty history from verified Markdown-only history in one read."""
        lock_fd = None
        try:
            if not self.root.exists():
                return None
            _safe_directory(self.root, create=False)
            lock_fd = self._lock(exclusive=False, create=False)
            latest = self._latest_locked()
            if latest is None:
                return None
            return latest[0], latest[2]
        except OSError as exc:
            raise OperationRecordError("cannot read latest structured operation result") from exc
        finally:
            self._unlock(lock_fd)

    def _prune(self, *, now: datetime | None) -> None:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise OperationRecordError("retention time must include a timezone")
        cutoff = current.timestamp() - MAX_REPORT_AGE
        store_id = self._store_id(create=False)
        if store_id is None:
            return
        latest = self._latest_locked()
        latest_path = latest[1] if latest else None
        managed: list[tuple[float, Path, Path]] = []
        for entry in self.reports.iterdir():
            if entry.is_symlink() or not entry.is_file() or entry.suffix != ".md":
                continue
            match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]{0,127})\.([0-9a-f]{64})", entry.stem)
            if not match:
                continue
            marker_path = self.metadata / f"{entry.name}.json"
            try:
                marker_raw = self._private_file(marker_path, required=False)
                if marker_raw is None:
                    continue
                marker = json.loads(marker_raw)
                report = self._private_file(entry)
                digest = hashlib.sha256(report).hexdigest()
                base_marker = {"operation_id": match.group(1), "report": entry.name, "schema_version": 1, "sha256": match.group(2), "store_id": store_id}
                if (not isinstance(marker, dict)
                        or any(marker.get(key) != value for key, value in base_marker.items())
                        or set(marker) not in (set(base_marker), set(base_marker) | {"result"})
                        or digest != match.group(2)):
                    continue
                if "result" in marker:
                    projected = _project_result(marker["result"])
                    if projected != marker["result"] or _render(projected) != report:
                        continue
                modified = entry.stat().st_mtime
            except (OSError, OperationRecordError, UnicodeError, json.JSONDecodeError):
                continue
            managed.append((modified, entry, marker_path))
        managed.sort(key=lambda item: (item[0], item[1].name), reverse=True)
        recent = [(modified, path, marker) for modified, path, marker in managed if modified >= cutoff]
        retained_paths = {path for _, path, _ in recent[:MAX_REPORTS]}
        if latest_path is not None:
            if latest_path not in retained_paths:
                retained_paths = {latest_path}
                for _, path, _ in recent:
                    if path != latest_path:
                        retained_paths.add(path)
                    if len(retained_paths) == MAX_REPORTS:
                        break
        for _, path, marker in managed:
            if path not in retained_paths:
                path.unlink(missing_ok=True)
                marker.unlink(missing_ok=True)
