"""Attach to the registered proxy controller on the Ansible control machine."""

import json
from pathlib import Path
import subprocess
import sys

from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    _requires_connection = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars or {})
        if self._task.check_mode:
            return {**result, 'skipped': True}
        args = self._task.args
        if (set(args) != {'mode', 'inventory', 'confirmation', 'checkpoint'}
                or any(not isinstance(value, str) or '\0' in value for value in args.values())):
            return {**result, 'failed': True, 'msg': 'Invalid proxy controller input.'}

        source = Path(__file__).resolve().parents[2]
        command = [sys.executable, '-E', '-B', '-m', 'scripts.proxy_operation_controller', args['mode'],
                   '--direct', '--inventory', args['inventory'], '--confirm', args['confirmation'],
                   '--checkpoint', args['checkpoint']]
        try:
            # Ansible workers may inherit non-blocking stdin; the nested
            # controller is noninteractive and must give its Ansible child
            # a blocking input descriptor that cannot consume operator input.
            completed = subprocess.run(command, cwd=source, stdin=subprocess.DEVNULL,
                                       capture_output=True, text=True)
        except OSError:
            return {**result, 'failed': True, 'msg': 'The registered proxy controller could not be started.'}
        try:
            evidence = json.loads(completed.stdout) if 0 < len(completed.stdout) <= 2048 else None
        except ValueError:
            evidence = None
        if isinstance(evidence, dict) and evidence.get('outcome') in {
            'complete', 'checkpoint-interrupted', 'failed-before-dispatch',
        }:
            result['evidence'] = {key: evidence[key] for key in ('outcome', 'version', 'checkpoint', 'operation_changed')
                                  if key in evidence}
        if completed.returncode or result.get('evidence', {}).get('outcome') != 'complete':
            return {**result, 'failed': True, 'msg': 'The registered proxy controller did not confirm completion.'}
        return {**result, 'changed': evidence.get('operation_changed') is True}
