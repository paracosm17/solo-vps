#!/usr/bin/python3
"""Fail-closed read-only interlock for mutation entrypoints."""

from __future__ import annotations

from pathlib import Path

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


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(
        argument_spec={
            "mode": {"type": "str", "choices": ["gate", "observe", "first_install"], "default": "gate"},
        },
        supports_check_mode=True,
    )
    if module.params["mode"] == "first_install":
        from ansible.module_utils.solo_vps_setup import current_install_scope

        if current_install_scope():
            module.exit_json(changed=False, state="setup")
        module.fail_json(msg="first installation requires its exact reserved service", changed=False)
    if module.params["mode"] == "observe":
        result = read_state()
    else:
        try:
            result = inspect()
        except ValueError as exc:
            module.fail_json(msg=str(exc), changed=False)
    module.exit_json(changed=False, **result)


if __name__ == "__main__":
    main()
