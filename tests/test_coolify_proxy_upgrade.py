import copy
import json
from pathlib import Path
import tempfile
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import yaml
from scripts.coolify_proxy_upgrade import replace_image, inspect_plan, read_checkpoint, private_json, PolicyError, execute, CONFIRM
from scripts.coolify_release import load_release

CONFIG = '''name: coolify-proxy
networks:
  coolify:
    external: true
services:
  traefik:
    image: 'traefik:v3.6'
    container_name: coolify-proxy
    networks: ['coolify']
    labels:
      coolify.proxy: true
    ports: ['80:80/tcp', '443:443/tcp']
    command: ['--accesslog=true', '--accesslog.filepath=/traefik/access.log']
    volumes: ['/data/coolify/proxy:/traefik', '/var/run/docker.sock:/var/run/docker.sock:ro']
    environment:
      CUSTOM: on
'''


def before():
    return {'Image': 'old-id', 'Config': {'Image': 'traefik:v3.6'},
            'State': {'Running': True, 'Health': {'Status': 'healthy'}},
            'HostConfig': {'PortBindings': {'80/tcp': [{'HostIp': '', 'HostPort': '80'}], '443/tcp': [{'HostIp': '', 'HostPort': '443'}]}},
            'NetworkSettings': {'Networks': {'coolify': {}}, 'Ports': {'80/tcp': [{'HostIp': '', 'HostPort': '80'}], '443/tcp': [{'HostIp': '', 'HostPort': '443'}]}}}


