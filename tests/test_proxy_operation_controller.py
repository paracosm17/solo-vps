"""Exercise the controller transaction with a scripted private target protocol."""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import proxy_operation_controller as controller
from tests.test_operator_executor import ANSIBLE, REPOSITORY


CHECKPOINT = '/var/lib/solo-vps/checkpoints/proxy-proven'
SCOPE = {'installation_id': 'a' * 32, 'source_commit': 'b' * 40}
BINDING = {
    'mode': 'upgrade', 'admin_user': 'ops', 'checkpoint': None, 'manifest_sha256': 'sha256:' + 'c' * 64,
}


def result(state, execution='unknown', *, generation=7, **fields):
    return {'state': state, 'execution_state': execution, 'generation': generation, **fields}


class ProxyOperationControllerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'proxy-operation.json'

    def run_operation(self, rpc, binding=None, scope=None):
        return controller.run_operation(self.path, scope or SCOPE, binding or BINDING, rpc, sleep=Mock())

    def test_disconnect_preserves_exact_ticket_and_release_waits_for_stopped(self):
        rpc = Mock(side_effect=[result('ready', generation=None, next_generation=7), controller.ControllerError('lost')])
        with self.assertRaisesRegex(controller.ControllerError, 'lost'):
            self.run_operation(rpc)
        ticket = rpc.call_args_list[1].args[1]
        self.assertEqual(ticket['generation'], 7)
        self.assertNotEqual(ticket['operation_id'], SCOPE['installation_id'])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

        retry = Mock(side_effect=[
            result('terminal', 'running', outcome='complete'),
            result('terminal', 'stopped', outcome='complete'),
            result('released', 'stopped', outcome='complete'),
        ])
        self.assertEqual(self.run_operation(retry)['outcome'], 'complete')
        self.assertEqual([call.args[0] for call in retry.call_args_list], ['submit', 'observe', 'release'])
        self.assertTrue(all(call.args[1] == ticket for call in retry.call_args_list))

        repeated = Mock(return_value=result('released', 'stopped', outcome='complete'))
        self.run_operation(repeated)
        repeated.assert_called_once_with('observe', ticket, BINDING, None)

    def test_changed_scope_cannot_claim_an_unresolved_local_ticket(self):
        rpc = Mock(side_effect=[result('ready', generation=None, next_generation=7), controller.ControllerError('lost')])
        with self.assertRaises(controller.ControllerError):
            self.run_operation(rpc)
        blocked = Mock()
        with self.assertRaises(controller.ControllerError):
            self.run_operation(blocked, scope={**SCOPE, 'source_commit': 'd' * 40})
        blocked.assert_not_called()

    def test_only_matching_stopped_checkpoint_can_handoff(self):
        interrupted = result('checkpoint-interrupted', 'stopped', outcome='checkpoint-interrupted', checkpoint=CHECKPOINT)
        rpc = Mock(side_effect=[result('ready', generation=None, next_generation=7), interrupted])
        self.assertEqual(self.run_operation(rpc), interrupted)
        ticket = rpc.call_args.args[1]

        wrong = Mock(return_value=interrupted)
        with self.assertRaises(controller.ControllerError):
            self.run_operation(wrong, {**BINDING, 'mode': 'rollback', 'checkpoint': CHECKPOINT + '-other'})
        self.assertEqual([call.args[0] for call in wrong.call_args_list], ['observe'])

        rollback = Mock(side_effect=[interrupted, result('pending', generation=8),
                                    result('terminal', 'stopped', generation=8, outcome='complete'),
                                    result('released', 'stopped', generation=8, outcome='complete')])
        self.run_operation(rollback, {**BINDING, 'mode': 'rollback', 'checkpoint': CHECKPOINT})
        self.assertEqual([call.args[0] for call in rollback.call_args_list], ['observe', 'handoff', 'observe', 'release'])
        _, successor, bound_request, predecessor = rollback.call_args_list[1].args
        self.assertEqual(predecessor, {**ticket, 'request': BINDING})
        self.assertEqual(successor['generation'], 8)
        self.assertEqual(bound_request['checkpoint'], CHECKPOINT)
        self.assertNotEqual(successor['operation_id'], ticket['operation_id'])

    def test_wrong_generation_and_unqualified_admission_never_release_or_submit(self):
        rejected = Mock(return_value=result('blocked', generation=None))
        with self.assertRaises(controller.ControllerError):
            self.run_operation(rejected)
        self.assertEqual([call.args[0] for call in rejected.call_args_list], ['prepare'])
        self.assertFalse(self.path.exists())

        wrong = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                                  result('terminal', 'stopped', generation=9, outcome='complete')])
        with self.assertRaises(controller.ControllerError):
            self.run_operation(wrong)
        self.assertEqual([call.args[0] for call in wrong.call_args_list], ['prepare', 'submit'])

    def test_interrupted_handoff_retries_the_same_successor_and_predecessor(self):
        interrupted = result('checkpoint-interrupted', 'stopped', outcome='checkpoint-interrupted', checkpoint=CHECKPOINT)
        self.run_operation(Mock(side_effect=[result('ready', generation=None, next_generation=7), interrupted]))
        request = {**BINDING, 'mode': 'resume'}
        lost = Mock(side_effect=[interrupted, controller.ControllerError('lost second connection')])
        with self.assertRaisesRegex(controller.ControllerError, 'lost second connection'):
            self.run_operation(lost, request)
        unadmitted = Mock(return_value=result('unadmitted', 'stopped', generation=8))
        with self.assertRaises(controller.ControllerError):
            self.run_operation(unadmitted, request)
        self.assertEqual(unadmitted.call_args_list, [lost.call_args_list[1]])
        retry = Mock(side_effect=[result('terminal', 'stopped', generation=8, outcome='complete'),
                                  result('released', 'stopped', generation=8, outcome='complete')])
        self.run_operation(retry, request)
        self.assertEqual(retry.call_args_list[0], lost.call_args_list[1])
        self.assertEqual(retry.call_args_list[1].args[0], 'release')

    def test_unavailable_terminal_evidence_leaves_ticket_for_exact_retry(self):
        rpc = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                               result('unknown', generation=7), result('blocked', generation=7)])
        with self.assertRaises(controller.ControllerError):
            self.run_operation(rpc)
        self.assertEqual([call.args[0] for call in rpc.call_args_list], ['prepare', 'submit', 'observe'])
        self.assertTrue(self.path.exists())

    def test_preflight_failure_leaves_a_new_ticket_unpublished(self):
        rpc = Mock(return_value=result('ready', generation=None, next_generation=7))
        preflight = Mock(side_effect=controller.ControllerError('unsafe ingress'))
        with self.assertRaisesRegex(controller.ControllerError, 'unsafe ingress'):
            controller.run_operation(self.path, SCOPE, BINDING, rpc, preflight=preflight)
        self.assertEqual([call.args[0] for call in rpc.call_args_list], ['prepare'])
        self.assertFalse(self.path.exists())

    def test_new_invocation_can_retry_a_released_failure_before_dispatch(self):
        failed = {'outcome': 'failed-before-dispatch'}
        first = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                                  result('terminal', 'stopped', **failed), result('released', 'stopped', **failed)])
        self.assertEqual(self.run_operation(first)['outcome'], 'failed-before-dispatch')
        self.assertEqual([call.args[0] for call in first.call_args_list], ['prepare', 'submit', 'release'])
        old_ticket = first.call_args.args[1]

        retry = Mock(side_effect=[result('released', 'stopped', **failed), result('ready', generation=None, next_generation=8),
                                  result('terminal', 'stopped', generation=8, outcome='complete'),
                                  result('released', 'stopped', generation=8, outcome='complete')])
        self.assertEqual(self.run_operation(retry)['outcome'], 'complete')
        self.assertEqual([call.args[0] for call in retry.call_args_list], ['observe', 'prepare', 'submit', 'release'])
        self.assertEqual(retry.call_args_list[0].args[1], old_ticket)
        self.assertNotEqual(retry.call_args_list[2].args[1]['operation_id'], old_ticket['operation_id'])

    def test_new_source_can_start_the_same_mode_after_verified_release(self):
        first = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                                  result('terminal', 'stopped', outcome='complete'),
                                  result('released', 'stopped', outcome='complete')])
        self.run_operation(first)
        updated = Mock(side_effect=[result('ready', generation=None, next_generation=8),
                                    result('terminal', 'stopped', generation=8, outcome='complete'),
                                    result('released', 'stopped', generation=8, outcome='complete')])
        self.run_operation(updated, scope={**SCOPE, 'source_commit': 'd' * 40})
        self.assertEqual([call.args[0] for call in updated.call_args_list], ['prepare', 'submit', 'release'])

    def test_admission_race_replaces_only_an_exact_unadmitted_fresh_ticket(self):
        busy = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                                 result('unadmitted', 'stopped'), result('blocked', generation=None)])
        with self.assertRaises(controller.ControllerError):
            self.run_operation(busy)
        self.assertEqual([call.args[0] for call in busy.call_args_list], ['prepare', 'submit', 'prepare'])
        original = busy.call_args_list[1].args[1]
        self.assertEqual(controller._read_record(self.path)['ticket'], original)

        retry = Mock(side_effect=[result('unadmitted', 'stopped'), result('ready', generation=None, next_generation=8),
                                  result('terminal', 'stopped', generation=8, outcome='complete'),
                                  result('released', 'stopped', generation=8, outcome='complete')])
        self.assertEqual(self.run_operation(retry)['outcome'], 'complete')
        self.assertEqual([call.args[0] for call in retry.call_args_list], ['submit', 'prepare', 'submit', 'release'])
        self.assertEqual(retry.call_args_list[0].args[1], original)
        replacement = retry.call_args_list[2].args[1]
        self.assertNotEqual(replacement['operation_id'], original['operation_id'])
        self.assertEqual(replacement['generation'], 8)

    def test_no_replacement_without_exact_stopped_nonadmission(self):
        first = Mock(side_effect=[result('ready', generation=None, next_generation=7),
                                  result('unadmitted', 'running')])
        with self.assertRaises(controller.ControllerError):
            self.run_operation(first)
        self.assertEqual([call.args[0] for call in first.call_args_list], ['prepare', 'submit'])
        ticket = controller._read_record(self.path)['ticket']
        for response in (result('unadmitted', 'stopped', generation=8), result('blocked'), result('unknown', generation=None)):
            with self.subTest(response=response):
                retry = Mock(return_value=response)
                with self.assertRaises(controller.ControllerError):
                    self.run_operation(retry)
                retry.assert_called_once_with('submit', ticket, BINDING, None)

    def test_guarded_staging_parent_ignores_ambient_tmpdir(self):
        from scripts import operator_installation, operator_observation, operator_release

        fixture = self.path.parent
        config = fixture / 'config.json'
        config.write_text(json.dumps({'admin': {'user': 'ops'}, 'server': {}}))
        registered = {'source': str(controller.SOURCE), 'playbook': '/checked/toolchain/ansible-playbook',
                      'collections': '/checked/toolchain/ansible-collections', 'ssh_host_pin': {'key': 'pin'},
                      'installation_id': SCOPE['installation_id'], 'target_binding': 'static-target',
                      'config': str(config), 'inventory': '/checked/hosts.yml', 'pending_operation_id': None,
                      'release': {'commit': SCOPE['source_commit'], 'manifest_sha256': 'c' * 64}}
        target = SimpleNamespace(binding='static-target')
        args = SimpleNamespace(config=None, inventory=None, playbook=None, collections=None, mode='upgrade', checkpoint='')

        def calls(_, __, ___, temporary):
            self.assertEqual(temporary.parent, Path('/tmp'))
            self.assertEqual(temporary.stat().st_mode & 0o777, 0o700)
            return Mock(), Mock()

        with (patch.dict(os.environ, {'TMPDIR': str(fixture)}), patch.object(tempfile, 'tempdir', None),
              patch.object(operator_installation, 'settings', return_value=(fixture, {})),
              patch.object(operator_installation, 'installation_lock', return_value=nullcontext()),
              patch.object(operator_installation, 'load', return_value=registered),
              patch.object(operator_installation, 'target_settings', return_value=target),
              patch.object(operator_installation, 'owned_path', side_effect=lambda path, **_: path),
              patch.object(operator_observation, 'validate_controller_paths'),
              patch.object(operator_release, 'registered_manifest'),
              patch.object(controller, '_guarded_calls', side_effect=calls),
              patch.object(controller, 'run_operation', return_value='ran')):
            self.assertEqual(controller._guarded(args), 'ran')

    def test_guarded_transport_uses_a_private_inventory_and_drops_ambient_ansible_overrides(self):
        fixture = self.path.parent
        registered = {'source': str(REPOSITORY), 'playbook': '/checked/toolchain/ansible-playbook',
                      'collections': '/checked/toolchain/ansible-collections', 'ssh_host_pin': {'key': 'registered-pin'}}
        target = SimpleNamespace(inventory='all:\n  hosts:\n    solo_vps:\n      ansible_host: pinned.invalid\n')
        receipt = result('ready', generation=None, next_generation=7)
        subprocess_result = SimpleNamespace(returncode=0, stdout=controller.RECEIPT_PREFIX + json.dumps(receipt))
        with (patch.dict(os.environ, {'ANSIBLE_SSH_ARGS': 'unsafe', 'ANSIBLE_STDOUT_CALLBACK': 'unsafe'}),
              patch.object(controller.subprocess, 'run', return_value=subprocess_result) as child):
            rpc, preflight = controller._guarded_calls(registered, target, {'admin': {'user': 'ops'}}, fixture)
            self.assertEqual(rpc('prepare', controller._ticket(SCOPE['installation_id'], 1), BINDING, None), receipt)
            rpc_process = child.call_args
            self.assertEqual((fixture / 'proxy-private.json').stat().st_mode & 0o777, 0o600)
            self.assertEqual(rpc_process.args[0][0], registered['playbook'])
            self.assertEqual(rpc_process.args[0][-1], '@' + str(fixture / 'proxy-private.json'))
            self.assertIn('StrictHostKeyChecking=yes', rpc_process.kwargs['env']['ANSIBLE_SSH_ARGS'])
            self.assertNotIn('unsafe', str(rpc_process.kwargs['env']))
            self.assertEqual((fixture / 'inventory.yml').read_text(), target.inventory)
            self.assertIn('registered-pin', next(fixture.glob('known_hosts-*')).read_text())
            preflight()
            self.assertTrue(child.call_args.args[0][-3].endswith('/proxy-controller-preflight.yml'))


