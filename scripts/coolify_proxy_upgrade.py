#!/usr/bin/env python3
"""Explicit, checkpointed native Traefik lifecycle; never changes application containers."""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tarfile
import tempfile
import time
import yaml
try:
    from .coolify_proxy_policy import PolicyError, native, proxy_state, run, safe_publications, policy_configuration
    from .coolify_release import load_release, release_fingerprint
except ImportError:
    from coolify_proxy_policy import PolicyError, native, proxy_state, run, safe_publications, policy_configuration
    from coolify_release import load_release, release_fingerprint

CONFIRM = 'I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN'
STATE = Path('/var/lib/solo-vps/proxy-upgrade')
PROXY = Path('/data/coolify/proxy')
CHECKPOINTS = Path('/var/lib/solo-vps/checkpoints')

# Injected exclusively by the sealed worker; the legacy route stays v1.
network_snapshot = None
network_arm = None


class CheckpointInterrupted(PolicyError):
    def __init__(self, checkpoint, configuration):
        super().__init__('EXPECTED EVALUATION INTERRUPTION after Save; resume the retained transaction')
        self.checkpoint = Path(checkpoint)
        self.configuration = configuration


def target_ids(policy):
    return {policy['image_id_x86_64'], policy.get('image_config_id_x86_64', policy['image_id_x86_64'])}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def replace_image(configuration, image):
    """Replace exactly one scalar; reject aliases, duplicate keys and inline services."""
    def field(node, name):
        if not isinstance(node, yaml.MappingNode) or node.flow_style:
            raise PolicyError('Unsupported proxy YAML shape')
        values = [v for k, v in node.value if k.value == name]
        if len(values) != 1:
            raise PolicyError('Missing or ambiguous proxy image')
        return values[0]
    # Validate native ownership and require the already-safe edge policy.
    if policy_configuration(configuration)[1]:
        raise PolicyError('Apply the host edge policy before proxy upgrade')
    node = field(field(field(yaml.compose(configuration), 'services'), 'traefik'), 'image')
    if not isinstance(node, yaml.ScalarNode) or configuration[node.start_mark.index:node.end_mark.index].startswith(('&', '*')):
        raise PolicyError('Aliased proxy image requires operator review')
    if node.value == image:
        return configuration
    return configuration[:node.start_mark.index] + json.dumps(image) + configuration[node.end_mark.index:]


def declared_proxy_networks(model):
    """Resolve only the networks the normalized Compose service actually uses."""
    definitions = model.get('networks', {})
    assigned = model['services']['traefik'].get('networks')
    if not isinstance(definitions, dict) or not isinstance(assigned, (dict, list)):
        raise PolicyError('Native restart cannot prove preservation of attached networks')
    networks = set()
    for key in assigned:
        if not isinstance(key, str) or not isinstance(definitions.get(key), dict):
            raise PolicyError('Native restart cannot prove preservation of attached networks')
        name = definitions[key].get('name', key)
        if not isinstance(name, str) or not name:
            raise PolicyError('Native restart cannot prove preservation of attached networks')
        networks.add(name)
    return networks


def recovery_networks(record, before, model):
    """Do not replace a proxy that acquired unrecorded network attachments."""
    expected = record.get('networks')
    if (not isinstance(expected, list) or not expected
            or any(not isinstance(name, str) or not name for name in expected)
            or len(set(expected)) != len(expected)
            or not set(expected) <= declared_proxy_networks(model)):
        raise PolicyError('Checkpoint network preservation cannot be verified')
    # Resume may legitimately have no proxy or a partially restored attachment
    # set. A new attachment is not covered by the checkpoint, however.
    if before is not None:
        attached = before.get('NetworkSettings', {}).get('Networks')
        if not isinstance(attached, dict) or not set(attached) <= set(expected):
            raise PolicyError('Unexpected network attachment during recovery')


def inspect_plan(configuration, before, model, *, allow_dynamic=False):
    if not before or not before['State'].get('Running') or before['State'].get('Health', {}).get('Status') != 'healthy':
        raise PolicyError('A healthy owned proxy is required')
    if not safe_publications(before) or policy_configuration(configuration)[1]:
        raise PolicyError('Unsafe proxy publications')
    if model['services']['traefik']['image'] != before['Config']['Image']:
        raise PolicyError('Saved and running proxy images disagree')
    networks = declared_proxy_networks(model)
    attached = set(before.get('NetworkSettings', {}).get('Networks', {}))
    if not attached or (not allow_dynamic and not attached <= networks):
        raise PolicyError('Native restart cannot prove preservation of attached networks')
    return sorted(attached)


