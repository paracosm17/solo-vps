"""Account for native Coolify work within a guarded Traefik attempt."""

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from types import ModuleType

from ansible.module_utils import solo_vps_guard as guard
from ansible.module_utils.solo_vps_proxy_operation import completion_receipt, worker_resource


# Host admission stays closed until the exact native path is qualified.
SUPPORTED = False
DOCKER = ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
ENVIRONMENT = {'HOME': '/root', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'}
# Reviewed Coolify 4.7.10 OCI index, linux/amd64 manifest and image config.
COOLIFY_IMAGES = {
    'sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0',
    'sha256:c64da8b748eb98f676631304551748a028d59bd8f6313a7610ab9ba53927a16a',
    'sha256:3d9b2915a6c211473451b87e5ba31b356ce314d2a53bb9ee86b6811394182463',
}
BOOT_FILES = tuple(Path('/var/www/html') / name for name in ('app', 'bootstrap', 'config', 'composer.json', 'vendor'))
MARKER = 'SOLO_VPS_PROXY_JSON:'
MAX_EVIDENCE = 256 * 1024


class CompletionError(ValueError):
    pass


def _docker(argv, *, input=None):
    return subprocess.run(
        [*DOCKER, *argv], input=input, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, check=False, timeout=300, env=ENVIRONMENT,
    )


def _coolify_container():
    result = _docker(['inspect', '--type', 'container', 'coolify'])
    if result.returncode or len(result.stdout) > MAX_EVIDENCE:
        raise CompletionError('could not determine the native Coolify image')
    container, = json.loads(result.stdout)
    identity = container['Id']
    if (not re.fullmatch(r'[a-f0-9]{64}', identity) or container['Name'] != '/coolify'
            or container['Image'] not in COOLIFY_IMAGES or container['State']['Running'] is not True):
        raise CompletionError('unreviewed native Coolify image')
    for mount in container['Mounts']:
        destination = Path(mount['Destination'])
        if any(destination.is_relative_to(path) or path.is_relative_to(destination) for path in BOOT_FILES):
            raise CompletionError('a mount shadows reviewed Coolify code')
    return identity


def _local_host_keys():
    keys = []
    for algorithm in ('ed25519', 'ecdsa', 'rsa'):
        path = Path(f'/etc/ssh/ssh_host_{algorithm}_key.pub')
        try:
            fd = os.open(path, os.O_RDONLY | guard.OPEN_SAFE)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022):
                raise CompletionError('unsafe local SSH host key file')
            value = stream.read(16385)
        match = re.fullmatch(rb'([a-z0-9-]+) ([A-Za-z0-9+/=]+)(?: [^\r\n]*)?\n?', value)
        if not match or len(value) > 16384:
            raise CompletionError('invalid local SSH public host key')
        keys.append(b' '.join(match.groups()).decode('ascii'))
    if not keys:
        raise CompletionError('no local SSH host key was found')
    return keys


def network_binding(context, host_keys):
    return {'installation_id': context['installation_id'],
            'host_keys_sha256': hashlib.sha256(('\n'.join(sorted(set(host_keys))) + '\n').encode('ascii')).hexdigest()}


