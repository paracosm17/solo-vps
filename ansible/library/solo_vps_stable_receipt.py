#!/usr/bin/python
"""Read an optional committed Stable receipt without activating it."""

import hashlib
import os
import platform

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils import solo_vps_stable as stable


def main():
    module = AnsibleModule(argument_spec={
        "base": {"type": "str", "required": True},
        "artifacts": {"type": "dict", "required": True},
    }, supports_check_mode=True)
    try:
        folder = stable.setup.PATH.parent
        selected = {}
        if any(os.path.lexists(folder / name) for name in (stable.ACTIVE, stable.JOB, stable.RECOVERED)):
            with stable.lease() as lease:
                if (lease.operation or lease.job or not lease.active
                        or not stable.setup.stable_system(lease.session, platform.freedesktop_os_release(),
                                                          platform.machine())
                        or lease.session["identity"]["machine"] != hashlib.sha256(stable.MACHINE.read_bytes()).hexdigest()):
                    raise stable.guard.GuardError()
                selected = stable.active_release(lease.active, lease.session, **module.params)
    except (OSError, ValueError, KeyError, TypeError):
        module.fail_json(msg="Проверьте план Stable на узле. Check the Stable plan on the host. 请在主机上检查 Stable 计划。")
    module.exit_json(changed=False, selected=selected)


if __name__ == "__main__":
    main()
