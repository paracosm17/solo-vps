#!/usr/bin/env python3
"""Durable, private local journal for one in-flight Solo VPS operation."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any, Iterator


SCHEMA_VERSION = 1
MAX_JOURNAL_BYTES = 1024 * 1024
JOURNAL_NAME = "operation-journal.json"
LOCK_NAME = ".operation-journal.lock"
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PHASES = (
    "registration", "plan", "source_preparation", "controller_reservation",
    "target_reservation", "preflight", "checkpoint", "coolify_upgrade",
    "host_verification", "audit", "source_activation", "report_publication", "complete",
)


class JournalError(ValueError):
    """Journal state is invalid or an operation cannot safely continue."""


class UnsupportedJournalSchema(JournalError):
    """A future-schema journal must be preserved as read-only evidence."""

    def __init__(self, schema_version: int):
        super().__init__(f"unsupported operation journal schema {schema_version}")
        self.schema_version = schema_version


class OperationJournal:
    """Private fixed-schema operation journal under the installation CLI directory.

    Mutating calls take a local flock. Callers coordinating installation.json must
    additionally hold operator_installation.installation_lock for the whole
    read/modify/save sequence.
    """

    def __init__(self, cli_directory: Path | str, installation_id: str):
        if not isinstance(installation_id, str) or not HEX32_RE.fullmatch(installation_id):
            raise JournalError("installation identity is invalid")
        self.root = Path(cli_directory).expanduser()
        self.installation_id = installation_id
        self.path = self.root / JOURNAL_NAME
        self.lock_path = self.root / LOCK_NAME
        self._local = threading.local()

    def _check_root(self, *, create: bool) -> None:
        if self.root.is_symlink():
            raise JournalError("refusing a symlinked operation state directory")
        try:
            if create:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = self.root.stat()
        except OSError as exc:
            raise JournalError("operation state directory is unavailable") from exc
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            raise JournalError("operation state directory owner or type is unsafe")
        if stat.S_IMODE(info.st_mode) != 0o700:
            raise JournalError("operation state directory permissions are unsafe")

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Serialize journal mutations; nesting in one thread is safe."""
        self._check_root(create=True)
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth -= 1
            return
        try:
            descriptor = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except OSError as exc:
            raise JournalError("cannot open operation journal lock") from exc
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
            os.close(descriptor)
            raise JournalError("operation journal lock permissions are unsafe")
        self._local.depth = 1
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            self._local.depth = 0
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _read_unlocked(self) -> dict[str, Any] | None:
        self._check_root(create=False)
        if self.path.is_symlink():
            raise JournalError("refusing a symlinked operation journal")
        if not self.path.exists():
            return None
        try:
            info = self.path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise JournalError("operation journal permissions are unsafe")
            if info.st_size > MAX_JOURNAL_BYTES:
                raise JournalError("operation journal exceeds the 1 MiB limit")
            data = json.loads(self.path.read_bytes())
        except JournalError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise JournalError("operation journal is unreadable or corrupt") from exc
        if not isinstance(data, dict):
            raise JournalError("operation journal is invalid")
        version = data.get("schema_version")
        if type(version) is not int:
            raise JournalError("operation journal schema version is invalid")
        if version > SCHEMA_VERSION:
            raise UnsupportedJournalSchema(version)
        if version != SCHEMA_VERSION:
            raise JournalError("operation journal schema is unsupported")
        try:
            self._validate_state(data)
        except TypeError as exc:
            # Untrusted JSON may contain arrays or objects where scalar schema
            # fields are expected; never leak those values or their repr.
            raise JournalError("operation journal contains fields with invalid types") from exc
        if data["installation_id"] != self.installation_id:
            raise JournalError("operation journal belongs to another installation")
        return data

    def read(self) -> dict[str, Any] | None:
        """Read without creating directories, locks, or changing permissions."""
        if self.root.is_symlink():
            raise JournalError("refusing a symlinked operation state directory")
        if not self.root.exists():
            return None
        return self._read_unlocked()

    def _write_unlocked(self, state: dict[str, Any]) -> None:
        self._validate_state(state)
        encoded = (json.dumps(state, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(encoded) > MAX_JOURNAL_BYTES:
            raise JournalError("operation journal exceeds the 1 MiB limit")
        temporary: Path | None = None
        try:
            fd, name = tempfile.mkstemp(prefix=f".{JOURNAL_NAME}.", dir=self.root)
            temporary = Path(name)
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            temporary = None
            directory_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            raise JournalError("cannot atomically persist operation journal") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _validate_state(state: dict[str, Any]) -> None:
        expected_keys = {
            "schema_version", "installation_id", "operation_id", "created_at", "updated_at",
            "release_fingerprint", "expected_transition", "consent", "source", "checkpoint",
            "phase", "report_id", "report_published", "target_reservation_id", "target_transaction_id",
        }
        if set(state) != expected_keys or state.get("schema_version") != SCHEMA_VERSION:
            raise JournalError("operation journal fields do not match schema v1")
        if not HEX32_RE.fullmatch(state["installation_id"]) or not HEX32_RE.fullmatch(state["operation_id"]):
            raise JournalError("operation journal identity is invalid")
        for field in ("created_at", "updated_at"):
            value = state[field]
            if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value):
                raise JournalError(f"operation journal {field} is invalid")
            try:
                datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
            except ValueError as exc:
                raise JournalError(f"operation journal {field} is invalid") from exc
        if not HEX64_RE.fullmatch(state["release_fingerprint"]):
            raise JournalError("operation release fingerprint is invalid")
        transition = state["expected_transition"]
        if (not isinstance(transition, dict) or set(transition) != {"from", "to"}
                or not all(isinstance(transition[key], str) and VERSION_RE.fullmatch(transition[key]) for key in ("from", "to"))):
            raise JournalError("expected platform transition is invalid")
        consent = state["consent"]
        if not isinstance(consent, dict) or set(consent) != {"plan_id", "accepted"} or not HEX64_RE.fullmatch(consent["plan_id"]) or type(consent["accepted"]) is not bool:
            raise JournalError("operation consent is invalid")
        source = state["source"]
        if (not isinstance(source, dict) or set(source) != {"previous_commit", "previous_environment", "target_commit", "target_environment", "active_commit", "switch_state"}
                or not all(isinstance(source[key], str) and COMMIT_RE.fullmatch(source[key]) for key in ("previous_commit", "target_commit", "active_commit"))
                or not all(isinstance(source[key], str) and HEX64_RE.fullmatch(source[key]) for key in ("previous_environment", "target_environment"))
                or source["switch_state"] not in {"NOT_STARTED", "PENDING_RECONCILIATION", "ACTIVATED"}):
            raise JournalError("operation source identity is invalid")
        if ((source["switch_state"] == "NOT_STARTED" and source["active_commit"] != source["previous_commit"])
                or (source["switch_state"] == "ACTIVATED" and source["active_commit"] != source["target_commit"])
                or (source["switch_state"] == "PENDING_RECONCILIATION" and source["active_commit"] not in {source["previous_commit"], source["target_commit"]})):
            raise JournalError("active source and source-switch state disagree")
        if not HEX32_RE.fullmatch(state["checkpoint"]):
            raise JournalError("operation checkpoint identity is invalid")
        for field in ("target_reservation_id", "target_transaction_id"):
            value = state[field]
            if value is not None and (not isinstance(value, str) or not HEX32_RE.fullmatch(value)):
                raise JournalError(f"operation {field} is invalid")
        phase = state["phase"]
        if (not isinstance(phase, dict) or set(phase) != {"active", "last_completed", "stopped_at"}
                or any(phase[key] is not None and phase[key] not in PHASES for key in phase)):
            raise JournalError("operation phase state is invalid")
        if not isinstance(state["report_id"], str) or state["report_id"] != state["operation_id"] or type(state["report_published"]) is not bool:
            raise JournalError("operation report reference is invalid")

    def begin(
        self,
        *,
        operation_id: str,
        pending_operation_id: str | None,
        source_commit: str,
        source_environment: str,
        target_commit: str,
        target_environment: str,
        release_fingerprint: str,
        expected_from: str,
        expected_to: str,
        checkpoint_id: str,
        plan_id: str,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Create a journal or idempotently return that same operation's journal.

        The caller holds `operator_installation.installation_lock` while checking
        and updating installation.json. pending_operation_id must be null for a
        new operation or exactly operation_id for a retry/resume.
        """
        if pending_operation_id not in (None, operation_id):
            raise JournalError("a different operation is already pending")
        if not HEX32_RE.fullmatch(operation_id) or not all(COMMIT_RE.fullmatch(v) for v in (source_commit, target_commit)):
            raise JournalError("operation source or ID is invalid")
        if not all(HEX64_RE.fullmatch(v) for v in (source_environment, target_environment, release_fingerprint, plan_id)):
            raise JournalError("operation environment, release, or plan identity is invalid")
        if not HEX32_RE.fullmatch(checkpoint_id) or not all(VERSION_RE.fullmatch(v) for v in (expected_from, expected_to)):
            raise JournalError("operation checkpoint or expected transition is invalid")
        timestamp = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        candidate_source = {
            "previous_commit": source_commit,
            "previous_environment": source_environment,
            "target_commit": target_commit,
            "target_environment": target_environment,
            "active_commit": source_commit,
            "switch_state": "NOT_STARTED",
        }
        candidate = {
            "schema_version": SCHEMA_VERSION,
            "installation_id": self.installation_id,
            "operation_id": operation_id,
            "created_at": timestamp,
            "updated_at": timestamp,
            "release_fingerprint": release_fingerprint,
            "expected_transition": {"from": expected_from, "to": expected_to},
            "consent": {"plan_id": plan_id, "accepted": True},
            "source": candidate_source,
            "checkpoint": checkpoint_id,
            "phase": {"active": None, "last_completed": None, "stopped_at": None},
            "report_id": operation_id,
            "report_published": False,
            "target_reservation_id": None,
            "target_transaction_id": None,
        }
        with self.locked():
            current = self._read_unlocked()
            if current is not None:
                if current["installation_id"] != self.installation_id:
                    raise JournalError("journal belongs to another installation")
                if current["operation_id"] == operation_id:
                    # Retries compare immutable intent, never timestamps or progress.
                    immutable_keys = (
                        "installation_id", "operation_id", "release_fingerprint",
                        "expected_transition", "consent", "checkpoint",
                    )
                    same_intent = all(current[key] == candidate[key] for key in immutable_keys)
                    same_intent = same_intent and all(
                        current["source"][key] == candidate_source[key]
                        for key in ("previous_commit", "previous_environment", "target_commit", "target_environment")
                    )
                    if not same_intent:
                        raise JournalError("retry does not match the existing operation intent")
                    return current
                if current["phase"]["last_completed"] != "complete" or not current["report_published"]:
                    raise JournalError("another operation is already pending")
            self._write_unlocked(candidate)
            return candidate

    def _mutate(self, transform) -> dict[str, Any]:
        with self.locked():
            state = self._read_unlocked()
            if state is None:
                raise JournalError("operation journal is not initialized")
            changed = transform(state)
            changed["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self._write_unlocked(changed)
            return changed

    def phase_before(self, phase: str) -> dict[str, Any]:
        if phase not in PHASES:
            raise JournalError("unsupported operation phase")

        def transform(state):
            current = state["phase"]
            if current["active"] == phase:
                return state
            if current["active"] is not None:
                raise JournalError("another operation phase is still active")
            if current["last_completed"] is not None and PHASES.index(phase) <= PHASES.index(current["last_completed"]):
                raise JournalError("operation phase cannot move backwards")
            if phase == "complete" and current["last_completed"] != "report_publication":
                raise JournalError("operation cannot complete before its report is published")
            current["active"] = phase
            current["stopped_at"] = None
            if phase == "source_activation":
                state["source"]["switch_state"] = "PENDING_RECONCILIATION"
            return state
        return self._mutate(transform)

    def phase_after(self, phase: str, *, observed_active_commit: str | None = None) -> dict[str, Any]:
        def transform(state):
            current = state["phase"]
            if current["active"] != phase:
                raise JournalError("cannot complete a phase that is not active")
            if phase == "source_activation":
                if observed_active_commit != state["source"]["target_commit"]:
                    raise JournalError("source activation must be observed before it is recorded")
                state["source"]["active_commit"] = observed_active_commit
                state["source"]["switch_state"] = "ACTIVATED"
            if phase == "report_publication" and not state["report_published"]:
                raise JournalError("report publication must be confirmed before the phase completes")
            if phase == "complete" and not state["report_published"]:
                raise JournalError("operation cannot complete without a published report")
            current["active"] = None
            current["last_completed"] = phase
            current["stopped_at"] = None
            if phase == "report_publication":
                state["report_published"] = True
            return state
        if phase not in PHASES:
            raise JournalError("unsupported operation phase")
        return self._mutate(transform)

    def reconcile_interruption(self, *, executor_stopped: bool) -> dict[str, Any]:
        if executor_stopped is not True:
            raise JournalError("cannot clear active phase without confirming executor stopped")

        def transform(state):
            phase = state["phase"]
            if phase["active"] is None:
                return state
            phase["stopped_at"] = phase["active"]
            phase["active"] = None
            return state
        return self._mutate(transform)

    def mark_report_published(self, report_id: str) -> dict[str, Any]:
        if not HEX32_RE.fullmatch(report_id):
            raise JournalError("report reference is invalid")

        def transform(state):
            if state["report_id"] != report_id:
                raise JournalError("report reference does not match operation")
            if state["phase"]["active"] != "report_publication":
                raise JournalError("report cannot be confirmed outside its active publication phase")
            state["report_published"] = True
            return state
        return self._mutate(transform)

    def set_target_reservation(self, reservation_id: str, transaction_id: str | None = None) -> dict[str, Any]:
        """Persist opaque target guard identities; never store host-owned paths."""
        if not HEX32_RE.fullmatch(reservation_id) or (transaction_id is not None and not HEX32_RE.fullmatch(transaction_id)):
            raise JournalError("target reservation or transaction identity is invalid")

        def transform(state):
            if state["target_reservation_id"] not in (None, reservation_id):
                raise JournalError("target reservation identity changed during the operation")
            if state["target_transaction_id"] not in (None, transaction_id):
                raise JournalError("target transaction identity changed during the operation")
            state["target_reservation_id"] = reservation_id
            state["target_transaction_id"] = transaction_id
            return state
        return self._mutate(transform)
