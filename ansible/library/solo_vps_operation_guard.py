#!/usr/bin/python3
"""Fail-closed read-only interlock for mutation entrypoints."""

from __future__ import annotations

import hashlib
from pathlib import Path
import platform

from ansible.module_utils.solo_vps_guard import read_state as read_guard_state

DEFAULT_PATH = "/var/lib/solo-vps/operation-guard/reservation.json"


def read_state(path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Read a sanitized state enum without exposing reservation identity."""
    return {"state": read_guard_state(Path(path), owner_uid)}


def inspect(path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Mutation gate: block on active or unknown state, even for claimed owners."""
    result = read_state(path, owner_uid=owner_uid)
    if result["state"] in {"active", "unknown"}:
        raise ValueError("target operation reservation is active or cannot be verified")
    return result


def baseline(path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Protect pre-platform plays, including the SSH legs of guided setup."""
    from ansible.module_utils import solo_vps_guard as guard
    from ansible.module_utils import solo_vps_setup as setup

    target = Path(path)
    state = read_state(path, owner_uid=owner_uid)["state"]
    if state in ("empty", "released"):
        return state
    if state == "active":
        with guard._reservation_directory(target, owner_uid) as (_, fd):
            with guard._reservation_lock(fd, target.name, owner_uid):
                ticket = guard.read_reservation(fd, target.name, owner_uid)
                history = setup._history(fd, owner_uid)
                if (ticket and history and ticket.get("operation_kind") == "setup"
                        and history["pending"] == ticket and history["completed"] in ("setup", "apply")):
                    return "setup"
    raise ValueError("Single-host play blocked by membership or another operation")


def stable_identity(base, path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Return only the installed OCI identity, never the receipt or setup session."""
    from ansible.module_utils import solo_vps_stable as stable

    reservation = Path(path)
    try:
        for name in (stable.ACTIVE, stable.JOB, stable.RECOVERED):
            try:
                reservation.with_name(name).lstat()
                break
            except FileNotFoundError:
                continue
        else:
            return None
        with stable.lease(path=reservation, owner=owner_uid) as lease:
            # A crash can leave the job on disk before reservation or after release.
            if lease.operation or lease.job is not None:
                return "pending"
            identity = lease.session["identity"]
            os_info = platform.freedesktop_os_release()
            if (not lease.active or type(lease.active["schema"]) is not int
                    or os_info.get("ID") != "ubuntu" or os_info.get("VERSION_ID") != "24.04"
                    or identity["ubuntu"] != "24.04" or identity["manifest"] != base["manifest_sha256"]
                    or identity["machine"] != hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()):
                return "invalid"
            return stable.active_release(lease.active, lease.session, base["version"], base["artifacts"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "invalid"


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(
        argument_spec={
            "mode": {"type": "str", "choices": ["gate", "observe", "first_install", "baseline"], "default": "gate"},
            "stable_base": {"type": "dict"},
        },
        supports_check_mode=True,
    )
    if module.params["mode"] == "baseline":
        try:
            state = baseline()
        except (ValueError, OSError):
            module.fail_json(msg="Single-host play blocked by membership or another operation", changed=False)
        module.exit_json(changed=False, state=state)
    if module.params["mode"] == "first_install":
        from ansible.module_utils.solo_vps_setup import current_install_scope

        if current_install_scope():
            module.exit_json(changed=False, state="setup")
        module.fail_json(msg="first installation requires its exact reserved service", changed=False)
    if module.params["mode"] == "observe":
        result = read_state()
        if module.params["stable_base"] is not None and result["state"] in ("empty", "released"):
            result["stable"] = stable_identity(module.params["stable_base"])
    else:
        try:
            result = inspect()
        except ValueError as exc:
            module.fail_json(msg=str(exc), changed=False)
    module.exit_json(changed=False, **result)


if __name__ == "__main__":
    main()