class ProxyUpgradeTests(unittest.TestCase):
    def setUp(self):
        # Keep unit tests hermetic on an installed VPS: its root-private
        # /var/lib/solo-vps/checkpoints must not be inspected as a normal user.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        checkpoints = patch('scripts.coolify_proxy_upgrade.CHECKPOINTS',
                            Path(scratch.name) / 'checkpoints')
        checkpoints.start()
        self.addCleanup(checkpoints.stop)

    def test_image_only_patch_preserves_analytics_and_yaml_scalars(self):
        result = replace_image(CONFIG, 'traefik:v3.7.14@sha256:' + 'a'*64)
        self.assertEqual(result.replace('"traefik:v3.7.14@sha256:' + 'a'*64 + '"', "'traefik:v3.6'"), CONFIG)
        self.assertIn('CUSTOM: on', result)

    def test_same_image_retains_native_scalar_spelling_without_restart(self):
        for value in (CONFIG,CONFIG.replace("'traefik:v3.6'",'traefik:v3.6')):
            self.assertEqual(replace_image(value,'traefik:v3.6'),value)

    def test_alias_duplicate_image_and_unsafe_ports_fail_closed(self):
        for value in (CONFIG.replace("image: 'traefik:v3.6'", "image: &image 'traefik:v3.6'"),
                      CONFIG.replace("image: 'traefik:v3.6'", "image: 'traefik:v3.6'\n    image: 'traefik:v3.7'"),
                      CONFIG.replace("'443:443/tcp'", "'8080:8080/tcp'"),
                      CONFIG.replace('coolify.proxy: true', 'coolify.proxy: false')):
            with self.subTest(value=value), self.assertRaises(PolicyError):
                replace_image(value, 'traefik:v3.7.14')

    def test_preflight_rejects_network_loss_and_saved_image_drift(self):
        current=before();model=yaml.safe_load(CONFIG)
        self.assertEqual(inspect_plan(CONFIG,current,model), ['coolify'])
        current['NetworkSettings']['Networks']['business-extra']={}
        with self.assertRaises(PolicyError):inspect_plan(CONFIG,current,model)
        current=before();model['services']['traefik']['image']='traefik:v3.7'
        with self.assertRaises(PolicyError):inspect_plan(CONFIG,current,model)

    def test_service_and_named_external_networks_require_native_declaration(self):
        current = before()
        current['NetworkSettings']['Networks'].update({'service-stack': {}, 'external-edge': {}})
        model = yaml.safe_load(CONFIG)
        with self.assertRaisesRegex(PolicyError, 'Native restart cannot prove preservation'):
            inspect_plan(CONFIG, current, model)
        model['networks'].update({
            'service-stack': {'external': True},
            'external_alias': {'name': 'external-edge', 'external': True},
        })
        model['services']['traefik']['networks'] = ['coolify', 'service-stack', 'external_alias']
        configuration = yaml.safe_dump(model, sort_keys=False)
        self.assertEqual(inspect_plan(configuration, current, model),
                         ['coolify', 'external-edge', 'service-stack'])
        expected = copy.deepcopy(model)
        expected['services']['traefik']['image'] = 'traefik:v3.7.16'
        self.assertEqual(yaml.safe_load(replace_image(configuration, 'traefik:v3.7.16')), expected)

    def test_top_level_network_not_attached_to_traefik_is_not_preservation_evidence(self):
        model = yaml.safe_load(CONFIG)
        model['networks']['unused'] = {'name': 'external-edge', 'external': True}
        current = before()
        current['NetworkSettings']['Networks']['external-edge'] = {}
        with self.assertRaisesRegex(PolicyError, 'Native restart cannot prove preservation'):
            inspect_plan(yaml.safe_dump(model), current, model)
        model['services']['traefik']['networks'] = {'coolify': None, 'unused': None}
        self.assertEqual(inspect_plan(yaml.safe_dump(model), current, model),
                         ['coolify', 'external-edge'])

    def test_recovery_refuses_new_proxy_attachment_before_writers(self):
        from scripts.coolify_proxy_upgrade import digest
        release = copy.deepcopy(load_release())
        release['proxy']['upgrade_from'][0]['image_id_x86_64'] = 'old-id'
        target = replace_image(CONFIG, release['proxy']['image'])
        current = before()
        current['NetworkSettings']['Networks']['new-business-network'] = {}
        for mode in ('resume', 'rollback'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                native_file = root / 'docker-compose.yml'
                native_file.write_text(CONFIG)
                (root / 'native.yml').write_text(CONFIG)
                record = {
                    'schema': 1, 'state': 'prepared', 'checkpoint': str(root),
                    'original_sha256': digest(CONFIG), 'target_sha256': digest(target),
                    'old_id': 'old-id', 'old_image_pinned': 'traefik:v3.6@sha256:' + 'b' * 64,
                    'networks': ['coolify'],
                }
                pending = root / 'pending.json'
                pending.write_text(json.dumps(record))
                original_pending = pending.read_bytes()

                def observe_only(args, stdin=None):
                    if args[1:2] == ['compose'] and 'config' in args:
                        return json.dumps(yaml.safe_load(CONFIG))
                    self.fail('recovery dispatched a writer after an unexpected network attachment')

                with (
                    patch('scripts.coolify_proxy_upgrade.load_release', return_value=release),
                    patch('scripts.coolify_proxy_upgrade.PROXY', root),
                    patch('scripts.coolify_proxy_upgrade.STATE', root),
                    patch('scripts.coolify_proxy_upgrade.read_checkpoint', return_value=record),
                    patch('scripts.coolify_proxy_upgrade.proxy_state', return_value=current),
                    patch('scripts.coolify_proxy_upgrade.native', return_value={'configuration': CONFIG}) as native,
                    patch('scripts.coolify_proxy_upgrade.run', side_effect=observe_only),
                ):
                    with self.assertRaisesRegex(PolicyError, 'Unexpected network attachment during recovery'):
                        execute(Path('unused'), 'ops', mode, CONFIRM, root)
                    native.assert_called_once_with('/usr/bin/docker', {'mode': 'check', 'admin_user': 'ops'})
                self.assertEqual(pending.read_bytes(), original_pending)
                self.assertEqual(native_file.read_text(), CONFIG)

    def test_recovery_requires_recorded_networks_to_be_assigned_even_without_proxy(self):
        from scripts.coolify_proxy_upgrade import recovery_networks
        model = yaml.safe_load(CONFIG)
        model['networks']['unused'] = {'name': 'external-edge', 'external': True}
        record = {'networks': ['coolify', 'external-edge']}
        with self.assertRaisesRegex(PolicyError, 'Checkpoint network preservation'):
            recovery_networks(record, None, model)
        model['services']['traefik']['networks'].append('unused')
        # A partial/absent proxy is a legitimate interrupted state.
        recovery_networks(record, None, model)
        recovery_networks(record, before(), model)
        for invalid in ([], ['coolify', 'coolify'], ['coolify', None], 'coolify'):
            with self.subTest(invalid=invalid), self.assertRaises(PolicyError):
                recovery_networks({'networks': invalid}, before(), model)

    def test_checkpoint_rejects_tampering_and_wrong_fingerprint(self):
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)/'proxy-test';directory.mkdir(mode=0o700)
            files = {'native.yml':'original', 'proxy.tar.gz':'archive', 'previous-image.tar':'image'}
            for name, value in files.items(): (directory/name).write_text(value)
            record={'schema':1,'fingerprint':'abc','checkpoint':str(directory),'files':{name:hashlib.sha256(value.encode()).hexdigest() for name,value in files.items()}}
            (directory/'transaction.json').write_text(json.dumps(record))
            original_stat = Path.stat
            def owned_stat(path, *args, **kwargs):
                value = original_stat(path, *args, **kwargs)
                return SimpleNamespace(st_uid=0, st_mode=value.st_mode) if path == directory else value
            with patch('scripts.coolify_proxy_upgrade.CHECKPOINTS',Path(root)), patch.object(Path,'stat',owned_stat):
                self.assertEqual(read_checkpoint(directory,'abc'),record)
                with self.assertRaises(PolicyError): read_checkpoint(directory,'wrong')
                (directory/'native.yml').write_text('tampered')
                with self.assertRaises(PolicyError): read_checkpoint(directory,'abc')

    def test_stale_temporary_file_does_not_block_atomic_state_write(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'transaction.json'
            path.with_suffix('.tmp').write_text('interrupted')
            private_json(path,{'state':'complete'})
            self.assertEqual(json.loads(path.read_text()),{'state':'complete'})
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(list(Path(root).glob('transaction.json.*.tmp')),[])

    def test_other_pending_checkpoint_prevents_any_rollback_mutation(self):
        with tempfile.TemporaryDirectory() as root:
            proxy=Path(root); (proxy/'docker-compose.yml').write_text(CONFIG)
            (proxy/'pending.json').write_text(json.dumps({'checkpoint':'other'}))
            with patch('scripts.coolify_proxy_upgrade.load_release',return_value=load_release()), patch('scripts.coolify_proxy_upgrade.PROXY',proxy), patch('scripts.coolify_proxy_upgrade.STATE',proxy), patch('scripts.coolify_proxy_upgrade.read_checkpoint',return_value={}), patch('scripts.coolify_proxy_upgrade.proxy_state',return_value=before()), patch('scripts.coolify_proxy_upgrade.native',return_value={'configuration':CONFIG}) as native, patch('scripts.coolify_proxy_upgrade.run') as command:
                with self.assertRaises(PolicyError): execute(Path('unused'),'ops','rollback',CONFIRM,proxy)
                command.assert_not_called()
                self.assertEqual(native.call_count,1)

    def test_wrong_pulled_content_never_saves_or_creates_checkpoint(self):
        release=copy.deepcopy(load_release());release['proxy']['upgrade_from'][0]['image_id_x86_64']='old-id'
        def command(args, stdin=None):
            if 'inspect' in args:return json.dumps([{'Id':'wrong-id'}])
            if '--format' in args:return json.dumps(yaml.safe_load(CONFIG))
            return ''
        with tempfile.TemporaryDirectory() as root:
            proxy=Path(root);(proxy/'docker-compose.yml').write_text(CONFIG)
            with patch('scripts.coolify_proxy_upgrade.load_release',return_value=release), patch('scripts.coolify_proxy_upgrade.PROXY',proxy), patch('scripts.coolify_proxy_upgrade.STATE',proxy), patch('scripts.coolify_proxy_upgrade.proxy_state',return_value=before()), patch('scripts.coolify_proxy_upgrade.native',return_value={'configuration':CONFIG}) as native, patch('scripts.coolify_proxy_upgrade.run',side_effect=command), patch('scripts.coolify_proxy_upgrade.checkpoint') as checkpoint:
                with self.assertRaises(PolicyError):execute(Path('unused'),'ops','upgrade',CONFIRM)
                checkpoint.assert_not_called()
                self.assertEqual(native.call_count,1)

    def test_rollback_pins_mutable_source_before_native_pull(self):
        release=copy.deepcopy(load_release())
        # This recovery fixture deliberately uses a floating v3.6 source tag;
        # its binary version is independent of the current release manifest.
        release['proxy']['upgrade_from'][0]={'version':'3.6.25','image_id_x86_64':'old-id'}
        from scripts.coolify_proxy_upgrade import digest
        with tempfile.TemporaryDirectory() as root:
            proxy=Path(root);(proxy/'docker-compose.yml').write_text(CONFIG);(proxy/'native.yml').write_text(CONFIG)
            pinned='traefik:v3.6@sha256:'+'b'*64
            record={'state':'prepared','checkpoint':str(proxy),'original_sha256':digest(CONFIG),'target_sha256':'target','old_id':'old-id','old_image_pinned':pinned,'networks':['coolify']}
            native_file = proxy / 'docker-compose.yml'

            def native_apply(_docker, payload):
                if payload['mode'] == 'save':
                    native_file.write_text(payload['configuration'])
                return {'configuration': native_file.read_text()}

            with patch('scripts.coolify_proxy_upgrade.load_release',return_value=release), patch('scripts.coolify_proxy_upgrade.PROXY',proxy), patch('scripts.coolify_proxy_upgrade.STATE',proxy), patch('scripts.coolify_proxy_upgrade.read_checkpoint',return_value=record), patch('scripts.coolify_proxy_upgrade.proxy_state',return_value=before()), patch('scripts.coolify_proxy_upgrade.native',side_effect=native_apply) as native, patch('scripts.coolify_proxy_upgrade.run', return_value=json.dumps(yaml.safe_load(CONFIG))), patch('scripts.coolify_proxy_upgrade.wait_verified') as verified:
                result=execute(Path('unused'),'ops','rollback',CONFIRM,proxy)
                self.assertTrue(result['recovered'] and result['verified'])
                self.assertEqual(result['version'],'3.6.25')
                payload=native.call_args_list[-2].args[1]
                self.assertEqual(yaml.safe_load(payload['configuration'])['services']['traefik']['image'],pinned)
                self.assertTrue(payload['restart'])
                verified.assert_called_once_with('old-id','3.6.25',['coolify'])

    def test_drift_after_interrupted_save_never_restarts(self):
        release=load_release(); fingerprint='bound'
        with tempfile.TemporaryDirectory() as root:
            proxy=Path(root);(proxy/'docker-compose.yml').write_text(CONFIG)
            record={'state':'prepared','checkpoint':str(proxy),'original_sha256':'other','target_sha256':'other-target','old_id':'old-id'}
            (proxy/'pending.json').write_text(json.dumps(record))
            (proxy/'native.yml').write_text(CONFIG)
            with patch('scripts.coolify_proxy_upgrade.PROXY',proxy), patch('scripts.coolify_proxy_upgrade.STATE',proxy), patch('scripts.coolify_proxy_upgrade.load_release',return_value=release), patch('scripts.coolify_proxy_upgrade.release_fingerprint',return_value=fingerprint), patch('scripts.coolify_proxy_upgrade.read_checkpoint',return_value=record), patch('scripts.coolify_proxy_upgrade.proxy_state',return_value=before()), patch('scripts.coolify_proxy_upgrade.native',return_value={'configuration':CONFIG}) as native, patch('scripts.coolify_proxy_upgrade.run',return_value=json.dumps(yaml.safe_load(CONFIG))):
                with self.assertRaises(PolicyError):execute(Path('unused'),'ops','resume',CONFIRM)
                self.assertEqual(native.call_count,1)

    def test_resume_rejects_another_checkpoint_before_accessing_docker_or_the_checkpoint(self):
        with tempfile.TemporaryDirectory() as root:
            proxy = Path(root)
            (proxy / 'docker-compose.yml').write_text(CONFIG)
            (proxy / 'pending.json').write_text(json.dumps({'checkpoint': str(proxy / 'proxy-a')}))
            with patch('scripts.coolify_proxy_upgrade.PROXY', proxy), \
                    patch('scripts.coolify_proxy_upgrade.STATE', proxy), \
                    patch('scripts.coolify_proxy_upgrade.native', return_value={'configuration': CONFIG}), \
                    patch('scripts.coolify_proxy_upgrade.proxy_state') as status, \
                    patch('scripts.coolify_proxy_upgrade.run') as command, \
                    patch('scripts.coolify_proxy_upgrade.read_checkpoint') as checkpoint:
                with self.assertRaisesRegex(PolicyError, 'Resume checkpoint differs'):
                    execute(Path('config/coolify-release.yml'), 'ops', 'resume', CONFIRM, proxy / 'proxy-b')
                status.assert_not_called()
                command.assert_not_called()
                checkpoint.assert_not_called()


class GuardedNetworkLifecycleTests(unittest.TestCase):
    def setUp(self):
        from scripts import coolify_proxy_upgrade as upgrade
        from scripts.solo_vps_proxy_networks import NetworkError
        self.upgrade, self.network_error = upgrade, NetworkError
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pending = self.root / 'pending.json'
        self.cp = self.root / 'proxy-fixture'
        self.cp.mkdir(mode=0o700)
        self.file = self.root / 'docker-compose.yml'
        self.file.write_text(CONFIG)
        (self.cp / 'native.yml').write_text(CONFIG)
        self.release = copy.deepcopy(load_release())
        self.release['proxy']['upgrade_from'][0]['image_id_x86_64'] = 'old-id'
        self.target = replace_image(CONFIG, self.release['proxy']['image'])
        self.binding = {'installation_id': 'a' * 32, 'host_keys_sha256': 'b' * 64}
        self.proof = {
            'coolify': {'id': 'a' * 64, 'kind': 'declared', 'peers': []},
            'external-edge': {'id': 'b' * 64, 'kind': 'service', 'peers': [
                {'container_id': 'c' * 64, 'endpoint_id': 'd' * 64,
                 'service_uuid': 'owner', 'member_uuid': 'member'}]},
        }
        self.current = before()
        self.current['NetworkSettings']['Networks']['external-edge'] = {}
        self.events = []
        self.record = {'schema': 2, 'state': 'prepared', 'checkpoint': str(self.cp),
                       'fingerprint': upgrade.release_fingerprint(self.release),
                       'original_sha256': upgrade.digest(CONFIG), 'target_sha256': upgrade.digest(self.target),
                       'old_id': 'old-id', 'old_image_pinned': 'traefik:v3.6@sha256:' + 'b' * 64,
                       'networks': sorted(self.proof), 'files': {'network-evidence.json': 'f' * 64}}
        self.calls = 0
        self.fail_at = None

        def snapshot(declared, admin, *, expected=None, partial=False, prior=None):
            self.calls += 1
            self.events.append(('snapshot', expected is not None, partial))
            if not hasattr(self, 'priors'):
                self.priors = []
            self.priors.append(prior)
            self.assertEqual(set(declared), {'coolify'})
            if expected is not None:
                self.assertEqual(expected, self.proof)
            if self.calls == self.fail_at:
                raise self.network_error('network drift')
            return copy.deepcopy(self.proof)

        def docker(args, stdin=None):
            if args[1:2] == ['compose']:
                return json.dumps(yaml.safe_load(stdin)) if '--format' in args else ''
            if args[1:2] == ['pull']:
                self.events.append('pull')
                return ''
            if args[1:3] == ['image', 'load']:
                self.events.append('load')
                return ''
            if args[1:3] == ['image', 'inspect']:
                policy = self.release['proxy']
                return json.dumps([{'Id': policy['image_id_x86_64'], 'Architecture': 'amd64',
                                    'Os': 'linux', 'RepoDigests': ['traefik@' + policy['image'].split('@')[1]]}])
            raise AssertionError(args)

        def native(_docker, payload):
            if payload['mode'] == 'save':
                self.events.append('save')
                self.file.write_text(payload['configuration'])
            if payload.get('restart'):
                self.events.append('restart')
            return {'configuration': self.file.read_text()}

        def checkpoint(*args, **kwargs):
            self.events.append('checkpoint')
            self.assertEqual(kwargs['network_evidence'], self.proof)
            self.assertEqual(kwargs['network_binding'], self.binding)
            return copy.deepcopy(self.record)

        replacements = {'STATE': self.root, 'PROXY': self.root, 'CHECKPOINTS': self.root,
                        'load_release': Mock(return_value=self.release), 'proxy_state': Mock(return_value=self.current),
                        'native': Mock(side_effect=native), 'run': Mock(side_effect=docker),
                        'network_snapshot': Mock(side_effect=snapshot), 'network_arm': Mock(side_effect=lambda ids: self.events.append(('arm', ids))),
                        '_pending_record': Mock(side_effect=lambda path: json.loads(path.read_text())),
                        'checkpoint': Mock(side_effect=checkpoint), 'read_checkpoint': Mock(side_effect=lambda *a, **kw: copy.deepcopy(self.record)),
                        'checkpoint_network_evidence': Mock(return_value=copy.deepcopy(self.proof)),
                        'wait_verified': Mock(side_effect=lambda *args: self.events.append('health'))}
        for name, value in replacements.items():
            patched = patch.object(upgrade, name, value, create=True)
            patched.start()
            self.addCleanup(patched.stop)

    def execute(self, mode='upgrade', recovery=None, interrupt=False):
        return self.upgrade.execute(Path('unused'), 'ops', mode, CONFIRM, recovery,
                                    interrupt, network_binding=self.binding)

    def test_guarded_preflight_uses_same_dynamic_proof_without_arming_or_writing(self):
        self.assertEqual(self.upgrade.qualified_preflight(Path('unused'), 'ops'),
                         {'changed': False, 'upgrade_required': True, 'version': self.release['proxy']['version']})
        self.assertEqual(self.events, [('snapshot', False, False)])
        self.assertFalse(self.pending.exists())
        self.upgrade.network_arm.assert_not_called()
        self.fail_at = 2
        with self.assertRaises(self.network_error):
            self.upgrade.qualified_preflight(Path('unused'), 'ops')
        self.assertFalse(self.pending.exists())

    def test_upgrade_persists_v2_and_checks_before_and_after_native_writers(self):
        result = self.execute()
        self.assertTrue(result['verified'])
        self.assertFalse(self.pending.exists())
        self.assertEqual(json.loads((self.cp / 'transaction.json').read_text())['state'], 'complete')
        self.assertEqual(self.events[0], ('snapshot', False, False))
        self.assertIn(('arm', {n: row['id'] for n, row in self.proof.items()}), self.events)
        self.assertLess(self.events.index('checkpoint'), self.events.index('save'))
        self.assertLess(self.events.index('save'), self.events.index('restart'))
        self.assertEqual(self.events[-1], ('snapshot', True, False))
        self.assertEqual(self.priors[:-1], [self.current] * 3)
        self.assertIsNone(self.priors[-1])

    def test_drift_before_first_writer_or_after_restart_cannot_complete(self):
        self.fail_at = 1
        with self.assertRaises(self.network_error):
            self.execute()
        self.assertNotIn('pull', self.events)
        self.events.clear(); self.calls = 0; self.fail_at = 4
        with self.assertRaises(self.network_error):
            self.execute()
        self.assertIn('restart', self.events)
        self.assertEqual(json.loads(self.pending.read_text())['state'], 'prepared')
        self.assertFalse((self.cp / 'transaction.json').exists())

    def test_v2_recovery_refuses_drift_before_pull_or_load_and_keeps_pending(self):
        self.upgrade.private_json(self.pending, self.record)
        raw = self.pending.read_bytes()
        for mode in ('resume', 'rollback'):
            with self.subTest(mode=mode):
                self.events.clear(); self.calls = 0; self.fail_at = 1
                with self.assertRaises(self.network_error):
                    self.execute(mode, self.cp)
                self.assertNotIn('pull', self.events)
                self.assertNotIn('load', self.events)
                self.assertEqual(self.pending.read_bytes(), raw)

    def test_rollback_cannot_consume_a_mismatching_pending_v2_record(self):
        self.upgrade.private_json(self.pending, {**self.record, 'files': {'network-evidence.json': 'e' * 64}})
        raw = self.pending.read_bytes()
        with self.assertRaises(PolicyError):
            self.execute('rollback', self.cp)
        self.assertNotIn('load', self.events)
        self.assertEqual(self.pending.read_bytes(), raw)

    def test_sidecar_cannot_create_or_attach_an_unqualified_network(self):
        model = yaml.safe_load(CONFIG)
        model['services']['traefik-logrotate'] = {'networks': ['another']}
        for definition in ({'driver': 'bridge'}, {'external': True}):
            model['networks']['another'] = definition
            with self.subTest(definition=definition), self.assertRaises(PolicyError):
                self.upgrade.external_proxy_networks(model)
        model['services']['traefik-logrotate'] = {'network_mode': 'none'}
        model['networks'].pop('another')
        self.assertEqual(self.upgrade.external_proxy_networks(model), {'coolify'})

    def test_native_compose_cannot_create_non_external_networks_in_guarded_path(self):
        self.file.write_text(CONFIG.replace('external: true', 'driver: bridge'))
        with self.assertRaises(PolicyError):
            self.execute()
        self.assertNotIn('pull', self.events)


if __name__ == '__main__':unittest.main()
