#!/usr/bin/python3
"""Ansible entry point for the internal Solo VPS executor probe."""

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.solo_vps_probe import DOCKER_TASK, TASK, Probe


def main():
    module = AnsibleModule(
        argument_spec={
            "action": {"type": "str", "choices": ["submit", "observe", "release"], "required": True},
            "installation_id": {"type": "str", "required": True, "no_log": True},
            "operation_id": {"type": "str", "required": True, "no_log": True},
            "generation": {"type": "raw", "required": True, "no_log": True},
            "task": {"type": "str", "choices": [TASK, DOCKER_TASK], "default": TASK},
            "image_id": {"type": "str", "no_log": True},
        },
        supports_check_mode=True,
    )
    action = "observe" if module.check_mode else module.params["action"]
    result = Probe(docker=module.params["task"] == DOCKER_TASK).handle(
        action, module.params["installation_id"], module.params["operation_id"], module.params["generation"],
        image_id=None if module.check_mode else module.params["image_id"],
    )
    module.exit_json(**result)


if __name__ == "__main__":
    main()
