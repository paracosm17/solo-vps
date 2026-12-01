from contextlib import chdir, nullcontext
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tests.test_proxy_operation import lifecycle, load_util


with patch.dict(sys.modules, {lifecycle.__name__: lifecycle, lifecycle.guard.__name__: lifecycle.guard}):
    completion = load_util('solo_vps_proxy_completion')


class ProxyCompletionAdapterTests(TestCase):
    def test_native_image_admission_is_bound_to_current_reviewed_oci(self):
        current = {
            'sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0',
            'sha256:c64da8b748eb98f676631304551748a028d59bd8f6313a7610ab9ba53927a16a',
            'sha256:3d9b2915a6c211473451b87e5ba31b356ce314d2a53bb9ee86b6811394182463',
        }
        self.assertEqual(completion.COOLIFY_IMAGES, current)
        container = {
            'Id': 'd' * 64, 'Name': '/coolify', 'State': {'Running': True}, 'Mounts': [],
        }

        def inspect(image, mounts=(), running=True):
            data = {**container, 'Image': image, 'Mounts': list(mounts), 'State': {'Running': running}}
            return SimpleNamespace(returncode=0, stdout=json.dumps([data]))

        for image in sorted(current):
            with self.subTest(image=image), patch.object(completion, '_docker', return_value=inspect(image)):
                self.assertEqual(completion._coolify_container(), container['Id'])
        for image in (
            'sha256:4540af5567c38ed133e2d213fc60431b82da861b1c66a5902d83a938800701a4',
            'sha256:469193f3c4623a6de00f9536c7c1f44aa747937bacb52a8322c82bf6e424e6e5',
            'sha256:6e09452bb565190e68ffd0333c3873aae9f7769ea073a4bcdba77bb617a96235',
            'sha256:' + 'f' * 64,
        ):
            with self.subTest(image=image), patch.object(completion, '_docker', return_value=inspect(image)):
                with self.assertRaises(completion.CompletionError):
                    completion._coolify_container()
        for result in (
            inspect(min(current), mounts=({'Destination': '/var/www/html/app/Models'},)),
            inspect(min(current), running=False),
        ):
            with patch.object(completion, '_docker', return_value=result):
                with self.assertRaises(completion.CompletionError):
                    completion._coolify_container()

    def test_preflight_bridge_refuses_every_native_writer(self):
        bridge = Mock()
        for payload in ({'mode': 'save'}, {'mode': 'get'}, {'mode': 'check', 'restart': True},
                        {'mode': 'network-model', 'restart': True}, {'mode': 'qualify'}):
            with self.subTest(payload=payload), self.assertRaises(completion.CompletionError):
                completion._preflight_native(bridge, '/usr/bin/docker', payload)
        bridge.invoke.assert_not_called()
        payload = {'mode': 'network-model', 'admin_user': 'ops'}
        self.assertIs(completion._preflight_native(bridge, '/usr/bin/docker', payload), bridge.invoke.return_value)
        bridge.invoke.assert_called_once_with('/usr/bin/docker', payload)

    def test_network_binding_is_stable_across_host_key_order_and_specific_to_installation(self):
        import hashlib
        keys = ['ssh-rsa BBB', 'ssh-ed25519 AAA']
        binding = completion.network_binding({'installation_id': 'a' * 32}, keys)
        self.assertEqual(binding, {
            'installation_id': 'a' * 32,
            'host_keys_sha256': hashlib.sha256(b'ssh-ed25519 AAA\nssh-rsa BBB\n').hexdigest(),
        })
        self.assertEqual(binding, completion.network_binding({'installation_id': 'a' * 32}, list(reversed(keys))))
        self.assertNotEqual(binding, completion.network_binding({'installation_id': 'b' * 32}, keys))

    def test_network_resource_is_loaded_from_sealed_worker(self):
        source = Path(__file__).resolve().parents[1] / 'scripts'
        names = {'release': 'coolify_release', 'policy': 'coolify_proxy_policy',
                 'upgrade': 'coolify_proxy_upgrade', 'networks': 'solo_vps_proxy_networks'}
        worker = Path('/var/lib/solo-vps/operation-guard/proxy-fixture/worker.pyz')
        with patch.object(completion, 'worker_resource',
                          side_effect=lambda ctx, name: (source / f'{names[name]}.py').read_bytes()) as resource, patch.dict(sys.modules):
            upgrade = completion._runtime({'worker_path': worker, 'installation_id': 'a' * 32}, Mock(host_keys=['ssh-ed25519 AAA']))
            self.assertIn('networks', [call.args[1] for call in resource.call_args_list])
            self.assertEqual(upgrade._network_policy().__name__, 'solo_vps_proxy_networks')

    def test_sealed_lifecycle_modules_load_with_systemd_root_working_directory(self):
        source = Path(__file__).resolve().parents[1] / 'scripts'
        names = {'release': 'coolify_release', 'policy': 'coolify_proxy_policy', 'upgrade': 'coolify_proxy_upgrade', 'networks': 'solo_vps_proxy_networks'}
        worker = Path('/var/lib/solo-vps/operation-guard/proxy-fixture/worker.pyz')

        def resource(_context, name):
            return (source / f'{names[name]}.py').read_bytes()

        with patch.object(completion, 'worker_resource', side_effect=resource), patch.dict(sys.modules), chdir('/'):
            bridge = Mock()
            upgrade = completion._runtime({'worker_path': worker}, bridge)
            self.assertEqual(Path(upgrade.__file__), worker.parent / 'scripts/coolify_proxy_upgrade.py')
            self.assertIs(upgrade.native, bridge.invoke)

    def native(self, *, stdout, returncode=0, clean=True):
        docker = Mock(return_value=SimpleNamespace(returncode=returncode, stdout=stdout))
        ledger = Mock()
        ledger.clean.return_value = clean
        return completion.NativeBridge('d' * 64, '<?php\nphp-source', Path('/private/native-launcher'), ['ssh-ed25519 AAA'],
                                       ledger, docker=docker), docker

    def test_requires_bound_nonce_and_complete_listener(self):
        bridge, docker = self.native(stdout='')
        with self.assertRaises(completion.CompletionError):
            bridge.invoke('/usr/bin/docker', {'mode': 'get', 'admin_user': 'ops', 'restart': True})
        argv = docker.call_args.args[0]
        self.assertEqual(argv[:4], ['exec', '-i', 'd' * 64, 'php'])
        self.assertNotIn('ops', argv)
        self.assertIn('ops', docker.call_args.kwargs['input'])

    def test_clean_native_result_cannot_clear_poisoned_docker_ledger(self):
        receipt = dict(configuration='saved', nonce='a' * 64, mode='get', ssh_calls=2, batch_calls=1,
                       listener_completed=True)
        bridge, _ = self.native(stdout=completion.MARKER + json.dumps(receipt), clean=False)
        payload = {'mode': 'get', 'admin_user': 'ops', 'restart': True}
        with patch.object(completion.secrets, 'token_hex', return_value=receipt['nonce']):
            with self.assertRaises(completion.CompletionError):
                bridge.invoke('/usr/bin/docker', payload)
            bridge.ledger.clean.return_value = True
            self.assertEqual(bridge.invoke('/usr/bin/docker', payload), receipt)

    def test_native_restart_timeout_is_unknown_even_with_clean_docker_ledger(self):
        nonce = 'a' * 64
        qualify = dict(configuration=None, nonce=nonce, mode='qualify', ssh_calls=1,
                       batch_calls=0, listener_completed=False)
        bridge, docker = self.native(stdout='')
        docker.side_effect = [
            SimpleNamespace(returncode=0, stdout=completion.MARKER + json.dumps(qualify)),
            subprocess.TimeoutExpired(['docker', 'exec'], 300),
        ]
        bridge.ledger.pristine.return_value = True
        with TemporaryDirectory() as directory:
            root = Path(directory)
            context = {'worker_path': root / 'worker.pyz', 'installation_id': 'a' * 32, 'request': {
                'mode': 'upgrade', 'admin_user': 'ops', 'checkpoint': None, 'interrupt': False,
            }}
            class CheckpointInterrupted(Exception):
                pass

            upgrade = Mock(STATE=root / 'state', CHECKPOINTS=root / 'checkpoints',
                           CheckpointInterrupted=CheckpointInterrupted)
            upgrade.execute.side_effect = lambda *_, **__: bridge.invoke(
                '/usr/bin/docker', {'mode': 'get', 'admin_user': 'ops', 'restart': True},
            )
            with patch.object(completion, '_build_bridge', return_value=bridge), \
                    patch.object(completion, '_runtime', return_value=upgrade), \
                    patch.object(completion, '_stage'), \
                    patch.object(completion.guard, 'directory', side_effect=lambda *a, **kw: nullcontext(0)), \
                    patch.object(completion.guard, 'private_lock', return_value=nullcontext()), \
                    patch.object(completion, 'worker_resource', return_value=b'manifest'), \
                    patch.object(completion.secrets, 'token_hex', return_value=nonce), \
                    patch.object(completion, 'completion_receipt') as receipt:
                self.assertIsNone(completion.run(context))
                receipt.assert_not_called()
        self.assertTrue(bridge.writer_sent)
        self.assertEqual(docker.call_count, 2)
        bridge.ledger.pristine.assert_not_called()

    def test_network_model_is_nonce_bound_read_only_and_has_separate_shape(self):
        nonce = 'a' * 64
        value = dict(configuration=None, nonce=nonce, mode='network-model',
                     ssh_calls=0, batch_calls=0, listener_completed=False,
                     network_model={'ensure': ['coolify'], 'running': ['coolify'], 'services': []})
        bridge, docker = self.native(stdout=completion.MARKER + json.dumps(value))
        with patch.object(completion.secrets, 'token_hex', return_value=nonce):
            self.assertEqual(bridge.invoke('/usr/bin/docker', {'mode': 'network-model', 'admin_user': 'ops'}), value)
        self.assertFalse(bridge.writer_sent)
        for changes in ({'nonce': 'b' * 64}, {'ssh_calls': 1}, {'batch_calls': 1},
                        {'listener_completed': True}, {'configuration': 'raw yaml'},
                        {'network_model': {'ensure': [], 'secret': 'no'}}):
            with self.subTest(changes=changes), self.assertRaises(completion.CompletionError):
                completion.NativeBridge._result({**value, **changes}, nonce, 'network-model', restart=False)
        with self.assertRaises(completion.CompletionError):
            completion.NativeBridge._result(value, nonce, 'network-model', restart=True)

    def test_wrong_nonce_and_missing_listener_fail(self):
        base = dict(configuration='saved', nonce='a' * 64, mode='get', ssh_calls=1, batch_calls=1, listener_completed=True)
        for value in ({**base, 'nonce': 'b' * 64}, {**base, 'listener_completed': False}):
            with self.subTest(value=value):
                with self.assertRaises(completion.CompletionError):
                    completion.NativeBridge._result(value, 'a' * 64, 'get', restart=True)
        self.assertEqual(completion.NativeBridge._result(base, 'a' * 64, 'get', restart=True)['configuration'], 'saved')

    def test_planned_interruption_requires_exact_saved_checkpoint_and_native_state(self):
        checkpoint = Path('/var/lib/solo-vps/checkpoints/proxy-example')
        request = {'interrupt': True, 'checkpoint': str(checkpoint), 'admin_user': 'ops'}
        error = SimpleNamespace(checkpoint=checkpoint, configuration='saved')
        record = {'checkpoint': str(checkpoint), 'target_sha256': 'target'}
        upgrade = Mock()
        upgrade.digest.return_value = 'target'
        upgrade.read_checkpoint.return_value = record
        with TemporaryDirectory() as directory:
            upgrade.PROXY = Path(directory)
            (upgrade.PROXY / 'docker-compose.yml').write_text('saved')
            self.assert_checkpoint_receipt(checkpoint, request, error, record, upgrade)

    def assert_checkpoint_receipt(self, checkpoint, request, error, record, upgrade):
        bridge = Mock()
        bridge.ledger.clean.return_value = True
        bridge.invoke.return_value = {'configuration': 'saved'}
        bridge.host_keys = ['ssh-ed25519 AAA']
        context = {'request': request, 'installation_id': 'a' * 32}
        with patch.object(completion.guard, 'read_private_json', return_value=record) as pending, \
                patch.object(completion, 'completion_receipt', return_value='receipt') as receipt:
            self.assertEqual(completion._interrupted(context, bridge, upgrade, 0, error, 'manifest'), 'receipt')
            receipt.assert_called_once_with(context, 'checkpoint-interrupted', {'checkpoint': str(checkpoint)})
            receipt.reset_mock()
            pending.return_value = {**record, 'target_sha256': 'another'}
            self.assertIsNone(completion._interrupted(context, bridge, upgrade, 0, error, 'manifest'))
            pending.return_value = record
            bridge.invoke.return_value = {'configuration': 'another'}
            self.assertIsNone(completion._interrupted(context, bridge, upgrade, 0, error, 'manifest'))
            receipt.assert_not_called()