def private_json(path, data):
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _network_policy():
    # Legacy playbooks copy only the v1 lifecycle scripts. They must never
    # interpret a v2 checkpoint without the sealed guarded-worker resource.
    if __package__:
        from . import solo_vps_proxy_networks
    else:
        import solo_vps_proxy_networks
    return solo_vps_proxy_networks


def _unique_fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise PolicyError('Duplicate checkpoint field')
        result[name] = value
    return result


def checkpoint(before, original, target, fingerprint, networks, *, network_evidence=None, network_binding=None):
    if (network_evidence is None) != (network_binding is None):
        raise PolicyError('Incomplete network checkpoint evidence')
    if network_evidence is not None:
        proof = _network_policy()
        network_evidence = proof.validate_evidence(network_evidence)
        network_binding = proof.validate_binding(network_binding)
        if sorted(network_evidence) != networks or not proof.matches(proof.FINGERPRINT, fingerprint):
            raise PolicyError('Invalid network checkpoint binding')
    image_details = json.loads(run(['/usr/bin/docker', 'image', 'inspect', before['Image']]))[0]
    digests = [value.split('@', 1)[1] for value in image_details.get('RepoDigests', [])
               if value.startswith(('traefik@sha256:', 'docker.io/library/traefik@sha256:'))]
    if not digests or image_details['Id'] != before['Image']:
        raise PolicyError('Previous image requires an immutable official repository digest')
    pinned_old = before['Config']['Image'].split('@', 1)[0] + '@' + sorted(digests)[0]
    if shutil.disk_usage(CHECKPOINTS).free < 1024**3:
        raise PolicyError('Insufficient checkpoint space')
    directory = Path(tempfile.mkdtemp(prefix='proxy-', dir=CHECKPOINTS))
    os.chmod(directory, 0o700)
    config = directory / 'native.yml'
    config.write_text(original)
    os.chmod(config, 0o600)
    archive = directory / 'proxy.tar.gz'
    with tarfile.open(archive, 'w:gz', dereference=False) as stream:
        stream.add(PROXY, arcname='proxy', filter=lambda member: None if Path(member.name).name.startswith('access.log') else member)
    os.chmod(archive, 0o600)
    with tarfile.open(archive) as stream:
        for member in stream:
            if member.isfile():
                with stream.extractfile(member) as value:
                    while value.read(1024**2):
                        pass
    image = directory / 'previous-image.tar'
    run(['/usr/bin/docker', 'image', 'save', '--output', str(image), before['Image']])
    os.chmod(image, 0o600)
    hashes = {}
    for path in (config, archive, image):
        with path.open('r+b') as stream:
            hashes[path.name] = hashlib.file_digest(stream, 'sha256').hexdigest()
            os.fsync(stream.fileno())
    schema = 1
    if network_evidence is not None:
        hashes[proof.CHECKPOINT_MEMBER] = proof.write_checkpoint_member(
            directory, fingerprint, network_binding, network_evidence,
        )
        schema = 2
    record = {'schema': schema, 'state': 'prepared', 'checkpoint': str(directory), 'fingerprint': fingerprint,
              'original_sha256': digest(original), 'target_sha256': digest(target),
              'old_image': before['Config']['Image'], 'old_id': before['Image'],
              'old_image_pinned': pinned_old,
              'networks': networks, 'files': hashes}
    private_json(directory / 'transaction.json', record)
    return record


