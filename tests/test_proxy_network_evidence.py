"""D4 provenance, identity and recovery evidence (pure source tests)."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import solo_vps_proxy_networks as net


PROXY = '1' * 64
PEER = '2' * 64
MANAGED = '3' * 64
SERVICE = 'service-uuid'
MEMBER = 'member-uuid'
STACK = 'stack-external'
CORE = 'coolify'


def fixture():
    def attachment(network, endpoint):
        return {'id': network * 64, 'endpoint': endpoint * 64}

    def network(name, identity, endpoints):
        return {'name': name, 'id': identity * 64, 'driver': 'bridge',
                'scope': 'local', 'internal': False, 'endpoints': endpoints}

    def peer(identity, attachments, labels=None):
        return {'id': identity, 'running': True, 'labels': labels or {},
                'attachments': attachments}

    declared = [CORE]
    model = {'ensure': [CORE, STACK], 'running': [CORE, STACK], 'services': [
        {'uuid': SERVICE, 'destination': CORE, 'networks': [STACK],
         'members': [{'uuid': MEMBER, 'name': 'web'}]},
    ]}
    inventory = {'proxy': {'id': PROXY, 'attachments': {
        CORE: attachment('a', 'd'), STACK: attachment('b', 'e'),
    }}, 'networks': [
        network(CORE, 'a', {PROXY: 'd' * 64, MANAGED: 'f' * 64}),
        network(STACK, 'b', {PROXY: 'e' * 64, PEER: 'c' * 64}),
    ], 'peers': [
        peer(MANAGED, {CORE: attachment('a', 'f')}),
        peer(PEER, {STACK: attachment('b', 'c')}, {
            'coolify.type': 'service', 'coolify.serviceUuid': SERVICE,
            'coolify.service.subUuid': MEMBER, 'com.docker.compose.project': SERVICE,
            'com.docker.compose.service': 'web',
        }),
    ]}
    return declared, model, inventory


class NetworkEvidenceTests(unittest.TestCase):
    def test_service_network_requires_model_and_exact_peer_endpoint(self):
        evidence = net.classify(*fixture())
        self.assertEqual(evidence, {
            CORE: {'id': 'a' * 64, 'kind': 'declared', 'peers': []},
            STACK: {'id': 'b' * 64, 'kind': 'service', 'peers': [
                {'container_id': PEER, 'endpoint_id': 'c' * 64,
                 'service_uuid': SERVICE, 'member_uuid': MEMBER},
            ]},
        })
        self.assertEqual(net.validate_evidence(evidence), evidence)

    def test_proxy_only_or_model_only_or_label_only_never_proves_provenance(self):
        for mutation in ('proxy-only', 'model-only', 'label-only', 'wrong-owner',
                         'wrong-member', 'wrong-compose', 'stopped', 'wrong-endpoint',
                         'stale-peer', 'legacy-numeric', 'wrong-destination'):
            with self.subTest(mutation=mutation):
                d, m, i = fixture()
                p = i['peers'][1]
                if mutation == 'proxy-only':
                    i['peers'].pop()
                elif mutation == 'model-only':
                    p['labels'] = {}
                elif mutation == 'label-only':
                    m['services'] = []
                elif mutation == 'wrong-owner':
                    p['labels']['coolify.serviceUuid'] = 'other'
                elif mutation == 'wrong-member':
                    p['labels']['coolify.service.subUuid'] = 'other'
                elif mutation == 'wrong-compose':
                    p['labels']['com.docker.compose.service'] = 'other'
                elif mutation == 'stopped':
                    p['running'] = False
                elif mutation == 'wrong-endpoint':
                    p['attachments'][STACK]['endpoint'] = '9' * 64
                elif mutation == 'stale-peer':
                    i['networks'][1]['endpoints'].pop(PEER)
                elif mutation == 'legacy-numeric':
                    p['labels'].pop('coolify.serviceUuid')
                else:
                    m['services'][0]['destination'] = 'other'
                with self.assertRaises(net.NetworkError):
                    net.classify(d, m, i)

    def test_unknown_extra_reconnect_or_ensure_create_refuses(self):
        d, m, i = fixture()
        i['peers'][0]['attachments']['extra'] = {'id': '8' * 64, 'endpoint': '9' * 64}
        i['networks'].append({'name': 'extra', 'id': '8' * 64, 'driver': 'bridge',
                              'scope': 'local', 'internal': False, 'endpoints': {MANAGED: '9' * 64}})
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)
        d, m, i = fixture()
        m['ensure'].append('missing')
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)

    def test_identity_ambiguity_and_unsafe_network_rejected(self):
        for mutation in ('name', 'id', 'duplicate-peer', 'duplicate-endpoint',
                         'invalid-name', 'overlay', 'internal', 'stale-proxy-id',
                         'proxy-as-peer', 'unexpected-label'):
            with self.subTest(mutation=mutation):
                d, m, i = fixture()
                if mutation == 'name':
                    extra = copy.deepcopy(i['networks'][1]); extra['id'] = '9' * 64
                    i['networks'].append(extra)
                elif mutation == 'id':
                    extra = copy.deepcopy(i['networks'][1]); extra['name'] = 'extra'
                    i['networks'].append(extra)
                elif mutation == 'duplicate-peer':
                    i['peers'].append(copy.deepcopy(i['peers'][1]))
                elif mutation == 'duplicate-endpoint':
                    i['networks'][1]['endpoints'][PROXY] = 'c' * 64
                elif mutation == 'invalid-name':
                    m['ensure'].append('bad name')
                elif mutation == 'overlay':
                    i['networks'][1]['driver'] = 'overlay'
                elif mutation == 'internal':
                    i['networks'][1]['internal'] = True
                elif mutation == 'stale-proxy-id':
                    i['proxy']['attachments'][STACK]['id'] = '9' * 64
                elif mutation == 'proxy-as-peer':
                    i['peers'][1]['id'] = PROXY
                else:
                    i['peers'][1]['labels']['secret'] = 'unexpected'
                with self.assertRaises(net.NetworkError):
                    net.classify(d, m, i)

    def test_reverse_endpoint_drift_is_rejected(self):
        d, m, i = fixture()
        # The network inspect says the managed peer has an endpoint that the
        # same peer's inspect did not report: this is not a coherent snapshot.
        i['networks'][1]['endpoints'][MANAGED] = '9' * 64
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)
        d, m, i = fixture()
        i['networks'][1]['endpoints'][PROXY] = i['networks'][0]['endpoints'][PROXY]
        i['proxy']['attachments'][STACK]['endpoint'] = i['proxy']['attachments'][CORE]['endpoint']
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)

    def test_recovery_and_postcheck_require_original_network_and_backend_ids(self):
        d, m, i = fixture()
        expected = net.classify(d, m, i)
        # Proxy container/endpoint changes on the native restart, not the networks.
        new_proxy = '4' * 64
        i['proxy']['id'] = new_proxy
        for row in i['networks']:
            endpoint = row['endpoints'].pop(PROXY)
            row['endpoints'][new_proxy] = endpoint
        self.assertEqual(net.classify(d, m, i, expected=expected), expected)
        for mutation in ('network', 'peer', 'endpoint'):
            with self.subTest(mutation=mutation):
                d, m, i = fixture()
                if mutation == 'network':
                    i['networks'][1]['id'] = '9' * 64
                    i['proxy']['attachments'][STACK]['id'] = '9' * 64
                    i['peers'][1]['attachments'][STACK]['id'] = '9' * 64
                elif mutation == 'peer':
                    i['peers'][1]['id'] = '9' * 64
                    i['networks'][1]['endpoints']['9' * 64] = i['networks'][1]['endpoints'].pop(PEER)
                else:
                    i['peers'][1]['attachments'][STACK]['endpoint'] = '9' * 64
                    i['networks'][1]['endpoints'][PEER] = '9' * 64
                with self.assertRaises(net.NetworkError):
                    net.classify(d, m, i, expected=expected)
        d, m, i = fixture()
        i['proxy'] = None
        for row in i['networks']:
            row['endpoints'].pop(PROXY)
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)
        self.assertEqual(net.classify(d, m, i, expected=expected, partial=True), expected)

    def test_evidence_refuses_cross_network_endpoint_reuse_and_conflicting_owner(self):
        original = net.classify(*fixture())
        for change in ('endpoint', 'owner'):
            with self.subTest(change=change):
                value = copy.deepcopy(original)
                row = copy.deepcopy(value[STACK])
                row['id'] = '8' * 64
                if change == 'owner':
                    row['peers'][0]['endpoint_id'] = '9' * 64
                    row['peers'][0]['member_uuid'] = 'other'
                value['another'] = row
                with self.assertRaises(net.NetworkError):
                    net.validate_evidence(value)

    def test_ensure_set_may_not_require_even_existing_unplanned_network(self):
        d, m, i = fixture()
        m['ensure'].append('unused')
        i['networks'].append({'name': 'unused', 'id': '9' * 64, 'driver': 'bridge',
                              'scope': 'local', 'internal': False, 'endpoints': {}})
        with self.assertRaises(net.NetworkError):
            net.classify(d, m, i)

    def test_evidence_validation_never_accepts_malformed_or_unbounded_state(self):
        original = net.classify(*fixture())
        for mutation in ('unknown-field', 'short-id', 'duplicate-id', 'empty-peers',
                         'unknown-kind', 'declared-peer', 'duplicate-witness', 'oversized'):
            with self.subTest(mutation=mutation):
                value = copy.deepcopy(original)
                if mutation == 'unknown-field':
                    value[CORE]['secret'] = 'unexpected'
                elif mutation == 'short-id':
                    value[CORE]['id'] = 'abc'
                elif mutation == 'duplicate-id':
                    value[CORE]['id'] = value[STACK]['id']
                elif mutation == 'empty-peers':
                    value[STACK]['peers'] = []
                elif mutation == 'unknown-kind':
                    value[STACK]['kind'] = 'manual'
                elif mutation == 'declared-peer':
                    value[CORE]['peers'] = value[STACK]['peers']
                elif mutation == 'duplicate-witness':
                    value[STACK]['peers'] *= 2
                else:
                    value.update({'net-'+str(n): {'id': f'{n:064x}', 'kind': 'declared', 'peers': []}
                                  for n in range(257)})
                with self.assertRaises(net.NetworkError):
                    net.validate_evidence(value)


class NetworkCheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'proxy-example'
        self.path.mkdir(mode=0o700)
        self.binding = {'installation_id': 'a' * 32, 'host_keys_sha256': 'b' * 64}
        self.fingerprint = 'sha256:' + 'f' * 64
        self.evidence = net.classify(*fixture())

    def write(self):
        checksum = net.write_checkpoint_member(self.path, self.fingerprint,
                                               self.binding, self.evidence, owner_uid=os.getuid())
        return checksum

    def read(self, checksum, binding=None, fingerprint=None, networks=None):
        return net.read_checkpoint_member(
            self.path, checksum, fingerprint or self.fingerprint, binding or self.binding,
            sorted(self.evidence) if networks is None else networks, owner_uid=os.getuid(),
        )

    def test_private_member_roundtrip_and_no_overwrite(self):
        checksum = self.write()
        path = self.path / net.CHECKPOINT_MEMBER
        original = path.read_bytes()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(hashlib.sha256(original).hexdigest(), checksum)
        self.assertEqual(self.read(checksum), self.evidence)
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(path.read_bytes(), original)

    def test_member_binding_names_and_integrity_fail_closed(self):
        checksum = self.write()
        for kwargs in ({'binding': {**self.binding, 'installation_id': 'c' * 32}},
                       {'binding': {**self.binding, 'host_keys_sha256': 'c' * 64}},
                       {'fingerprint': 'sha256:' + 'c' * 64}, {'networks': ['coolify']}):
            with self.subTest(kwargs=kwargs), self.assertRaises(net.NetworkError):
                self.read(checksum, **kwargs)
        path = self.path / net.CHECKPOINT_MEMBER
        original = path.read_bytes()
        path.write_bytes(original + b' ')
        with self.assertRaises(net.NetworkError):
            self.read(checksum)
        path.write_bytes(original)
        value = json.loads(original)
        value['checkpoint'] += '-other'
        tampered = json.dumps(value).encode()
        path.write_bytes(tampered)
        with self.assertRaises(net.NetworkError):
            self.read(hashlib.sha256(tampered).hexdigest())

    def test_duplicate_fields_symlinks_permissions_and_hardlinks_fail(self):
        checksum = self.write()
        path = self.path / net.CHECKPOINT_MEMBER
        original = path.read_bytes()
        duplicate = original.replace(b'"schema":2', b'"schema":2,"schema":2', 1)
        self.assertNotEqual(duplicate, original)
        path.write_bytes(duplicate)
        with self.assertRaises(net.NetworkError):
            self.read(hashlib.sha256(duplicate).hexdigest())
        path.write_bytes(original)
        path.chmod(0o644)
        with self.assertRaises(net.NetworkError):
            self.read(checksum)
        path.chmod(0o600)
        other = self.path / 'copy'
        os.link(path, other)
        with self.assertRaises(net.NetworkError):
            self.read(checksum)
        path.unlink()
        path.symlink_to(other)
        with self.assertRaises((OSError, net.NetworkError)):
            self.read(checksum)

    def test_member_binding_is_strict_and_does_not_write_on_invalid_input(self):
        for binding in ({'installation_id': 'a' * 32}, {**self.binding, 'host_keys_sha256': 'raw-key'},
                        {**self.binding, 'other': 'unexpected'}):
            with self.subTest(binding=binding), self.assertRaises(net.NetworkError):
                net.write_checkpoint_member(self.path, self.fingerprint, binding, self.evidence,
                                            owner_uid=os.getuid())
            self.assertFalse((self.path / net.CHECKPOINT_MEMBER).exists())


class VersionedProxyCheckpointTests(unittest.TestCase):
    setUp = NetworkCheckpointTests.setUp
    # These exercise the existing checkpoint API without a Docker daemon.
    def test_v2_writer_and_reader_use_existing_checkpoint_and_keep_v1_compatible(self):
        from scripts import coolify_proxy_upgrade as upgrade
        from types import SimpleNamespace
        proxy = self.path.parent / 'proxy-source'
        proxy.mkdir(mode=0o700)
        (proxy / 'docker-compose.yml').write_text('fixture')
        root = self.path.parent / 'checkpoints'
        root.mkdir(mode=0o700)
        before = {'Image': 'sha256:' + 'a' * 64, 'Config': {'Image': 'traefik:v3.7.14'}}
        digest = 'sha256:' + 'b' * 64

        def docker(argv, stdin=None):
            if argv[1:3] == ['image', 'inspect']:
                return json.dumps([{'Id': before['Image'], 'RepoDigests': ['traefik@' + digest]}])
            if argv[1:4] == ['image', 'save', '--output']:
                Path(argv[4]).write_bytes(b'image')
                return ''
            raise AssertionError('unexpected Docker command')

        real_stat = Path.stat
        def owned(path, *args, **kwargs):
            actual = real_stat(path, *args, **kwargs)
            if path.is_relative_to(root) and path.name.startswith('proxy-'):
                return SimpleNamespace(st_uid=0, st_mode=actual.st_mode)
            return actual

        write_member, read_member = net.write_checkpoint_member, net.read_checkpoint_member
        read_transaction = upgrade._read_transaction
        def owned_transaction(path):
            value, info = read_transaction(path)
            return value, SimpleNamespace(st_uid=0, st_mode=info.st_mode)

        with (
            patch.object(upgrade, 'PROXY', proxy), patch.object(upgrade, 'CHECKPOINTS', root),
            patch.object(upgrade, 'run', side_effect=docker),
            patch.object(upgrade.shutil, 'disk_usage', return_value=SimpleNamespace(free=2**31)),
            patch.object(net, 'write_checkpoint_member', side_effect=lambda *a, **kw: write_member(*a, owner_uid=os.getuid(), **kw)),
            patch.object(net, 'read_checkpoint_member', side_effect=lambda *a, **kw: read_member(*a, owner_uid=os.getuid(), **kw)),
            patch.object(Path, 'stat', owned),
            patch.object(upgrade, '_read_transaction', side_effect=owned_transaction),
        ):
            v1 = upgrade.checkpoint(before, 'original', 'target', self.fingerprint, ['coolify'])
            v1_path = Path(v1['checkpoint'])
            v1_bytes = (v1_path / 'transaction.json').read_bytes()
            self.assertEqual(upgrade.read_checkpoint(v1_path, self.fingerprint), v1)
            self.assertEqual(upgrade.read_checkpoint(v1_path, self.fingerprint, network_binding=self.binding), v1)
            self.assertEqual((v1_path / 'transaction.json').read_bytes(), v1_bytes)
            self.assertNotIn(net.CHECKPOINT_MEMBER, v1['files'])
            v2 = upgrade.checkpoint(before, 'original', 'target', self.fingerprint, sorted(self.evidence),
                                    network_evidence=self.evidence, network_binding=self.binding)
            v2_path = Path(v2['checkpoint'])
            self.assertEqual(v2['schema'], 2)
            self.assertEqual(set(v2['files']), set(v1['files']) | {net.CHECKPOINT_MEMBER})
            with self.assertRaises(upgrade.PolicyError):
                upgrade.read_checkpoint(v2_path, self.fingerprint)
            self.assertEqual(upgrade.read_checkpoint(v2_path, self.fingerprint, network_binding=self.binding), v2)
            with self.assertRaises((upgrade.PolicyError, net.NetworkError)):
                upgrade.read_checkpoint(v2_path, self.fingerprint,
                                        network_binding={**self.binding, 'installation_id': 'e' * 32})
            path = v2_path / 'transaction.json'
            path.write_text(json.dumps({**v2, 'schema': 3}))
            with self.assertRaises(upgrade.PolicyError):
                upgrade.read_checkpoint(v2_path, self.fingerprint, network_binding=self.binding)
            self.assertEqual(json.loads(path.read_text())['schema'], 3)


class TransactionFileTests(unittest.TestCase):
    def test_transaction_rejects_link_duplicate_and_fifo_before_parsing(self):
        from scripts import coolify_proxy_upgrade as upgrade
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'transaction.json'
            other = Path(directory) / 'other'
            other.write_text('{"schema":1}')
            path.symlink_to(other)
            with self.assertRaises((OSError, upgrade.PolicyError)):
                upgrade._read_transaction(path)
            path.unlink()
            os.link(other, path)
            with self.assertRaises(upgrade.PolicyError):
                upgrade._read_transaction(path)
            path.unlink()
            os.mkfifo(path, 0o600)
            with self.assertRaises(upgrade.PolicyError):
                upgrade._read_transaction(path)
            path.unlink()
            path.write_text('{"schema":1,"schema":2}')
            with self.assertRaises(upgrade.PolicyError):
                upgrade._read_transaction(path)
