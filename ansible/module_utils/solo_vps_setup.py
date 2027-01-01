"""Same-host first installation only. Never adopt, expire or replay a writer."""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
import subprocess

if __package__:
    from ansible.module_utils import solo_vps_guard as guard
else:
    import solo_vps_guard as guard


PATH = Path("/var/lib/solo-vps/operation-guard/reservation.json")
HISTORY = "setup.json"
RECOVERED = "recovered.json"
STAGES = ("setup", "apply", "secure", "platform")
HEX = re.compile("[0-9a-f]{32}")
CHECKS = ("OK", "DNS_PENDING", "HTTPS_PENDING", "CHECK_VERIFY_SSH",
          "CHECK_VERIFY_COOLIFY", "CHECK_VERIFY", "CHECK_AUDIT")
UBUNTU = {"24.04": "noble", "26.04": "resolute"}
DEBIAN = {"schema": "solo-vps.system.v1", "distribution": "debian", "version": "13",
          "codename": "trixie", "architecture": "amd64"}


def debian_amd64():
    # A 64-bit kernel can still be running an i386 userspace.
    try:
        result = subprocess.run(["/usr/bin/dpkg", "--print-architecture"], check=True,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return False
    return result.stdout == b"amd64\n"


def target_system(info, machine):
    """Bind the actual guest. Keep the original Ubuntu identity bytes."""
    distro, version, codename = (info.get(k) for k in ("ID", "VERSION_ID", "VERSION_CODENAME"))
    if (distro == "ubuntu" and version in UBUNTU and UBUNTU[version] == codename
            and machine in ("x86_64", "aarch64")):
        return {"ubuntu": version}
    if (distro, version, codename, machine) == ("debian", "13", "trixie", "x86_64") and debian_amd64():
        return {"system": dict(DEBIAN)}
    return None


def recorded_system(identity):
    """Never silently choose between two conflicting OS records."""
    fields = {key: identity[key] for key in ("ubuntu", "system") if key in identity}
    if fields == {"system": DEBIAN} or any(fields == {"ubuntu": v} for v in UBUNTU):
        return fields
    return None


def amd64_profile(identity):
    """Canonical profile for a recorded identity, after a native amd64 check."""
    record = recorded_system(identity)
    if record is None:
        return None
    if "ubuntu" in record:
        return "ubuntu-" + record["ubuntu"] + "-amd64"
    return "debian-13-amd64"


def stable_system(session, info, machine):
    target = target_system(info, machine)
    if "recovery" in session:
        # A transient origin check uses True. An installed recovery carries the plan id.
        marker = session["recovery"]
        if marker is not True and not (isinstance(marker, str) and re.fullmatch("[a-f0-9]{64}", marker)):
            return False
    return (machine == "x86_64" and target is not None and ("ubuntu" not in target or debian_amd64())
            and target == recorded_system(session["identity"]))


class PendingInstall(guard.GuardBusy):
    """A reviewed identity for diagnosis only, never a permit to re-enter."""

    def __init__(self, completed, stage, unit):
        super().__init__()
        self.completed = completed
        self.stage = stage
        self.unit = unit


def _reservation(session, stage, operation_id):
    digest = guard.sha256(guard.encode_json([session, stage, operation_id]))
    return guard.validate_reservation({
        "schema_version": 2, "operation_kind": "setup", "state": "active",
        "installation_id": session["installation_id"], "operation_id": operation_id,
        "scope_id": f"solo-vps-setup-{digest[7:]}.service",
        "generation": 1, "predecessor_sha256": None, "request_sha256": digest,
    })


def _history(fd, owner):
    if guard._exists(fd, RECOVERED):
        raise guard.GuardError("recovered hosts have no first-install history")
    data = guard.read_private_json(fd, HISTORY, owner)
    if data is None and not guard._exists(fd, HISTORY):
        return None
    if not (
        isinstance(data, dict) and set(data) == {
            "schema_version", "session", "completed", "pending", "verification"
        }
        and type(data["schema_version"]) is int and data["schema_version"] == 1
        and isinstance(data["session"], dict)
        and HEX.fullmatch(str(data["session"].get("installation_id", "")))
        and data["completed"] in (None, *STAGES)
        and (data["pending"] is None or isinstance(data["pending"], dict))
    ):
        raise guard.GuardError("invalid first-install history")
    result = data["verification"]
    if result is not None and not (
        data["completed"] == "platform" and data["pending"] is None
        and isinstance(result, dict) and set(result) == {"reason_code", "checked_at"}
        and result["reason_code"] in CHECKS and isinstance(result["checked_at"], str)
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", result["checked_at"])
    ):
        raise guard.GuardError("invalid first-install verification")
    return data


def current_install_scope(path=PATH, owner=0):
    """Only the first-install task in the exact local systemd service may enter."""
    try:
        with guard._reservation_directory(path, owner) as (_, fd):
            with guard._reservation_lock(fd, path.name, owner):
                record = guard.read_reservation(fd, path.name, owner)
                if not record or record.get("operation_kind") != "setup":
                    return False
                state = _history(fd, owner)
                return bool(
                    state and state["completed"] == "secure"
                    and state["pending"] == record == _reservation(
                        state["session"], "platform", record["operation_id"]
                    )
                    and Path("/proc/self/cgroup").read_text().strip()
                    == "0::/system.slice/" + record["scope_id"]
                    and not os.path.lexists("/data/coolify")
                )
    except (guard.GuardError, OSError):
        return False


class FirstInstall:
    """Owner of the short-lived initial reservation and durable handoff.

    The target is also the controller. Only a virgin reservation slot can be
    borrowed. Neither released proxy predecessors nor interrupted writes can
    be reclaimed here. The outer SSH connection is not a completion receipt.
    """

    def __init__(self, path=PATH, owner=0):
        self.path = path
        self.owner = owner

    def inspect(self):
        try:
            with guard._reservation_directory(self.path, self.owner) as (_, fd):
                with guard._reservation_lock(fd, self.path.name, self.owner):
                    ticket = guard.read_reservation(fd, self.path.name, self.owner)
                    state = _history(fd, self.owner)
                    if ticket or (state and state["pending"] is not None):
                        if (ticket and state and ticket == state["pending"]
                                and ticket.get("operation_kind") == "setup"):
                            for previous, stage in zip((None, *STAGES), (*STAGES, "proxy")):
                                if (previous == state["completed"] and ticket == _reservation(
                                        state["session"], stage, ticket["operation_id"])):
                                    raise PendingInstall(previous, stage, ticket["scope_id"])
                        raise guard.GuardBusy()
                    return state
        except FileNotFoundError:
            if any(os.path.lexists(self.path.with_name(name)) for name in (self.path.name, HISTORY, RECOVERED)):
                raise guard.GuardError("incomplete target guard") from None
            return None

    def _save(self, fd, state):
        guard.write_private(fd, HISTORY, self.owner, guard.encode_json(state))

    @contextmanager
    def dashboard_change(self, previous):
        """Reserve the first native proxy restart. Lost or failed receipts stay pending."""
        if (previous["completed"] != "platform" or previous["pending"] is not None
                or (previous["verification"] or {}).get("reason_code") == "OK"):
            raise guard.GuardBusy()
        ticket = _reservation(previous["session"], "proxy", secrets.token_hex(16))
        pending = dict(previous, pending=ticket, verification=None)
        with guard._reservation_directory(self.path, self.owner) as (_, fd):
            with guard._reservation_lock(fd, self.path.name, self.owner, exclusive=True, create=False):
                if (guard.read_reservation(fd, self.path.name, self.owner) is not None
                        or _history(fd, self.owner) != previous):
                    raise guard.GuardBusy()
                self._save(fd, pending)
                guard.write_private(fd, self.path.name, self.owner, guard.encode_json(ticket))
            yield ticket["scope_id"]
            with guard._reservation_lock(fd, self.path.name, self.owner, exclusive=True, create=False, wait=True):
                if (guard.read_reservation(fd, self.path.name, self.owner) != ticket
                        or _history(fd, self.owner) != pending):
                    raise guard.GuardError("setup proxy reservation changed")
                self._save(fd, dict(previous, verification=None))
                os.unlink(self.path.name, dir_fd=fd)
                os.fsync(fd)

    def proxy_session(self):
        """Called only by the synchronous proxy service launched from the handoff."""
        with guard._reservation_directory(self.path, self.owner) as (_, fd):
            with guard._reservation_lock(fd, self.path.name, self.owner):
                ticket = guard.read_reservation(fd, self.path.name, self.owner)
                state = _history(fd, self.owner)
                if (not ticket or not state or state["completed"] != "platform" or state["pending"] != ticket
                        or ticket != _reservation(state["session"], "proxy", ticket["operation_id"])
                        or Path("/proc/self/cgroup").read_text().strip() != "0::/system.slice/" + ticket["scope_id"]):
                    raise guard.GuardBusy()
                return state["session"]

    def verified(self, previous, reason):
        if reason not in CHECKS or previous["completed"] != "platform":
            raise guard.GuardError("invalid verification phase")
        with guard._reservation_directory(self.path, self.owner) as (_, fd):
            with guard._reservation_lock(fd, self.path.name, self.owner, exclusive=True, create=False):
                if (guard.read_reservation(fd, self.path.name, self.owner) is not None
                        or _history(fd, self.owner) != previous):
                    raise guard.GuardBusy()
                result = {"checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "reason_code": reason}
                self._save(fd, dict(previous, verification=result))

    def run(self, session, stage, directory, user, validate, finish, output):
        """Validate both sides of a synchronous Make stage. No release on error."""
        index = STAGES.index(stage)
        previous = dict(schema_version=1, session=session, completed=STAGES[index - 1] if index else None,
                        pending=None, verification=None)
        ticket = _reservation(session, stage, secrets.token_hex(16))
        pending = dict(previous, pending=ticket)
        with guard._reservation_directory(self.path, self.owner, create=True) as (_, fd):
            with guard._reservation_lock(fd, self.path.name, self.owner, exclusive=True):
                if (guard.read_reservation(fd, self.path.name, self.owner) is not None
                        or _history(fd, self.owner) != (None if stage == "setup" else previous)):
                    raise guard.GuardBusy()
                validate()
                self._save(fd, pending)
                guard.write_private(fd, self.path.name, self.owner, guard.encode_json(ticket))

            command = [
                "/usr/bin/systemd-run", "--quiet", "--pipe", "--wait", "--collect",
                "--property=Type=exec", "--property=ExitType=cgroup", "--property=KillMode=control-group",
                "--unit=" + ticket["scope_id"], "--working-directory=" + str(directory),
                "--uid=" + user, "--setenv=HOME=" + str(directory.parent),
                "--setenv=DEBIAN_FRONTEND=noninteractive",
                "--setenv=SOLO_VPS_SETUP_OWNER=" + ticket["operation_id"],
            ]
            if stage == "platform":
                # Only this first-install play runs locally, in the reserved cgroup.
                # Access checks and SSH hardening still use real SSH connections.
                command += ["--setenv=ANSIBLE_TRANSPORT=local", "--setenv=SOLO_VPS_SETUP_PLATFORM=1"]
            if stage == "secure":
                command += [
                    "--setenv=SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY",
                    "--setenv=SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN",
                ]
            with output() as log:
                subprocess.run(
                    [*command, "/usr/bin/make", "--no-print-directory", stage], check=True,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
                )
            with guard._reservation_lock(fd, self.path.name, self.owner, exclusive=True, create=False, wait=True):
                if (guard.read_reservation(fd, self.path.name, self.owner) != ticket
                        or _history(fd, self.owner) != pending):
                    raise guard.GuardError("first-install reservation changed")
                finish()
                self._save(fd, dict(previous, completed=stage))
                os.unlink(self.path.name, dir_fd=fd)
                os.fsync(fd)
