#!/usr/bin/python3
"""Target guard observations and durable standalone Ansible writer claims."""

from __future__ import annotations

import hashlib
import os
import secrets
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


def baseline(path=DEFAULT_PATH, *, owner_uid=0, setup_owner="", finish=None, recover=None, check=False):
    """Keep a random capability through handler completion. Never expire by timeout."""
    from ansible.module_utils import solo_vps_guard as guard
    from ansible.module_utils import solo_vps_setup as setup

    target = Path(path)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if not guard.BOOT_ID.fullmatch(boot):
        raise guard.GuardError()
    if check:
        inspect(path, owner_uid=owner_uid)
        return None
    with guard._reservation_directory(target, owner_uid, create=finish is None and recover is None) as (_, fd):
        with guard._reservation_lock(fd, target.name, owner_uid, exclusive=True, play_transition=True,
                                     create=finish is None and recover is None):
            ticket = guard.read_reservation(fd, target.name, owner_uid)
            name = guard.PLAY_WRITER
            current = guard.read_private_json(fd, name, owner_uid)
            if finish is not None or recover is not None:
                if (not isinstance(current, dict) or set(current) != {"boot", "owner", "reservation"}
                        or not guard.BOOT_ID.fullmatch(str(current["boot"]))
                        or not guard.DIGEST.fullmatch(str(current["owner"]))
                        or current["reservation"] != guard.sha256(guard.encode_json(ticket))):
                    raise guard.GuardError()
                if recover is not None:
                    if current["boot"] == boot or guard.sha256(guard.encode_json(current)) != recover:
                        raise guard.GuardBusy()
                    if ticket and ticket["state"] != "released":
                        # A reboot proves the child has exited. Preserve the
                        # parent setup intent for its dedicated recovery path.
                        history = setup._history(fd, owner_uid)
                        if not (ticket["operation_kind"] == "setup" and history and history["pending"] == ticket
                                and history["completed"] in ("setup", "apply")):
                            raise guard.GuardBusy()
                elif current["boot"] != boot or current["owner"] != guard.sha256(finish.encode()):
                    raise guard.GuardBusy()
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)
                return None
            if guard._exists(fd, name):
                raise guard.GuardBusy()
            if ticket and ticket["state"] == "active":
                history = setup._history(fd, owner_uid)
                if not (history and ticket["operation_kind"] == "setup"
                        and setup_owner == ticket["operation_id"] and history["pending"] == ticket
                        and history["completed"] in ("setup", "apply")):
                    raise guard.GuardBusy()
                # The SSH children run outside the parent's cgroup. Hold our
                # own claim too, so the parent cannot release during a child.
                scope = Path("/sys/fs/cgroup/system.slice") / ticket["scope_id"]
                if "populated 1" not in (scope / "cgroup.events").read_text().splitlines():
                    raise guard.GuardBusy()
            elif setup_owner:
                raise guard.GuardBusy()
            token = secrets.token_hex(32)
            claim = dict(boot=boot, owner=guard.sha256(token.encode()),
                         reservation=guard.sha256(guard.encode_json(ticket)))
            guard.write_private(fd, name, owner_uid, guard.encode_json(claim))
            return token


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
            if "recovered_controller" in base:
                recovered = lease.read(stable.RECOVERED)
                if (not recovered or "recovery" in (lease.active or {}) or lease.previous
                        or set(os.listdir(lease.fd)) != {stable.ACTIVE, stable.RECOVERED,
                                                        "." + reservation.name + ".lock"}
                        or recovered["plan"]["controller"] != base["recovered_controller"]):
                    return "invalid"
            identity = lease.session["identity"]
            os_info = platform.freedesktop_os_release()
            version_id = os_info.get("VERSION_ID")
            if (not lease.active or type(lease.active["schema"]) is not int
                    or os_info.get("ID") != "ubuntu" or version_id not in ("24.04", "26.04")
                    or os_info.get("VERSION_CODENAME") != {"24.04": "noble", "26.04": "resolute"}[version_id]
                    or platform.machine() != "x86_64" or identity.get("ubuntu") != version_id
                    or ("recovery" in lease.session and version_id != "24.04")
                    or identity["manifest"] != base["manifest_sha256"]
                    or identity["machine"] != hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()):
                return "invalid"
            return stable.active_release(lease.active, lease.session, base["version"], base["artifacts"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "invalid"


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(
        argument_spec={
            "mode": {"type": "str", "choices": ["gate", "observe", "first_install", "baseline", "finish", "recover_play"], "default": "gate"},
            "setup_owner": {"type": "str", "no_log": True, "default": ""},
            "capability": {"type": "str", "no_log": True},
            "receipt": {"type": "str"},
            "stable_base": {"type": "dict"},
        },
        supports_check_mode=True,
    )
    mode = module.params["mode"]
    if mode in ("baseline", "finish", "recover_play"):
        try:
            if mode == "finish" and not module.params["capability"] or mode == "recover_play" and not module.params["receipt"]:
                raise ValueError()
            token = baseline(setup_owner=module.params["setup_owner"], check=module.check_mode,
                             finish=module.params["capability"] if mode == "finish" else None,
                             recover=module.params["receipt"] if mode == "recover_play" else None)
        except (ValueError, OSError):
            module.fail_json(msg="Single-host play blocked by membership or another operation", changed=False)
        module.exit_json(changed=False, lease=token)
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
