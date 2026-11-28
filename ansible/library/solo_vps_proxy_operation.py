#!/usr/bin/python3
"""Private Ansible entry for the durable native proxy reservation."""

import base64
import os

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils import solo_vps_proxy_completion as completion
from ansible.module_utils import solo_vps_proxy_operation as operation
from ansible.module_utils.solo_vps_probe import IDENTIFIER, MAX_GENERATION


TICKET_KEYS = {"installation_id", "operation_id", "generation"}
BINDING_KEYS = {"mode", "admin_user", "checkpoint", "manifest_sha256"}
MAX_MANIFEST_BYTES = 64 * 1024


def _ticket(value):
    if not isinstance(value, dict) or set(value) != TICKET_KEYS:
        raise ValueError("invalid proxy operation ticket")
    installation = value["installation_id"]
    operation_id = value["operation_id"]
    generation = value["generation"]
    if not (
        isinstance(installation, str) and IDENTIFIER.fullmatch(installation)
        and isinstance(operation_id, str) and IDENTIFIER.fullmatch(operation_id)
        and type(generation) is int and 1 <= generation <= MAX_GENERATION
    ):
        raise ValueError("invalid proxy operation ticket")
    return installation, operation_id, generation


def _manifest(value, expected):
    if not isinstance(value, str) or not 0 < len(value) <= 4 * ((MAX_MANIFEST_BYTES + 2) // 3):
        raise ValueError("invalid proxy operation manifest")
    try:
        contents = base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise ValueError("invalid proxy operation manifest") from exc
    if (
        not 0 < len(contents) <= MAX_MANIFEST_BYTES
        or operation.sha256(contents) != expected
    ):
        raise ValueError("invalid proxy operation manifest")
    return contents


def dispatch(action, ticket, binding, manifest=None, *, check_mode=False):
    identity = _ticket(ticket)
    if not isinstance(binding, dict) or set(binding) != BINDING_KEYS:
        raise ValueError("invalid proxy operation binding")
    request = operation.canonical_request(binding)
    if check_mode:
        action = "observe"
    if action != "submit":
        return operation.ProxyOperation().handle(action, *identity, request=request)

    contents = _manifest(manifest, request["manifest_sha256"])
    if completion.SUPPORTED is not True:
        return {
            "changed": False,
            "state": "blocked",
            "execution_state": "unknown",
            "reason": "adapter-unavailable",
        }
    source = completion.__loader__.get_data(completion.__file__)
    worker = operation.worker_archive(adapter=source, resources={"manifest": contents})
    return operation.ProxyOperation().handle("submit", *identity, request=request, worker_source=worker)


def main():
    module = AnsibleModule(
        argument_spec={
            "action": {"type": "str", "choices": ["submit", "observe", "release"], "required": True},
            "ticket": {"type": "raw", "required": True, "no_log": True},
            "binding": {"type": "raw", "required": True, "no_log": True},
            "manifest": {"type": "raw", "no_log": True},
        },
        supports_check_mode=True,
    )
    if os.geteuid() != 0:
        module.fail_json(msg="root is required for the private proxy operation", changed=False)
    try:
        result = dispatch(**module.params, check_mode=module.check_mode)
    except (OSError, ValueError):
        module.fail_json(msg="the private proxy operation input or adapter could not be verified", changed=False)
    status = {
        "changed": result["changed"] is True,
        "state": result["state"],
        "execution_state": result["execution_state"],
    }
    if result.get("reason") == "adapter-unavailable":
        status["reason"] = "adapter-unavailable"
    module.exit_json(**status)


if __name__ == "__main__":
    main()
