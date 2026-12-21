#!/usr/bin/python
"""Read an optional committed Stable receipt without activating it."""

import os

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
                if lease.operation or lease.job or not lease.active:
                    raise stable.guard.GuardError()
                selected = stable.active_release(lease.active, lease.session, **module.params)
    except (OSError, ValueError, KeyError, TypeError):
        module.fail_json(msg="Stable update incomplete or identity changed. Inspect the Stable plan on the host.")
    module.exit_json(changed=False, selected=selected)


if __name__ == "__main__":
    main()
