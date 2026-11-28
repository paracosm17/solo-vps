"""Durable fail-closed operation fence for a target owned by Solo VPS.

This record is an admission interlock. It deliberately has no timeout or PID
heuristic: after an interrupted operation, reconciliation must supply positive
evidence that the recorded operation scope is empty before advancing its fence.
"""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
from typing import Callable


class GuardError(ValueError):
    """The operation fence is unsafe or does not match the requested owner."""


_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GuardError("operation reservation has duplicate fields")
        result[key] = value
    return result


class HostOperationGuard:
    """Atomic generation fence stored in a root-owned 0700 directory."""

    def __init__(self, path: Path, *, owner_uid: int | None = None):
        self.path = Path(path)
        self.owner_uid = os.getuid() if owner_uid is None else owner_uid
        self.lock_path = self.path.with_name(f".{self.path.name}.lock")

    def _validate_directory(self) -> None:
        try:
            info = self.path.parent.lstat()
        except OSError as exc:
            raise GuardError("operation guard directory is unavailable") from exc
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != self.owner_uid
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise GuardError("operation guard directory ownership or mode is unsafe")

    def _locked(self, *, nonblocking: bool = False):
        self._validate_directory()
        flags = os.O_CREAT | os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW
        fd = None
        try:
            if not os.path.lexists(self.lock_path) and os.path.lexists(self.path):
                raise GuardError("operation reservation exists without a lock")
            fd = os.open(self.lock_path, flags, 0o600)
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != self.owner_uid
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise GuardError("operation guard lock ownership or mode is unsafe")
            fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
            if not os.path.samestat(info, self.lock_path.lstat()):
                raise GuardError("operation guard lock changed while acquiring")
        except BlockingIOError as exc:
            raise GuardError("another or unfinished operation holds the target reservation") from exc
        except OSError as exc:
            raise GuardError("operation guard lock is unsafe or unavailable") from exc
        else:
            locked_fd, fd = fd, None
            return locked_fd
        finally:
            if fd is not None:
                os.close(fd)

    @staticmethod
    def _identifier(value: str, label: str) -> str:
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            raise GuardError(f"invalid {label}")
        return value

    def _read_unlocked(self) -> dict | None:
        try:
            fd = os.open(
                self.path,
                os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise GuardError("operation reservation cannot be opened safely") from exc
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != self.owner_uid
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise GuardError("operation reservation ownership or mode is unsafe")
            data = b""
            while len(data) <= 65536:
                chunk = os.read(fd, min(4096, 65537 - len(data)))
                if not chunk:
                    break
                data += chunk
            if len(data) > 65536:
                raise GuardError("operation reservation is too large")
        finally:
            os.close(fd)
        try:
            record = json.loads(data, object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError) as exc:
            raise GuardError("operation reservation is malformed") from exc
        required = {"schema_version", "state", "installation_id", "operation_id", "scope_id", "generation"}
        if (
            not isinstance(record, dict)
            or set(record) != required
            or type(record["schema_version"]) is not int
            or record["schema_version"] != 1
            or record["state"] not in ("active", "released")
            or type(record["generation"]) is not int
            or record["generation"] < 1
        ):
            raise GuardError("operation reservation has an unknown schema")
        for key in ("installation_id", "operation_id", "scope_id"):
            self._identifier(record[key], key)
        return record

    def read(self) -> dict | None:
        fd = self._locked()
        try:
            return self._read_unlocked()
        finally:
            os.close(fd)

    @staticmethod
    def _prove_empty(scope_id: str, scope_empty: Callable[[str], bool] | None) -> None:
        if scope_empty is None:
            raise GuardError("operation scope cannot be proven empty")
        try:
            empty = scope_empty(scope_id)
        except Exception as exc:
            raise GuardError("operation scope liveness is unknown") from exc
        if empty is not True:
            raise GuardError("operation scope is still active or unknown")

    def _write_unlocked(self, record: dict) -> None:
        payload = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
        temp = self.path.with_name(f".{self.path.name}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.fchmod(fd, 0o600)
                if os.fstat(fd).st_uid != self.owner_uid:
                    raise GuardError("temporary reservation has unexpected owner")
                view = memoryview(payload)
                while view:
                    view = view[os.write(fd, view) :]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(temp, self.path)
            dir_fd = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError as exc:
            raise GuardError("cannot persist operation reservation") from exc
        finally:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass

    def acquire(self, installation_id: str, operation_id: str, scope_id: str) -> dict:
        installation_id = self._identifier(installation_id, "installation ID")
        operation_id = self._identifier(operation_id, "operation ID")
        scope_id = self._identifier(scope_id, "operation scope ID")
        fd = self._locked(nonblocking=True)
        try:
            existing = self._read_unlocked()
            if existing and existing["installation_id"] != installation_id:
                raise GuardError("the target reservation belongs to another installation")
            if existing and existing["state"] == "active":
                raise GuardError("another or unfinished operation holds the target reservation")
            generation = (existing["generation"] + 1) if existing else 1
            record = {
                "schema_version": 1,
                "state": "active",
                "installation_id": installation_id,
                "operation_id": operation_id,
                "scope_id": scope_id,
                "generation": generation,
            }
            self._write_unlocked(record)
            return dict(record)
        finally:
            os.close(fd)

    def reconcile(
        self,
        installation_id: str,
        operation_id: str,
        generation: int,
        scope_empty: Callable[[str], bool] | None,
    ) -> dict:
        fd = self._locked()
        try:
            record = self._read_unlocked()
            if (
                record is None
                or record["state"] != "active"
                or record["installation_id"] != installation_id
                or record["operation_id"] != operation_id
                or type(generation) is not int
                or record["generation"] != generation
            ):
                raise GuardError("reservation owner or generation does not match")
            self._prove_empty(record["scope_id"], scope_empty)
            record["generation"] += 1
            self._write_unlocked(record)
            return dict(record)
        finally:
            os.close(fd)

    def release(
        self,
        installation_id: str,
        operation_id: str,
        generation: int,
        scope_empty: Callable[[str], bool] | None,
    ) -> None:
        fd = self._locked()
        try:
            record = self._read_unlocked()
            if (
                record is None
                or record["state"] != "active"
                or record["installation_id"] != installation_id
                or record["operation_id"] != operation_id
                or type(generation) is not int
                or record["generation"] != generation
            ):
                raise GuardError("reservation owner or generation does not match")
            self._prove_empty(record["scope_id"], scope_empty)
            record["state"] = "released"
            self._write_unlocked(record)
        finally:
            os.close(fd)
