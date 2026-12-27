#!/usr/bin/python3
"""Bind a worker play to the exact pending membership and the current boot."""
import hashlib
from pathlib import Path

from ansible.module_utils import solo_vps_guard as guard
from ansible.module_utils.basic import AnsibleModule


def verify(data):
    target = Path("/var/lib/solo-vps/operation-guard/reservation.json")
    with guard._reservation_directory(target, 0) as (_, fd):
        with guard._reservation_lock(fd, target.name, 0, exclusive=True, create=False):
            row = guard.read_private_json(fd, target.name, 0)
            return (row["schema"] == "solo-vps.worker.v1" and row["membership"] == data["membership"]
                    and row["pending"] == {
                        "stage": data["stage"], "code": data["revision"],
                        "boot": hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()).hexdigest(),
                        "owner": hashlib.sha256(data["capability"].encode()).hexdigest()})


def main():
    module = AnsibleModule(argument_spec={
        "stage": dict(required=True, choices=["prepare", "secure", "pause", "unpause", "retire"]),
        "membership": dict(required=True), "revision": dict(required=True),
        "capability": dict(required=True, no_log=True),
    }, supports_check_mode=True)
    try:
        if not module.check_mode and verify(module.params):
            module.exit_json(changed=False)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    module.fail_json(msg="A current Solo VPS worker claim is required")


if __name__ == "__main__":
    main()