class ProxyPublicRoutingTests(unittest.TestCase):
    def test_stock_make_mutations_use_the_legacy_playbook_after_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            for relative in ('Makefile', controller.ADAPTER, 'scripts/proxy_operation_controller.py',
                             'config/config.example.yml', 'ansible/inventories/example/hosts.yml'):
                destination = fixture / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPOSITORY / relative, destination)
            adapter = fixture / controller.ADAPTER
            adapter.write_text(adapter.read_text().replace('SUPPORTED = True', 'SUPPORTED = False'))
            fake_ansible = fixture / 'ansible-playbook'
            fake_ansible.write_text('#!' + sys.executable + '\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')
            fake_ansible.chmod(0o700)
            common = [f'ANSIBLE_PLAYBOOK={fake_ansible}', 'CONFIG=config/config.example.yml',
                      'INVENTORY=ansible/inventories/example/hosts.yml']
            for suffix in ('', '-resume', '-rollback'):
                with self.subTest(suffix=suffix):
                    run = subprocess.run(
                        ['make', '--no-print-directory', 'proxy-upgrade' + suffix, *common,
                         f'PROXY_UPGRADE_CONFIRM={controller.CONFIRMATION}', f'PROXY_UPGRADE_CHECKPOINT={CHECKPOINT}'],
                        cwd=fixture, capture_output=True, check=True, text=True, timeout=10,
                    )
                    args = json.loads(run.stdout)
                    self.assertIn('ansible/playbooks/proxy-upgrade.yml', args)
                    variables = json.loads(args[-1])
                    self.assertEqual(variables['solo_vps_proxy_mode'], suffix.removeprefix('-') or 'upgrade')
                    self.assertEqual(variables['solo_vps_proxy_checkpoint'], CHECKPOINT)

            denied = subprocess.run(['make', '--no-print-directory', 'proxy-upgrade', *common,
                                     'PROXY_UPGRADE_CONFIRM='], cwd=fixture,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(denied.returncode, 2)
            self.assertEqual(denied.stdout, '')

    @unittest.skipUnless(ANSIBLE, 'Ansible is required to exercise the direct proxy entry')
    def test_qualified_direct_entry_calls_the_guarded_controller_without_legacy_remote_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            ansible = fixture / 'ansible'
            shutil.copytree(REPOSITORY / 'ansible', ansible, ignore=shutil.ignore_patterns('__pycache__'))
            adapter = fixture / controller.ADAPTER
            adapter.write_text(adapter.read_text().replace('SUPPORTED = False', 'SUPPORTED = True'))
            scripts = fixture / 'scripts'
            scripts.mkdir()
            (scripts / 'proxy_operation_controller.py').write_text(
                'import json, os, stat, sys\nfrom pathlib import Path\n'
                'assert os.get_blocking(0), "nested Ansible requires blocking stdin"\n'
                'assert stat.S_ISCHR(os.fstat(0).st_mode) and os.read(0, 1) == b"", "stdin must be closed to input"\n'
                'Path("attached.json").write_text(json.dumps(sys.argv[1:]))\n'
                'print(json.dumps({"outcome": "complete", "operation_changed": False}))\n'
            )
            inventory = fixture / 'inventory.yml'
            inventory.write_text('all:\n  hosts:\n    sample:\n      ansible_host: fake-target.invalid\n')
            command = [ANSIBLE, '-i', str(inventory), str(ansible / 'playbooks/proxy-upgrade.yml'), '-e',
                       json.dumps({'solo_vps_proxy_mode': 'rollback', 'solo_vps_proxy_confirm': controller.CONFIRMATION,
                                   'solo_vps_proxy_checkpoint': CHECKPOINT, 'solo_vps_proxy_source_qualified': False,
                                   'ansible_host': 'different.invalid', 'ansible_connection': 'ssh',
                                   'ansible_python_interpreter': '/untrusted/remote-python'})]
            environment = {**os.environ, 'ANSIBLE_CONFIG': str(ansible / 'ansible.cfg'),
                           'ANSIBLE_STDOUT_CALLBACK': 'default', 'PYTHONDONTWRITEBYTECODE': '1'}
            attached = fixture / 'attached.json'
            for name in ('sample', 'localhost'):
                with self.subTest(inventory_name=name):
                    inventory.write_text(f'all:\n  hosts:\n    {name}:\n      ansible_host: fake-target.invalid\n'
                                         '      ansible_connection: ssh\n')
                    result = subprocess.run(command, cwd=fixture, env=environment, capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(json.loads(attached.read_text()), ['rollback', '--direct', '--inventory', str(inventory),
                                                                       '--confirm', controller.CONFIRMATION,
                                                                       '--checkpoint', CHECKPOINT])
                    attached.unlink()
            checked = subprocess.run([*command, '--check'], cwd=fixture, env=environment,
                                     capture_output=True, text=True, timeout=20)
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertFalse(attached.exists())

    @unittest.skipUnless(ANSIBLE, 'Ansible is required to exercise the private proxy callback')
    def test_callback_emits_only_bounded_fields_with_native_ansible_types(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            playbook = fixture / 'response.yml'
            playbook.write_text('''---
- name: Report a local fixture
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Report unrelated content
      ansible.builtin.debug:
        msg: private-other-task
    - name: Report the bounded proxy operation state
      ansible.builtin.debug:
        msg:
          state: ready
          execution_state: unknown
          next_generation: 7
          checkpoint: "{{ none }}"
          operation_changed: false
          unrelated_field: private-receipt-field
''')
            environment = {**os.environ, 'ANSIBLE_CONFIG': str(REPOSITORY / 'ansible/ansible.cfg'),
                           'ANSIBLE_CALLBACK_PLUGINS': str(REPOSITORY / 'ansible/callback_plugins'),
                           'ANSIBLE_STDOUT_CALLBACK': 'solo_vps_proxy_receipt', 'PYTHONDONTWRITEBYTECODE': '1'}
            completed = subprocess.run([ANSIBLE, '-i', 'localhost,', '-c', 'local', str(playbook)], cwd=fixture,
                                       env=environment, capture_output=True, text=True, check=True, timeout=20)
            self.assertNotIn('private-', completed.stdout)
            self.assertEqual(controller._parse_receipt(completed.stdout), {
                'state': 'ready', 'execution_state': 'unknown', 'next_generation': 7,
                'checkpoint': None, 'operation_changed': False,
            })


if __name__ == '__main__':
    unittest.main()