class NativeBridge:
    def __init__(self, container, php, launcher, host_keys, ledger, *, docker=_docker, arm=None):
        self.container = container
        self.php = php
        self.launcher = launcher
        self.host_keys = host_keys
        self.ledger = ledger
        self.docker = docker
        self.writer_sent = False
        self._arm = arm

    def arm_networks(self, identities):
        if self._arm is None:
            raise CompletionError('Network proof cannot be bound')
        self._arm(identities)
        self._arm = None

    @staticmethod
    def _result(value, nonce, mode, *, restart):
        result_keys = {'configuration', 'nonce', 'mode', 'listener_completed', 'ssh_calls', 'batch_calls'}
        if mode == 'network-model':
            result_keys.add('network_model')
        if (not isinstance(value, dict) or set(value) != result_keys or value['nonce'] != nonce
                or value['mode'] != mode or value['listener_completed'] is not restart
                or type(value['ssh_calls']) is not int or type(value['batch_calls']) is not int
                or not 0 <= value['batch_calls'] <= value['ssh_calls'] <= 1024):
            raise CompletionError('native work did not return a verified receipt')
        config = value['configuration']
        if mode == 'network-model':
            model = value['network_model']
            if (restart or config is not None or value['ssh_calls'] or value['batch_calls']
                    or not isinstance(model, dict) or model.keys() != {'ensure', 'running', 'services'}
                    or any(not isinstance(model[key], list) for key in model)):
                raise CompletionError('invalid native network model evidence')
        elif mode == 'qualify':
            if config is not None or value['ssh_calls'] < 1:
                raise CompletionError('native transport qualification omitted its acknowledgement')
        elif not isinstance(config, str) or not 0 < len(config) <= MAX_EVIDENCE:
            raise CompletionError('native configuration evidence is invalid')
        if (restart or mode == 'save') and not value['batch_calls']:
            raise CompletionError('native write did not report a scoped SSH batch')
        return value

    def invoke(self, docker, payload):
        if docker != DOCKER[0] or not self.php.startswith('<?php\n'):
            raise CompletionError('unexpected native bridge executable')
        nonce = secrets.token_hex(32)
        mode = payload['mode']
        restart = payload.get('restart', False)
        if mode not in {'check', 'qualify', 'network-model'} or restart:
            self.writer_sent = True
        result = self.docker(
            ['exec', '-i', self.container, 'php', '-d', 'opcache.enable_cli=0', '-r', self.php[6:]],
            input=json.dumps({**payload, 'nonce': nonce, 'launcher': str(self.launcher), 'host_keys': self.host_keys}),
        )
        # A native shell can ignore a Docker failure even when the PHP call returns zero.
        if (result.returncode or not self.ledger.clean() or len(result.stdout) > MAX_EVIDENCE
                or not result.stdout.startswith(MARKER)):
            raise CompletionError('native proxy completion remained uncertain')
        value = json.loads(result.stdout[len(MARKER):], object_pairs_hook=guard._unique_fields)
        return self._result(value, nonce, mode, restart=restart)


def _module(name, code, directory):
    runtime = ModuleType(name)
    runtime.__file__ = str(directory / 'scripts' / f'{name}.py')
    runtime.__package__ = ''
    sys.modules[name] = runtime
    exec(compile(code, runtime.__file__, 'exec'), runtime.__dict__)
    return runtime


def _stage(dir_fd, name, content, mode=0o600):
    if guard.read_private(dir_fd, name, 0) is not None:
        raise CompletionError('a native bridge artifact already exists')
    guard.write_private(dir_fd, name, 0, content)
    if mode != 0o600:
        fd = os.open(name, os.O_RDONLY | guard.OPEN_SAFE, dir_fd=dir_fd)
        try:
            os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)


def _build_bridge(context, directory, dir_fd):
    docker_source = worker_resource(context, 'docker')
    docker_wrapper = _module('solo_vps_proxy_docker', docker_source, directory)
    ledger = docker_wrapper.DockerOutcome(directory, network_ids={})
    ledger.initialize()

    def wrapper_source(identities):
        return b'#!/usr/bin/python3 -I\n' + docker_source + (
            f'\nraise SystemExit(bridge_main({str(directory)!r}, {str(directory / "docker-original")!r}, network_ids={identities!r}))\n'
        ).encode('ascii')

    wrapper = wrapper_source({})
    launcher = directory / 'native-launcher'
    _stage(dir_fd, launcher.name, worker_resource(context, 'batch'), 0o700)
    _stage(dir_fd, 'docker-original', b'')
    _stage(dir_fd, 'docker-wrapper', wrapper, 0o755)
    php = worker_resource(context, 'bridge').decode('utf-8')
    def arm(identities):
        # Replace the existing unarmed executable only after qualification and
        # before a native writer. No additional recovery state is introduced.
        ledger.bind_network_ids(identities)
        with guard.directory(directory, 0, require_mode=0o700) as fd:
            opened = os.open('docker-wrapper', os.O_RDONLY | guard.OPEN_SAFE, dir_fd=fd)
            with os.fdopen(opened, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                        or stat.S_IMODE(info.st_mode) != 0o755 or stream.read(len(wrapper) + 1) != wrapper):
                    raise CompletionError('Unexpected unarmed Docker wrapper')
            guard.write_private(fd, 'docker-wrapper', 0, wrapper_source(identities))
            opened = os.open('docker-wrapper', os.O_RDONLY | guard.OPEN_SAFE, dir_fd=fd)
            try:
                os.fchmod(opened, 0o755)
                os.fsync(opened)
            finally:
                os.close(opened)

    return NativeBridge(_coolify_container(), php, launcher, _local_host_keys(), ledger, arm=arm)


