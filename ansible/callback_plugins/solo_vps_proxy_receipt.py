"""Emit only the private proxy protocol result to the attached controller."""

import json

from ansible.plugins.callback import CallbackBase


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'stdout'
    CALLBACK_NAME = 'solo_vps_proxy_receipt'

    def v2_runner_on_ok(self, result):
        if result._task.name != 'Report the bounded proxy operation state':
            return
        response = result._result.get('msg')
        if isinstance(response, dict):
            fields = ('state', 'execution_state', 'outcome', 'generation', 'next_generation', 'checkpoint',
                      'version', 'operation_changed')
            projected = {field: response[field] for field in fields if field in response}
            self._display.display('SOLO_VPS_PROXY_OPERATION_JSON=' + json.dumps(projected, sort_keys=True))