def _read_transaction(transaction):
    fd = os.open(transaction, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= 256 * 1024:
            raise PolicyError('Unsafe checkpoint transaction')
        raw = stream.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise PolicyError('Oversized checkpoint transaction')
    return json.loads(raw, object_pairs_hook=_unique_fields), info


def read_checkpoint(path, fingerprint, *, network_binding=None):
    if path.is_symlink() or path.resolve().parent != CHECKPOINTS.resolve() or not path.name.startswith('proxy-'):
        raise PolicyError('Unknown checkpoint location')
    if path.stat().st_uid != 0 or path.stat().st_mode & 0o077:
        raise PolicyError('Checkpoint must remain root-private')
    record, info = _read_transaction(path / 'transaction.json')
    if (not isinstance(record, dict) or type(record.get('schema')) is not int
            or record['schema'] not in (1, 2) or record.get('fingerprint') != fingerprint
            or record.get('checkpoint') != str(path)):
        raise PolicyError('Checkpoint belongs to another integration')
    members = {'native.yml', 'proxy.tar.gz', 'previous-image.tar'}
    if record['schema'] == 2:
        if network_binding is None:
            raise PolicyError('Network-bound checkpoint requires the guarded worker')
        proof = _network_policy()
        if (set(record) != {'schema', 'state', 'checkpoint', 'fingerprint', 'original_sha256',
                            'target_sha256', 'old_image', 'old_id', 'old_image_pinned', 'networks', 'files'}
                or record['state'] not in ('prepared', 'complete', 'rolled_back')
                or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600
                or not proof.matches(proof.ID, record['original_sha256'])
                or not proof.matches(proof.ID, record['target_sha256'])
                or not proof.matches(proof.FINGERPRINT, record['old_id'])
                or not isinstance(record['networks'], list)
                or not isinstance(record['files'], dict)
                or any(not proof.matches(proof.ID, value) for value in record['files'].values())):
            raise PolicyError('Invalid network-bound checkpoint transaction')
        members.add(proof.CHECKPOINT_MEMBER)
    if not isinstance(record.get('files'), dict) or set(record['files']) != members:
        raise PolicyError('Incomplete checkpoint members')
    for name, expected in record['files'].items():
        if record['schema'] == 2 and name == proof.CHECKPOINT_MEMBER:
            evidence = proof.read_checkpoint_member(path, expected, fingerprint, network_binding, record['networks'])
            if sorted(evidence) != record['networks']:
                raise PolicyError('Noncanonical network checkpoint')
            continue
        member = path / name
        if member.is_symlink() or not member.is_file():
            raise PolicyError('Unsafe checkpoint member')
        with member.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise PolicyError('Checkpoint checksum mismatch')
    return record


def wait_verified(expected_id, version, networks):
    for _ in range(90):
        value = proxy_state('/usr/bin/docker')
        if value and value['State'].get('Running') and value['State'].get('Health', {}).get('Status') == 'healthy':
            identities = {expected_id} if isinstance(expected_id, str) else expected_id
            if value['Image'] not in identities or not safe_publications(value) or not set(networks) <= set(value['NetworkSettings']['Networks']):
                raise PolicyError('Proxy identity, network or edge verification failed')
            actual = run(['/usr/bin/docker', 'exec', 'coolify-proxy', 'traefik', 'version'])
            if f'Version:      {version}\n' not in actual:
                raise PolicyError('Unexpected Traefik binary version')
            return
        time.sleep(2)
    raise PolicyError('Proxy health did not recover; checkpoint retained')


def external_proxy_networks(model):
    # Docker Compose must never create a replacement for a qualified network.
    names = declared_proxy_networks(model)
    definitions = model['networks']
    assigned = model['services']['traefik']['networks']
    if (len(assigned) != len(names)
            or any(not isinstance(value, dict) or value.get('external') is not True
                   for value in definitions.values())):
        raise PolicyError('Guarded proxy networks must be unambiguous existing external networks')
    # Compose can create or attach networks for sidecars as well as Traefik.
    # Only the already-proven set (or network_mode: none) is allowed.
    for service in model['services'].values():
        attachments = service.get('networks')
        if service.get('network_mode') == 'none' and not attachments:
            continue
        if (service.get('network_mode') or not isinstance(attachments, (dict, list))
                or not attachments or any(key not in definitions
                                          or definitions[key].get('name', key) not in names
                                          for key in attachments)):
            raise PolicyError('Compose service uses an unqualified network')
    return names


def checkpoint_network_evidence(record, binding):
    proof = _network_policy()
    return proof.read_checkpoint_member(
        Path(record['checkpoint']), record['files'][proof.CHECKPOINT_MEMBER],
        record['fingerprint'], binding, record['networks'],
    )


def _pending_record(path):
    record, info = _read_transaction(path)
    if (not isinstance(record, dict) or info.st_uid != 0
            or stat.S_IMODE(info.st_mode) != 0o600):
        raise PolicyError('Unsafe pending checkpoint record')
    return record


def _same_pending(pointer, record):
    return (isinstance(pointer, dict) and pointer.get('state') == 'prepared'
            and {k: v for k, v in pointer.items() if k != 'state'}
            == {k: v for k, v in record.items() if k != 'state'})


class NetworkVerification:
    def __init__(self, model, admin, binding, before, record=None):
        self.admin = admin
        self.declared = external_proxy_networks(model)
        self.partial = record is not None and record.get('schema') == 2
        self.prior = before if before is not None else False
        expected = checkpoint_network_evidence(record, binding) if self.partial else None
        self.evidence = network_snapshot(self.declared, admin, expected=expected,
                                         partial=self.partial, prior=self.prior)
        if record is not None and (sorted(self.evidence) != record['networks']
                or (not self.partial and any(row['kind'] != 'declared' for row in self.evidence.values()))):
            raise PolicyError('Checkpoint network set cannot be preserved')
        network_arm({name: row['id'] for name, row in self.evidence.items()})

    def verify(self, *, final=False):
        network_snapshot(self.declared, self.admin, expected=self.evidence,
                         partial=self.partial and not final, prior=None if final else self.prior)


def verify_interrupted_networks(record, configuration, admin, binding):
    if record['schema'] != 2:
        return
    model = json.loads(run(['/usr/bin/docker', 'compose', '--project-directory', str(PROXY),
                           '-f', '-', 'config', '--format', 'json'], configuration))
    network_snapshot(external_proxy_networks(model), admin,
                     expected=checkpoint_network_evidence(record, binding), partial=True)


def qualified_preflight(manifest, admin):
    # Read-only candidate assessment, under the same target/native locks as
    # legacy preflight. It cannot arm a writer or create recovery evidence.
    if any(path.is_symlink() for path in (STATE, PROXY, CHECKPOINTS, STATE / 'pending.json')):
        raise PolicyError('Unsafe lifecycle path')
    if (STATE / 'pending.json').exists() or (PROXY / 'docker-compose.override.yml').exists():
        raise PolicyError('Pending recovery or proxy override requires review')
    release = load_release(manifest)
    policy = release['proxy']
    docker = '/usr/bin/docker'
    original = native(docker, {'mode': 'check', 'admin_user': admin})['configuration']
    if (PROXY / 'docker-compose.yml').read_text() != original:
        raise PolicyError('Native saved and on-disk configuration drifted')
    before = proxy_state(docker)
    target = replace_image(original, policy['image'])
    model = json.loads(run([docker, 'compose', '--project-directory', str(PROXY),
                            '-f', '-', 'config', '--format', 'json'], original))
    inspect_plan(original, before, model, allow_dynamic=True)
    declared = external_proxy_networks(model)
    evidence = network_snapshot(declared, admin, prior=before)
    identities = {item['image_id_x86_64'] for item in policy['upgrade_from']} | target_ids(policy)
    if before['Image'] not in identities:
        raise PolicyError('Unreviewed source image identity')
    if native(docker, {'mode': 'check', 'admin_user': admin})['configuration'] != original or (
            PROXY / 'docker-compose.yml').read_text() != original:
        raise PolicyError('Native configuration changed during preflight')
    if before['Image'] in target_ids(policy) and original == target:
        wait_verified(target_ids(policy), policy['version'], sorted(evidence))
        network_snapshot(declared, admin, expected=evidence, prior=before)
        return {'changed': False, 'verified': True, 'version': policy['version']}
    return {'changed': False, 'upgrade_required': True, 'version': policy['version']}


def execute(manifest, admin, mode, confirmation='', recovery=None, interrupt=False, *, network_binding=None):
    guarded = network_binding is not None
    if guarded != (network_snapshot is not None and network_arm is not None):
        raise PolicyError('Incomplete guarded network verification')
    if guarded:
        _network_policy().validate_binding(network_binding)
    verification = None

    def verify_networks(*, final=False):
        if verification is not None:
            verification.verify(final=final)

    def checkpoint_read(path):
        return read_checkpoint(path, fingerprint, **({'network_binding': network_binding} if guarded else {}))

    def check_configuration(expected):
        if guarded and (native('/usr/bin/docker', {'mode': 'check', 'admin_user': admin})['configuration'] != expected
                        or (PROXY / 'docker-compose.yml').read_text() != expected):
            raise PolicyError('Native configuration changed before dispatch')
    release = load_release(manifest)
    policy = release['proxy']
    fingerprint = release_fingerprint(release)
    docker = '/usr/bin/docker'
    pending = STATE / 'pending.json'
    if any(p.is_symlink() for p in (STATE, PROXY, CHECKPOINTS, pending)):
        raise PolicyError('Unsafe lifecycle path')
    if (PROXY / 'docker-compose.override.yml').exists():
        raise PolicyError('Remove or review proxy overrides before explicit upgrade')
    if mode in ('upgrade', 'resume', 'rollback') and confirmation != CONFIRM:
        raise PolicyError('Explicit proxy plan confirmation required')
    if pending.exists() and mode not in ('resume', 'rollback'):
        raise PolicyError('Interrupted proxy upgrade requires explicit resume')
    if mode == 'resume':
        if not pending.exists():
            raise PolicyError('No pending transaction to resume')
        pointer = _pending_record(pending) if guarded else json.loads(pending.read_text())
        if recovery is not None and Path(pointer['checkpoint']) != recovery:
            raise PolicyError('Resume checkpoint differs from the guarded request')
    original = native(docker, {'mode': 'check', 'admin_user': admin})['configuration']
    if (PROXY / 'docker-compose.yml').read_text() != original:
        raise PolicyError('Native saved and on-disk configuration drifted')
    before = proxy_state(docker)
    if mode == 'rollback':
        record = checkpoint_read(recovery)
        if pending.exists():
            pointer = _pending_record(pending) if guarded else json.loads(pending.read_text())
            if pointer.get('checkpoint') != str(recovery) or (record.get('schema') == 2 and not _same_pending(pointer, record)):
                raise PolicyError('Different pending transaction; retain it')
        elif record.get('schema') == 2 and record['state'] == 'prepared':
            raise PolicyError('Prepared checkpoint requires the exact pending record')
        versions = {x['image_id_x86_64']: x['version'] for x in policy['upgrade_from']}
        versions.update({identity: policy['version'] for identity in target_ids(policy)})
        if record['old_id'] not in versions:
            raise PolicyError('Unreviewed recovery image identity')
        version = versions[record['old_id']]
        source = (recovery / 'native.yml').read_text()
        if record.get('schema') == 2 and (digest(source) != record['original_sha256']
                or digest(replace_image(source, policy['image'])) != record['target_sha256']):
            raise PolicyError('Checkpoint configuration binding mismatch')
        old = replace_image(source, record['old_image_pinned'])
        if digest(original) not in (record['original_sha256'], record['target_sha256'], digest(old)):
            raise PolicyError('Concurrent configuration changes require manual recovery review')
        if not before or before['Image'] not in {record['old_id']} | target_ids(policy):
            raise PolicyError('Unexpected proxy image during recovery')
        model = json.loads(run([docker, 'compose', '--project-directory', str(PROXY), '-f', '-', 'config', '--format', 'json'], old))
        if record.get('schema') != 2:
            recovery_networks(record, before, model)
        if guarded:
            verification = NetworkVerification(model, admin, network_binding, before, record)
        check_configuration(original)
        run([docker, 'image', 'load', '--input', str(recovery / 'previous-image.tar')])
        verify_networks()
        check_configuration(original)
        # Native StartProxy pulls before recreation. Pin the previous digest so a
        # mutable tag can never replace the checkpoint image during recovery.
        native(docker, {'mode': 'save', 'admin_user': admin, 'configuration': old,
                        'original_sha256': digest(original), 'restart': not guarded})
        if guarded:
            check_configuration(old)
            verify_networks()
            native(docker, {'mode': 'get', 'admin_user': admin, 'restart': True})
        wait_verified(record['old_id'], version, record['networks'])
        if native(docker, {'mode': 'check', 'admin_user': admin})['configuration'] != old or (PROXY / 'docker-compose.yml').read_text() != old:
            raise PolicyError('Native rollback configuration changed during recovery')
        verify_networks(final=True)
        record['state'] = 'rolled_back'
        private_json(recovery / 'transaction.json', record)
        if pending.exists():
            pending.unlink()
        return {'changed': True, 'recovered': True, 'verified': True, 'version': version, 'checkpoint': str(recovery)}
    target = replace_image(original, policy['image'])
    model = json.loads(run([docker, 'compose', '--project-directory', str(PROXY), '-f', '-', 'config', '--format', 'json'], original))
    if mode == 'resume':
        record = checkpoint_read(Path(pointer['checkpoint']))
        if not _same_pending(pointer, record):
            raise PolicyError('Pending transaction record mismatch')
        old = (Path(record['checkpoint']) / 'native.yml').read_text()
        target = replace_image(old, policy['image'])
        if record.get('schema') == 2 and (digest(old) != record['original_sha256']
                or digest(target) != record['target_sha256']):
            raise PolicyError('Checkpoint configuration binding mismatch')
        if digest(original) not in (record['original_sha256'], record['target_sha256']):
            raise PolicyError('Proxy configuration changed after interruption')
        if before and before['Image'] not in {record['old_id']} | target_ids(policy):
            raise PolicyError('Proxy content changed after interruption')
        if record.get('schema') != 2:
            recovery_networks(record, before, model)
        if guarded:
            verification = NetworkVerification(model, admin, network_binding, before, record)
    else:
        networks = inspect_plan(original, before, model, allow_dynamic=guarded)
        if guarded:
            verification = NetworkVerification(model, admin, network_binding, before)
            networks = sorted(verification.evidence)
        identities = {x['image_id_x86_64'] for x in policy['upgrade_from']} | target_ids(policy)
        if before['Image'] not in identities:
            raise PolicyError('Unreviewed source image identity')
        if before['Image'] in target_ids(policy) and original == target:
            wait_verified(target_ids(policy), policy['version'], networks)
            verify_networks(final=True)
            check_configuration(original)
            return {'changed': False, 'verified': True, 'version': policy['version']}
        if mode == 'preflight':
            return {'changed': False, 'upgrade_required': True, 'version': policy['version']}
    check_configuration(original)
    run([docker, 'pull', policy['image']])
    image = json.loads(run([docker, 'image', 'inspect', policy['image']]))[0]
    expected_digest = 'traefik@' + policy['image'].split('@')[1]
    if image['Id'] not in target_ids(policy) or image.get('Architecture') != 'amd64' or image.get('Os') != 'linux' or expected_digest not in image.get('RepoDigests', []):
        raise PolicyError('Pulled target identity differs from reviewed manifest')
    run([docker, 'compose', '--project-directory', str(PROXY), '-f', '-', 'config', '--quiet'], target)
    if mode != 'resume':
        extra = {'network_evidence': verification.evidence, 'network_binding': network_binding} if guarded else {}
        record = checkpoint(before, original, target, fingerprint, networks, **extra)
        private_json(pending, record)
    check_configuration(original)
    verify_networks()
    native(docker, {'mode': 'save', 'admin_user': admin, 'configuration': target, 'original_sha256': digest(original), 'restart': False})
    check_configuration(target)
    verify_networks()
    if interrupt:
        raise CheckpointInterrupted(record['checkpoint'], target)
    native(docker, {'mode': 'get', 'admin_user': admin, 'restart': True})
    wait_verified(target_ids(policy), policy['version'], record['networks'])
    persisted = native(docker, {'mode': 'check', 'admin_user': admin})['configuration']
    if persisted != target or (PROXY / 'docker-compose.yml').read_text() != target:
        raise PolicyError('Native target configuration changed during upgrade')
    verify_networks(final=True)
    record['state'] = 'complete'
    private_json(Path(record['checkpoint']) / 'transaction.json', record)
    pending.unlink()
    return {'changed': True, 'verified': True, 'version': policy['version'], 'checkpoint': record['checkpoint']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--admin-user', required=True)
    parser.add_argument('--mode', choices=('preflight', 'upgrade', 'resume', 'rollback'), default='preflight')
    parser.add_argument('--confirm', default='')
    parser.add_argument('--checkpoint', type=Path)
    parser.add_argument('--test-interrupt-after-save', action='store_true')
    args = parser.parse_args()
    if args.mode == 'rollback' and args.checkpoint is None:
        parser.error('rollback requires --checkpoint')
    if os.geteuid() != 0:
        parser.error('root is required')
    try:
        if STATE.is_symlink() or CHECKPOINTS.is_symlink():
            raise PolicyError('Unsafe state directory')
        for directory in (STATE, CHECKPOINTS):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(directory, 0o700)
        with (STATE / 'lock').open('a') as lock:
            os.chmod(STATE / 'lock', 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(execute(args.manifest, args.admin_user, args.mode, args.confirm, args.checkpoint, args.test_interrupt_after_save)))
    except (OSError, ValueError, KeyError, StopIteration, tarfile.TarError) as error:
        if isinstance(error, PolicyError) and str(error).startswith('EXPECTED EVALUATION'):
            print(str(error), file=__import__('sys').stderr)
        else:
            print('ERROR: explicit proxy lifecycle failed; inspect retained private checkpoint/transaction', file=__import__('sys').stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