def read_network_snapshot(bridge, networks, declared, admin, *, expected=None, partial=False, prior=None, native=None):
    native = bridge.invoke if native is None else native
    payload = {'mode': 'network-model', 'admin_user': admin}
    model = native(DOCKER[0], payload)['network_model']
    ensure, _, _ = networks.validate_model(model)
    inventory = bridge.ledger.network_inventory(sorted(set(declared) | ensure | set(expected or {})))
    if prior is False:
        if inventory['proxy'] is not None:
            raise CompletionError('Proxy appeared during network observation')
    elif prior is not None:
        current = inventory['proxy']
        prior_ids = {name: item['NetworkID'] for name, item in prior['NetworkSettings']['Networks'].items()}
        if (current is None or current['id'] != prior['Id']
                or {name: item['id'] for name, item in current['attachments'].items()} != prior_ids):
            raise CompletionError('Proxy identity changed during network observation')
    if native(DOCKER[0], payload)['network_model'] != model:
        raise CompletionError('Native model changed during network observation')
    return networks.classify(declared, model, inventory, expected=expected, partial=partial)


def _runtime(context, bridge):
    directory = context['worker_path'].parent
    _module('coolify_release', worker_resource(context, 'release'), directory)
    networks = _module('solo_vps_proxy_networks', worker_resource(context, 'networks'), directory)
    policy = _module('coolify_proxy_policy', worker_resource(context, 'policy'), directory)
    upgrade = _module('coolify_proxy_upgrade', worker_resource(context, 'upgrade'), directory)

    def checked(argv, stdin=None):
        program, *args = argv
        if program != DOCKER[0]:
            raise CompletionError('unexpected standalone proxy writer')
        result = bridge.ledger.execute(args, input=stdin, capture_output=True)
        if result.returncode:
            raise CompletionError('guarded Docker command did not finish definitively')
        return result.stdout

    policy.run = upgrade.run = checked
    upgrade.native = bridge.invoke

    def snapshot(declared, admin, **options):
        return read_network_snapshot(bridge, networks, declared, admin, **options)

    upgrade.network_snapshot = snapshot
    upgrade.network_arm = bridge.arm_networks
    return upgrade


def _preflight_native(bridge, docker, payload):
    if payload.get('mode') not in ('check', 'network-model') or payload.get('restart', False):
        raise CompletionError('Native writer refused in preflight')
    return bridge.invoke(docker, payload)


def qualified_preflight(helpers, admin):
    """Use the reviewed runtime projection without staging a native launcher.

    Caller holds the existing target reservation lock and native lock.
    The temporary inventory ledger is never a recovery/admission record.
    """
    if not SUPPORTED:
        raise CompletionError('Native adapter admission is closed')
    directory = helpers.parent
    modules = {}
    for name in ('coolify_release', 'coolify_proxy_policy', 'solo_vps_proxy_networks',
                 'solo_vps_proxy_docker', 'coolify_proxy_upgrade'):
        source = helpers / (name + '.py')
        modules[name] = _module(name, source.read_bytes(), directory)
    upgrade = modules['coolify_proxy_upgrade']
    networks = modules['solo_vps_proxy_networks']
    with tempfile.TemporaryDirectory(prefix='preflight-read-', dir=directory) as temporary:
        ledger = modules['solo_vps_proxy_docker'].DockerOutcome(Path(temporary), network_ids={})
        ledger.initialize()
        # Valid request syntax, but intentionally no scope/launcher on disk.
        launcher = Path('/var/lib/solo-vps/operation-guard') / ('proxy-' + secrets.token_hex(32)) / 'native-launcher'
        bridge = NativeBridge(_coolify_container(), (helpers / 'solo_vps_proxy_native.php').read_text(),
                              launcher, _local_host_keys(), ledger)

        def native(docker, payload):
            return _preflight_native(bridge, docker, payload)

        def checked(argv, stdin=None):
            program, *args = argv
            if program != DOCKER[0]:
                raise CompletionError('Unexpected preflight executable')
            return ledger.preflight_read(args, input=stdin)

        def snapshot(declared, admin_user, **options):
            return read_network_snapshot(bridge, networks, declared, admin_user, native=native, **options)

        modules['coolify_proxy_policy'].run = upgrade.run = checked
        upgrade.native = native
        upgrade.network_snapshot = snapshot
        result = upgrade.qualified_preflight(helpers / 'release.yml', admin)
        if bridge.writer_sent or not ledger.pristine():
            raise CompletionError('Preflight was not read-only')
        return result


