"""Exclusive Stable-channel lease for a completed same-host installation."""

from contextlib import contextmanager
import os
from pathlib import Path
import re

if __package__:
    from ansible.module_utils import solo_vps_guard as guard, solo_vps_setup as setup
else:
    import solo_vps_guard as guard
    import solo_vps_setup as setup

JOB = "stable-job.json"
ACTIVE = "stable.json"
PLAN = re.compile(r"[0-9a-f]{64}")


def active_release(receipt, session, base, artifacts):
    """Expose only the validated, installed version and OCI identities to verification."""
    version = receipt["version"]
    if (receipt["schema"] != 1 or receipt["installation"] != session["installation_id"]
            or not PLAN.fullmatch(receipt["plan_id"]) or not guard.DIGEST.fullmatch(receipt["digest"])
            or not guard.DIGEST.fullmatch(receipt["image_id"])
            or not re.fullmatch("[a-f0-9]{40}", receipt["commit"])
            or receipt["artifacts"] != artifacts or base != session["identity"]["coolify"]
            or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version)
            or version.rsplit(".", 1)[0] != base.rsplit(".", 1)[0]
            or int(version.split(".")[-1]) <= int(base.split(".")[-1])):
        raise guard.GuardError()
    return {key: receipt[key] for key in ("version", "image_id", "digest")}


def unit(key):
    if not isinstance(key, str) or not PLAN.fullmatch(key):
        raise guard.GuardError()
    return f"solo-vps-platform-{key}.service"


def ticket(session, key, generation=1, predecessor=None):
    return guard.validate_reservation({
        "schema_version": 2, "operation_kind": "platform", "state": "active",
        "installation_id": session["installation_id"], "operation_id": key,
        "request_sha256": "sha256:" + key, "generation": generation, "predecessor_sha256": predecessor,
        "scope_id": unit(key),
    })


def in_scope(key):
    return Path("/proc/self/cgroup").read_text().strip() == "0::/system.slice/" + unit(key)


class Lease:
    def __init__(self, fd, path, owner, writable):
        self.fd, self.path, self.owner, self.writable = fd, path, owner, writable
        history = setup._history(fd, owner)
        if not (history and history["completed"] == "platform" and history["pending"] is None
                and (history["verification"] or {}).get("reason_code") == "OK"):
            raise guard.GuardError()
        self.session = history["session"]
        record = guard.read_reservation(fd, path.name, owner)
        self.job = self.read(JOB)
        self.active = self.read(ACTIVE)
        # A verified proxy release is a durable proof, not a live worker. Restore
        # that exact record when the temporary platform reservation ends.
        self.operation = record if record and record["state"] == "active" else None
        released = record if not self.operation else None
        self.previous = self.job.get("predecessor") if self.job else released
        if not self.operation and self.previous != released:
            raise guard.GuardError()
        if self.operation and (not self.job or self.operation != self.claim(self.job["id"])):
            raise guard.GuardBusy()

    def claim(self, key):
        if self.previous is None:
            return ticket(self.session, key)
        # A workstation registration has its own ID. Only a verified *terminal*
        # record can be parked. The new active ticket belongs to the wizard.
        digest = guard.predecessor_digest(self.fd, self.previous, self.owner)
        return ticket(self.session, key, self.previous["generation"] + 1, digest)

    def read(self, name):
        data = guard.read_private_json(self.fd, name, self.owner)
        if data is None and guard._exists(self.fd, name):
            raise guard.GuardError()
        return data

    def write(self, name, doc):
        if not self.writable:
            raise guard.GuardError()
        guard.write_private(self.fd, name, self.owner, guard.encode_json(doc))

    def begin(self, key, job):
        if self.job or self.operation or job["id"] != key:
            raise guard.GuardBusy()
        self.claim(key)  # Validate ownership and proof before writing a job.
        job = dict(job, predecessor=self.previous)
        self.write(JOB, job)
        self.job = job
        self.reserve(key)

    def reserve(self, key):
        claim = self.claim(key)
        if not self.job or self.job["id"] != key or self.operation not in (None, claim):
            raise guard.GuardBusy()
        if not self.operation:
            self.write(self.path.name, claim)
            self.operation = claim

    def advance(self, phase, **values):
        self.job = dict(self.job, phase=phase, **values)
        self.write(JOB, self.job)

    def finish(self, key, empty):
        if not (self.writable and self.job and self.job["phase"] == "verified"
                and self.job["id"] == key and self.operation == self.claim(key)
                and self.read(ACTIVE) == self.job["receipt"] and empty(unit(key)) is True):
            raise guard.GuardBusy()
        self._release()

    def cancel(self, key, empty):
        if not (self.writable and self.job and self.job["id"] == key
                and self.job["phase"] in ("reserved", "pulled", "checkpoint")
                and self.operation in (None, self.claim(key)) and empty(unit(key)) is True):
            raise guard.GuardBusy()
        self._release()

    def _release(self):
        if self.operation:
            if self.previous is None:
                os.unlink(self.path.name, dir_fd=self.fd)
                os.fsync(self.fd)
            else:
                self.write(self.path.name, self.previous)
        os.unlink(JOB, dir_fd=self.fd)
        os.fsync(self.fd)


@contextmanager
def lease(*, write=False, path=setup.PATH, owner=0):
    with guard._reservation_directory(path, owner) as (_, fd):
        with guard._reservation_lock(fd, path.name, owner, exclusive=write, create=False):
            yield Lease(fd, path, owner, write)
