"""Exclusive Stable-channel lease for a completed same-host installation."""

from contextlib import contextmanager
from ipaddress import IPv4Address
import os
from pathlib import Path
import platform
import re

if __package__:
    from ansible.module_utils import solo_vps_guard as guard, solo_vps_setup as setup
else:
    import solo_vps_guard as guard
    import solo_vps_setup as setup

JOB = "stable-job.json"
ACTIVE = "stable.json"
RECOVERED = setup.RECOVERED
PLAN = re.compile(r"[0-9a-f]{64}")
MACHINE = Path("/etc/machine-id")
HOST_KEY = Path("/etc/ssh/ssh_host_ed25519_key.pub")
# The only cold-move origin qualified here. Neither the backup nor a mutable
# Docker tag can extend this set. These are the Docker Hub linux/amd64 identities.
ORIGIN = {
    "version": "4.7.11",
    "digest": "sha256:4ed65f0c56f7e35a02059dd18d94ed9475cdfddda6fd05b778cbf456d1837002",
    "commit": "e6e6f7aed7ccf9a84bc61e77337ef068c500a4b4",
}
ORIGIN_IDS = {ORIGIN["digest"], "sha256:9ee837c825fcfa48bb0b95f9dce594ad12b966e6849078cc41b546e0ba94727c"}


def local_binding():
    machine = MACHINE.read_bytes()
    key = HOST_KEY.read_bytes().split()
    if (not re.fullmatch(rb"[a-f0-9]{32}\n?", machine) or machine.strip() == b"0"*32
            or len(key) < 2 or key[0] != b"ssh-ed25519"):
        raise guard.GuardError()
    return {"machine": guard.sha256(machine)[7:], "host_key": guard.sha256(key[1])[7:]}


def recovery_session(record):
    """Read a new local registration, never a restored setup or a fictitious update."""
    session, origin = recovery_evidence(record)
    if (any(session["identity"][k] != value for k, value in local_binding().items())
            or not on_system(session["identity"])):
        raise guard.GuardError()
    return session, origin


def on_system(identity):
    return setup.stable_system({"identity": identity}, platform.freedesktop_os_release(), platform.machine())


def recovery_version(identity):
    system = setup.recorded_system(identity)
    if not system:
        raise guard.GuardError()
    return 1 if system == {"ubuntu": "24.04"} else 2


def recovery_evidence(record):
    """Decode archived records without granting host authority or reading live identity."""
    plan = record["plan"]
    identity = plan["identity"]
    origin = plan["origin"]
    if not (
        set(record) == {"schema", "installation_id", "plan", "plan_id"}
        and type(record["schema"]) is int and record["schema"] == recovery_version(identity)
        and guard._matches(setup.HEX, record["installation_id"])
        and record["plan_id"] == guard.sha256(guard.encode_json(plan))[7:]
        and set(plan) == {"identity", "host", "admin", "domain", "edge", "connector", "origin",
                          "archive", "runtime", "controller", "source"}
        and all(guard._matches(PLAN, plan[k]) for k in ("archive", "runtime", "controller", "source"))
        and set(identity) == {*setup.recorded_system(identity), "machine", "host_key", "coolify", "manifest"}
        and identity["coolify"] == "4.7.10"
        and guard._matches(PLAN, identity["manifest"])
        and all(guard._matches(PLAN, identity[k]) for k in ('machine', 'host_key'))
        and str(IPv4Address(plan["host"])) == plan["host"]
        and guard._matches(guard.PROXY_ADMIN, plan["admin"]) and plan["admin"] != "root"
        and re.fullmatch(r"[a-z0-9.-]{3,253}", plan["domain"])
        and ((plan["edge"] == "direct" and plan["connector"] is None)
             or (plan["edge"] == "cloudflare-tunnel" and re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,126}", plan["connector"])))
        and set(origin) == {*ORIGIN, "image_id", "artifacts"}
        and all(origin[k] == v for k, v in ORIGIN.items()) and origin["image_id"] in ORIGIN_IDS
    ):
        raise guard.GuardError()
    session = {key: plan[key] for key in ("identity", "host", "admin", "domain", "edge", "connector")}
    session.update(installation_id=record["installation_id"], recovery=record["plan_id"])
    return session, dict(origin, schema=1, installation=session["installation_id"], recovery=session["recovery"])


def active_release(receipt, session, base, artifacts):
    """Expose only the validated, installed version and OCI identities to verification."""
    version = receipt["version"]
    if "recovery" in receipt:
        if ("recovery" not in session or receipt["recovery"] != session["recovery"]
                or "plan_id" in receipt or receipt["image_id"] not in ORIGIN_IDS
                or any(receipt[k] != v for k, v in ORIGIN.items())):
            raise guard.GuardError()
    elif (not guard._matches(PLAN, receipt["plan_id"])
          or ("recovery" in session and int(version.split(".")[-1]) <= 11)):
        raise guard.GuardError()
    if (type(receipt["schema"]) is not int or receipt["schema"] != 1
            or receipt["installation"] != session["installation_id"]
            or not guard.DIGEST.fullmatch(receipt["digest"])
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
        recovery = self.read(RECOVERED)
        self.active = self.read(ACTIVE)
        if recovery is not None:
            if guard._exists(fd, setup.HISTORY):
                raise guard.GuardError()
            self.session, origin = recovery_session(recovery)
            if self.active is None:
                self.active = origin
            elif "recovery" in self.active or self.active["installation"] != self.session["installation_id"]:
                raise guard.GuardError()
        else:
            history = setup._history(fd, owner)
            if not (history and history["completed"] == "platform" and history["pending"] is None
                    and (history["verification"] or {}).get("reason_code") == "OK"
                    and not {"recovery", "edge", "connector"}.intersection(history["session"])):
                raise guard.GuardError()
            self.session = history["session"]
        record = guard.read_reservation(fd, path.name, owner)
        self.job = self.read(JOB)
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