def _interrupted(context, bridge, upgrade, state_fd, error, manifest):
    checkpoint = error.checkpoint
    request = context['request']
    if not request['interrupt'] or not bridge.ledger.clean() or (
        request['checkpoint'] is not None and Path(request['checkpoint']) != checkpoint
    ):
        return None
    pending = guard.read_private_json(state_fd, 'pending.json', 0)
    fingerprint = upgrade.release_fingerprint(upgrade.load_release(manifest))
    binding = network_binding(context, bridge.host_keys)
    record = upgrade.read_checkpoint(checkpoint, fingerprint, network_binding=binding)
    if (pending != record or pending['checkpoint'] != str(checkpoint)
            or record['target_sha256'] != upgrade.digest(error.configuration)):
        return None
    observed = bridge.invoke(DOCKER[0], {'mode': 'check', 'admin_user': request['admin_user']})
    if observed['configuration'] != error.configuration or (upgrade.PROXY / 'docker-compose.yml').read_text() != error.configuration:
        return None
    upgrade.verify_interrupted_networks(record, error.configuration, request['admin_user'], binding)
    return completion_receipt(context, 'checkpoint-interrupted', {'checkpoint': str(checkpoint)})


def run(context):
    """Produce a terminal receipt only after native and Docker closure."""
    directory = context['worker_path'].parent
    request = context['request']
    predispatch = {'reason': 'pre-mutation-check-failed'}
    bridge = None
    try:
        with guard.directory(directory, 0, require_mode=0o700) as dir_fd:
            bridge = _build_bridge(context, directory, dir_fd)
            bridge.invoke(DOCKER[0], {'mode': 'qualify', 'admin_user': request['admin_user']})
            upgrade = _runtime(context, bridge)
            _stage(dir_fd, 'release.yml', worker_resource(context, 'manifest'))
        for target in (upgrade.STATE, upgrade.CHECKPOINTS):
            with guard.directory(target, 0, create_mode=0o700, require_mode=0o700):
                pass
        with guard.directory(upgrade.STATE, 0, require_mode=0o700) as state:
            with guard.private_lock(state, 'lock', 0, exclusive=True, create=True):
                manifest = directory / 'release.yml'
                try:
                    result = upgrade.execute(
                        manifest, request['admin_user'], request['mode'], upgrade.CONFIRM,
                        Path(request['checkpoint']) if request['checkpoint'] is not None else None,
                        request['interrupt'], network_binding=network_binding(context, bridge.host_keys),
                    )
                except upgrade.CheckpointInterrupted as error:
                    return _interrupted(context, bridge, upgrade, state, error, manifest)
        if not bridge.ledger.clean() or result.get('verified') is not True:
            return None
    except (OSError, ValueError, LookupError, RecursionError, subprocess.SubprocessError):
        if bridge is None or (not bridge.writer_sent and bridge.ledger.pristine()):
            return completion_receipt(context, 'failed-before-dispatch', predispatch)
        return None
    evidence = {'changed': result['changed'], 'version': result['version'], 'checkpoint': result.get('checkpoint')}
    return completion_receipt(context, 'complete', evidence)
