#!/usr/bin/python3
"""Private Ansible entry for the durable native proxy reservation."""

import base64
import json
import os
import re

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils import solo_vps_proxy_completion as completion
from ansible.module_utils import solo_vps_proxy_operation as operation
from ansible.module_utils.solo_vps_probe import IDENTIFIER, MAX_GENERATION


TICKET_KEYS = {"installation_id", "operation_id", "generation"}
BINDING_KEYS = {"mode", "admin_user", "checkpoint", "manifest_sha256"}
MAX_MANIFEST_BYTES = 64 * 1024
RESOURCE_NAMES = {'upgrade', 'policy', 'release', 'docker', 'batch', 'bridge', 'networks'}


def _private_object(value):
    if not isinstance(value, str) or len(value) > 16384:
        raise ValueError('invalid private proxy operation input')
    result = json.loads(value, object_pairs_hook=operation.guard._unique_fields)
    if not isinstance(result, dict):
        raise ValueError('invalid private proxy operation input')
    return result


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


def dispatch(action, ticket, binding, manifest=None, bundle=None, predecessor=None, *, check_mode=False):
    identity = _ticket(ticket)
    if not isinstance(binding, dict) or set(binding) != BINDING_KEYS:
        raise ValueError("invalid proxy operation binding")
    request = operation.canonical_request(binding)
    if check_mode:
        action = "observe"
    if action == 'prepare':
        return operation.ProxyOperation().prepare(*identity[:2])
    if action not in {'submit', 'handoff'}:
        return operation.ProxyOperation().handle(action, *identity, request=request)

    contents = _manifest(manifest, request["manifest_sha256"])
    if completion.SUPPORTED is not True:
        return {
            "changed": False,
            "state": "blocked",
            "execution_state": "unknown",
            "reason": "adapter-unavailable",
        }
    if action == 'submit' and request['mode'] == 'resume':
        raise ValueError('guarded resume requires an exact predecessor')
    if (not isinstance(bundle, dict) or set(bundle) != RESOURCE_NAMES or
            any(not isinstance(value, str) or len(value) > 4 * operation.MAX_WORKER_BYTES for value in bundle.values())):
        raise ValueError('missing fixed native helper bundle')
    resources = {name: base64.b64decode(encoded, validate=True) for name, encoded in bundle.items()}
    source = completion.__loader__.get_data(completion.__file__)
    worker = operation.worker_archive(adapter=source, resources={**resources, "manifest": contents})
    options = {'predecessor': predecessor} if action == 'handoff' else {}
    return operation.ProxyOperation().handle(action, *identity, request=request, worker_source=worker, **options)


def main():
    module = AnsibleModule(
        argument_spec={
            "action": {"type": "str", "choices": ["prepare", "submit", "handoff", "observe", "release"], "required": True},
            # Redact each private JSON object as a whole. Recursive redaction
            # would erase shared fields in the bounded result, such as generation.
            "ticket": {"type": "str", "required": True, "no_log": True},
            "binding": {"type": "str", "required": True, "no_log": True},
            "manifest": {"type": "raw", "no_log": True},
            "bundle": {"type": "dict", "no_log": True},
            "predecessor": {"type": "str", "no_log": True},
        },
        supports_check_mode=True,
    )
    if os.geteuid() != 0:
        module.fail_json(msg="root is required for the private proxy operation", changed=False)
    try:
        arguments = dict(module.params)
        for name in ('ticket', 'binding', 'predecessor'):
            if arguments[name] is not None:
                arguments[name] = _private_object(arguments[name])
        result = dispatch(**arguments, check_mode=module.check_mode)
    except (OSError, ValueError, RecursionError):
        module.fail_json(msg="the private proxy operation input or adapter could not be verified", changed=False)
    status = {
        "changed": result["changed"] is True,
        "state": result["state"],
        "execution_state": result["execution_state"],
    }
    if result.get("reason") == "adapter-unavailable":
        status["reason"] = "adapter-unavailable"
    if result.get('outcome') in {'complete', 'checkpoint-interrupted', 'failed-before-dispatch'}:
        status['outcome'] = result['outcome']
        evidence = result.get('evidence', {})
        if re.fullmatch(operation.CHECKPOINT, evidence.get('checkpoint') or ''):
            status['checkpoint'] = evidence['checkpoint']
        if re.fullmatch(operation.VERSION, evidence.get('version') or ''):
            status['version'] = evidence['version']
        if type(evidence.get('changed')) is bool:
            status['operation_changed'] = evidence['changed']
    for field in ('generation', 'next_generation'):
        value = result.get(field)
        if type(value) is int and 1 <= value <= MAX_GENERATION:
            status[field] = value
    module.exit_json(**status)


if __name__ == "__main__":
    main()
