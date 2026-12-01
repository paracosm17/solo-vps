"""Run the explicitly confirmed native proxy lifecycle through the controller."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid


SOURCE = Path(__file__).resolve().parents[1]
CONFIRMATION = 'I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN'
MODES = ('upgrade', 'resume', 'rollback')
ADAPTER = 'ansible/module_utils/solo_vps_proxy_completion.py'
CHECKPOINT = re.compile(r'/var/lib/solo-vps/checkpoints/proxy-[A-Za-z0-9_-]{1,64}')
MAX_GENERATION = 2**63 - 1
RECEIPT_PREFIX = 'SOLO_VPS_PROXY_OPERATION_JSON='
STATES = {'ready', 'empty', 'staging', 'pending', 'running', 'terminal', 'checkpoint-interrupted',
          'released', 'unadmitted', 'blocked', 'unknown'}
OUTCOMES = {'complete', 'checkpoint-interrupted', 'failed-before-dispatch'}


class ControllerError(ValueError):
    """The guarded workflow cannot verify its inputs or outcome."""


def qualification(source):
    flags = re.findall(r'(?m)^SUPPORTED = (False|True)$', (source / ADAPTER).read_text())
    if flags not in (['False'], ['True']):
        raise ControllerError('The native proxy qualification flag could not be verified.')
    return flags == ['True']


def _generation(value):
    return type(value) is int and 1 <= value <= MAX_GENERATION


def _checkpoint(value):
    return isinstance(value, str) and CHECKPOINT.fullmatch(value) is not None


def _ticket(installation, generation):
    return {'installation_id': installation, 'operation_id': uuid.uuid4().hex, 'generation': generation}


def _read_record(path):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid() or info.st_nlink != 1 or not 0 < info.st_size <= 8192):
            raise ControllerError('The private proxy controller ticket has unsafe metadata.')
        record = json.loads(stream.read(8193))
    if not isinstance(record, dict) or set(record) != {'schema_version', 'scope', 'ticket', 'binding', 'predecessor', 'released'}:
        raise ControllerError('The private proxy controller ticket could not be verified.')
    ticket = record['ticket']
    scope = record['scope']
    binding = record['binding']
    if (type(record['schema_version']) is not int or record['schema_version'] != 1
            or type(record['released']) is not bool or not isinstance(scope, dict)
            or not isinstance(binding, dict) or set(binding) != {'mode', 'admin_user', 'checkpoint', 'manifest_sha256'}
            or binding['mode'] not in MODES
            or not isinstance(ticket, dict) or set(ticket) != {'installation_id', 'operation_id', 'generation'}
            or ticket['installation_id'] != scope.get('installation_id')
            or not isinstance(ticket['operation_id'], str) or not re.fullmatch(r'[0-9a-f]{32}', ticket['operation_id'])
            or not _generation(ticket['generation'])):
        raise ControllerError('The private proxy controller ticket could not be verified.')
    return record


def _save_record(path, record):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            json.dump(record, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(staging, path)
            descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            staging.unlink(missing_ok=True)


def _target_status(rpc, action, record):
    result = rpc(action, record['ticket'], record['binding'], record['predecessor'] if action == 'handoff' else None)
    if result.get('generation') != record['ticket']['generation']:
        raise ControllerError('The target did not verify the saved proxy ticket. The ticket remains reserved for exact retry.')
    return result


def _known_release(result):
    return (result['state'] == 'released' and result['execution_state'] == 'stopped'
            and result.get('outcome') in {'complete', 'failed-before-dispatch'})


def _known_checkpoint(result):
    return (result['state'] == 'checkpoint-interrupted' and result['execution_state'] == 'stopped'
            and result.get('outcome') == 'checkpoint-interrupted' and _checkpoint(result.get('checkpoint')))


def _matches_request(record, requested):
    binding = record['binding']
    if requested['mode'] == 'resume' and requested['checkpoint'] is None:
        requested = {**requested, 'checkpoint': binding['checkpoint']}
    return binding == requested


def _new_attempt(path, scope, binding, rpc, preflight, prior=None, *, after_generation=0):
    ticket = _ticket(scope['installation_id'], 1)
    predecessor = None
    if prior is None:
        if binding['mode'] == 'resume':
            raise ControllerError('Resume requires a stopped guarded operation with a verified checkpoint.')
        ready = rpc('prepare', ticket, binding, None)
        generation = ready.get('next_generation')
        if ready['state'] != 'ready' or not _generation(generation) or generation <= after_generation:
            raise ControllerError('The target did not verify admission for a new proxy ticket.')
    else:
        observed = _target_status(rpc, 'observe', prior)
        if (binding['mode'] not in {'resume', 'rollback'} or not _known_checkpoint(observed)
                or binding['checkpoint'] not in (None, observed['checkpoint'])):
            raise ControllerError('The saved proxy ticket must be retried in its exact mode or reconciled at its verified checkpoint.')
        generation = prior['ticket']['generation'] + 1
        if not _generation(generation):
            raise ControllerError('The target proxy ticket generation cannot be advanced.')
        binding = {**binding, 'checkpoint': observed['checkpoint']}
        predecessor = {**prior['ticket'], 'request': prior['binding']}
    preflight()
    ticket['generation'] = generation
    record = {'schema_version': 1, 'scope': scope, 'ticket': ticket, 'binding': binding,
              'predecessor': predecessor, 'released': False}
    _save_record(path, record)
    return record


def run_operation(path, scope, binding, rpc, *, preflight=lambda: None, sleep=time.sleep, timeout=31 * 60):
    """Use only a durable local ticket until the target proves release or checkpoint interruption."""
    record = _read_record(path)
    if record is not None and record['scope'] != scope:
        if not record['released'] or any(record['scope'].get(key) != scope.get(key) for key in (
            'installation_id', 'target_binding', 'ssh_host_pin',
        )):
            raise ControllerError('The saved proxy ticket belongs to a different source or target binding.')
        record = None
    if record is None or not _matches_request(record, binding):
        prior = record if record is not None and not record['released'] else None
        record = _new_attempt(path, scope, binding, rpc, preflight, prior)
    if record['released']:
        result = _target_status(rpc, 'observe', record)
        if not _known_release(result):
            raise ControllerError('The target could not confirm release of the saved proxy ticket.')
        if result['outcome'] == 'complete':
            return result
        record = _new_attempt(path, scope, binding, rpc, preflight)

    deadline = time.monotonic() + timeout
    action = 'handoff' if record['predecessor'] else 'submit'
    result = _target_status(rpc, action, record)
    if action == 'submit' and result['state'] == 'unadmitted' and result['execution_state'] == 'stopped':
        # Bound replacement to one attempt per command. Until prepare and
        # preflight both succeed, the old exact ticket stays on disk.
        record = _new_attempt(path, scope, binding, rpc, preflight, after_generation=record['ticket']['generation'])
        result = _target_status(rpc, 'submit', record)
    while True:
        if _known_checkpoint(result):
            return result
        if _known_release(result):
            _save_record(path, {**record, 'released': True})
            return result
        if (result['state'] == 'terminal' and result['execution_state'] == 'stopped'
                and result.get('outcome') in {'complete', 'failed-before-dispatch'}):
            result = _target_status(rpc, 'release', record)
            if not _known_release(result):
                raise ControllerError('Release could not be confirmed. Retry the same proxy command.')
            continue
        if result['state'] not in {'staging', 'pending', 'running', 'terminal', 'unknown'} or time.monotonic() >= deadline:
            raise ControllerError('Completion could not be confirmed. Retry the same proxy command.')
        sleep(2)
        result = _target_status(rpc, 'observe', record)


def _parse_receipt(stdout):
    receipts = [line.removeprefix(RECEIPT_PREFIX) for line in stdout.splitlines() if line.startswith(RECEIPT_PREFIX)]
    if len(receipts) != 1 or len(receipts[0]) > 2048:
        raise ControllerError('The pinned target did not return a verified proxy status. Retry the same proxy command.')
    receipt = json.loads(receipts[0])
    fields = {'state', 'execution_state', 'outcome', 'generation', 'next_generation', 'checkpoint',
              'version', 'operation_changed'}
    if (not isinstance(receipt, dict) or set(receipt) - fields or receipt.get('state') not in STATES
            or receipt.get('execution_state') not in {'running', 'stopped', 'unknown'}
            or receipt.get('outcome') not in OUTCOMES | {None, 'unknown'}
            or any(receipt.get(field) is not None and not _generation(receipt[field])
                   for field in ('generation', 'next_generation'))
            or (receipt.get('checkpoint') is not None and not _checkpoint(receipt['checkpoint']))
            or (receipt.get('version') is not None and (not isinstance(receipt['version'], str)
                  or not re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}', receipt['version'])))
            or (receipt.get('operation_changed') is not None and type(receipt['operation_changed']) is not bool)):
        raise ControllerError('The private proxy status could not be verified.')
    return receipt


def _guarded_calls(record, target, preflight_config, temporary):
    from scripts.operator_observation import pinned_ssh_args

    inventory = temporary / 'inventory.yml'
    inventory.write_text(target.inventory, encoding='utf-8')
    variables = temporary / 'proxy-private.json'
    configuration = temporary / 'preflight-config.json'
    configuration.write_text(json.dumps(preflight_config), encoding='utf-8')
    source = Path(record['source'])
    environment = {
        'PATH': os.defpath,
        'HOME': str(Path.home()),
        'ANSIBLE_CONFIG': str(source / 'ansible/ansible.cfg'),
        'ANSIBLE_COLLECTIONS_PATH': record['collections'],
        'ANSIBLE_CALLBACK_PLUGINS': str(source / 'ansible/callback_plugins'),
        'ANSIBLE_STDOUT_CALLBACK': 'solo_vps_proxy_receipt',
        'ANSIBLE_NOCOLOR': '1',
        'ANSIBLE_SSH_ARGS': pinned_ssh_args(record['ssh_host_pin'], temporary),
        'ANSIBLE_HOST_KEY_CHECKING': 'true',
        'ANSIBLE_PIPELINING': 'true',
        'ANSIBLE_RETRY_FILES_ENABLED': 'false',
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    agent = os.environ.get('SSH_AUTH_SOCK')
    if agent:
        try:
            info = Path(agent).lstat()
        except OSError:
            pass
        else:
            if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid():
                environment['SSH_AUTH_SOCK'] = agent

    def run(playbook, extra, timeout):
        command = [record['playbook'], '-i', str(inventory), str(source / 'ansible/playbooks' / playbook),
                   '--extra-vars', f'@{extra}']
        try:
            return subprocess.run(command, cwd=source, env=environment, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ControllerError('The pinned target could not be reached. Retry the same proxy command.') from exc

    def rpc(action, ticket, binding, predecessor):
        payload = {'solo_vps_proxy_operation_action': action, 'solo_vps_proxy_operation_ticket': ticket,
                   'solo_vps_proxy_operation_binding': binding}
        if predecessor is not None:
            payload['solo_vps_proxy_operation_predecessor'] = predecessor
        with open(variables, 'w', encoding='utf-8', opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            json.dump(payload, stream)
        completed = run('proxy-operation.yml', variables, 45)
        return _parse_receipt(completed.stdout)

    def preflight():
        if run('proxy-controller-preflight.yml', configuration, 120).returncode:
            raise ControllerError('Pinned target preflight failed. Review the target and the proxy ingress guard.')

    return rpc, preflight


def _guarded(args):
    import yaml
    from scripts.operator_installation import installation_lock, load, owned_path, settings, target_settings
    from scripts.operator_observation import validate_controller_paths
    from scripts.operator_release import registered_manifest

    directory, configured_paths = settings(args)
    with installation_lock(directory):
        registered = load(directory)
        if ('ssh_host_pin' not in registered or registered['pending_operation_id'] is not None
                or Path(registered['source']) != SOURCE):
            raise ControllerError('Use the registered source and target with an enrolled SSH host pin and no pending CLI update.')
        for key in ('config', 'inventory', 'playbook', 'collections'):
            if getattr(args, key) is not None and configured_paths[key] != registered[key]:
                raise ControllerError('The selected proxy controller inputs differ from the registered installation.')
        target = target_settings(registered, ssh_host_pin=registered['ssh_host_pin'])
        if target.binding != registered['target_binding']:
            raise ControllerError('The static target configuration differs from the SSH-pinned registration.')
        validate_controller_paths(Path(registered['playbook']), Path(registered['collections']))
        registered_manifest(owned_path(SOURCE, directory=True), registered['release'])
        config = yaml.safe_load(owned_path(Path(registered['config'])).read_text())
        # Supply only project values used by the checked-in, read-only preflight.
        preflight_config = {key: config[key] for key in ('admin', 'server')}
        if target_settings(registered, ssh_host_pin=registered['ssh_host_pin']) != target:
            raise ControllerError('The static target configuration changed during validation.')
        scope = {key: registered[key] for key in ('installation_id', 'ssh_host_pin', 'source', 'target_binding',
                                                   'playbook', 'collections', 'config', 'inventory')}
        release = registered['release']
        scope['source_commit'] = release['commit']
        scope['manifest_sha256'] = release['manifest_sha256']
        binding = {'mode': args.mode, 'checkpoint': args.checkpoint or None, 'admin_user': config['admin']['user'],
                   'manifest_sha256': 'sha256:' + release['manifest_sha256']}
        with tempfile.TemporaryDirectory(prefix='solo-vps-proxy-controller-', dir='/tmp') as temporary:
            rpc, preflight = _guarded_calls(registered, target, preflight_config, Path(temporary))
            return run_operation(directory / 'proxy-operation.json', scope, binding, rpc, preflight=preflight)


def _legacy(args):
    executable = args.playbook or shutil.which('ansible-playbook')
    if args.direct or not all((executable, args.inventory, args.config)):
        raise ControllerError('The legacy proxy playbook requires the configured Make inputs.')
    variables = {'solo_vps_proxy_mode': args.mode, 'solo_vps_proxy_confirm': args.confirm,
                 'solo_vps_proxy_checkpoint': args.checkpoint}
    return subprocess.run([executable, '-i', args.inventory, 'ansible/playbooks/proxy-upgrade.yml',
                           '--extra-vars', f'@{args.config}', '--extra-vars', json.dumps(variables)], cwd=SOURCE).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=MODES)
    parser.add_argument('--config')
    parser.add_argument('--inventory')
    parser.add_argument('--playbook')
    parser.add_argument('--collections')
    parser.add_argument('--confirm', default=os.environ.get('PROXY_UPGRADE_CONFIRM', ''))
    parser.add_argument('--checkpoint', default=os.environ.get('PROXY_UPGRADE_CHECKPOINT', ''))
    parser.add_argument('--direct', action='store_true')
    args = parser.parse_args()
    try:
        if args.confirm != CONFIRMATION:
            raise ControllerError('Review the proxy preflight or checkpoint and set PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN.')
        if not qualification(SOURCE):
            return _legacy(args)
        if ((args.checkpoint and (args.mode == 'upgrade' or not _checkpoint(args.checkpoint)))
                or (args.mode == 'rollback' and not args.checkpoint)):
            raise ControllerError('Select the exact proxy checkpoint for this recovery mode.')
        result = _guarded(args)
        print(json.dumps({key: result[key] for key in ('outcome', 'checkpoint', 'version', 'operation_changed')
                          if result.get(key) is not None}, sort_keys=True))
        return 0 if result['outcome'] == 'complete' else 2
    except ControllerError as exc:
        print(f'ERROR {exc}', file=sys.stderr)
    except (OSError, ValueError, KeyError, ImportError):
        print('ERROR The registered proxy controller inputs or private ticket could not be verified.', file=sys.stderr)
    except KeyboardInterrupt:
        print('The proxy controller detached. Retry the same proxy command to inspect the saved ticket.', file=sys.stderr)
        return 130
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
