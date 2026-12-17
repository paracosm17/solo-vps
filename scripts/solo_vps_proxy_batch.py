#!/usr/bin/python3
"""Run one reserved Coolify SSH batch with a private Docker executable mount."""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys


GUARD = Path('/var/lib/solo-vps/operation-guard')
DOCKER = Path('/usr/bin/docker')
SUDO = '/usr/bin/sudo'
PYTHON = '/usr/bin/python3'
ENVIRONMENT = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
READY = 'SOLO_VPS_PROXY_NAMESPACE_OK'
PRIVATE_FILE = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class BatchError(ValueError):
    pass


def user_shell(admin: str) -> list[str]:
    return [SUDO, '-nH', '-u', admin, '--', '/bin/bash', '--noprofile', '--norc']


def _namespace(pid: str | int) -> int:
    return Path(f'/proc/{pid}/ns/mnt').stat().st_ino


def _private_regular(path: Path, mode: int) -> None:
    info = path.lstat()
    if not (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == mode):
        raise BatchError('unsafe reserved batch file')


def _admin(scope: Path) -> str:
    for path in (GUARD.parent, GUARD, scope):
        info = path.lstat()
        if not (stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022):
            raise BatchError('unsafe scope directory')
        if path != GUARD.parent and stat.S_IMODE(info.st_mode) != 0o700:
            raise BatchError('unprotected scope directory')
    name = os.environ.get('SUDO_USER', '')
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}', name):
        raise BatchError('expected the managed SSH user')
    account = pwd.getpwnam(name)
    if account.pw_uid == 0 or (os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')) != (
        str(account.pw_uid), str(account.pw_gid),
    ):
        raise BatchError('unexpected sudo identity')
    fd = os.open(scope / 'operation.json', os.O_RDONLY | PRIVATE_FILE)
    with os.fdopen(fd, 'rb') as token:
        info = os.fstat(token.fileno())
        if not (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 16384):
            raise BatchError('unsafe scope token')
        recorded = json.loads(token.read(16385))
    if recorded['phase'] != 'running' or recorded['request']['admin_user'] != name:
        raise BatchError('batch scope is inactive or belongs to another administrator')
    return name


def _verify_files(scope: Path) -> None:
    _private_regular(scope / 'native-launcher', 0o700)
    _private_regular(scope / 'docker-original', 0o600)
    _private_regular(scope / 'docker-wrapper', 0o755)
    info = DOCKER.lstat()
    if not (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
            and info.st_mode & stat.S_IXUSR):
        raise BatchError('unrecognized local Docker binary')


def _check_docker_path(admin: str) -> None:
    for command in (
        user_shell(admin) + ['-c', 'command -v docker'],
        user_shell(admin) + ['-c', 'sudo -n -- /bin/bash --noprofile --norc -c "command -v docker"'],
    ):
        result = subprocess.run(command, env=ENVIRONMENT, check=True, capture_output=True, text=True, timeout=10)
        if result.stdout.strip() != str(DOCKER):
            raise BatchError('Docker resolution escapes the reserved executable')


def run_isolated(scope: Path, admin: str, *, check_only: bool) -> int:
    if _namespace(os.getppid()) == _namespace('self'):
        raise BatchError('refusing to mount in the caller namespace')
    _verify_files(scope)
    original = scope / 'docker-original'
    wrapper = scope / 'docker-wrapper'
    # Keep a private alias to the original inode before shadowing Docker.
    for source, target in ((DOCKER, original), (wrapper, DOCKER)):
        subprocess.run(['/usr/bin/mount', '--bind', str(source), str(target)],
                       env=ENVIRONMENT, check=True, capture_output=True, timeout=10)
    _check_docker_path(admin)
    if check_only:
        result = subprocess.run(user_shell(admin) + ['-c', 'docker version --format "{{.Server.Version}}"'],
                                env=ENVIRONMENT, check=True, capture_output=True, text=True, timeout=15)
        if not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.]+)?', result.stdout.strip()):
            raise BatchError('Docker did not answer through the reserved executable')
        print(READY)
        return 0
    return subprocess.run(user_shell(admin) + ['-se'], env=ENVIRONMENT, check=False).returncode


def launch(script: Path, args: list[str]) -> int:
    scope = script.parent
    if os.geteuid() != 0 or scope.parent != GUARD or script.name != 'native-launcher' or not re.fullmatch(
        r'proxy-[a-f0-9]{64}', scope.name,
    ):
        raise BatchError('expected a root invocation from a private proxy scope')
    if args not in ([], ['--check'], ['--inside'], ['--inside', '--check']):
        raise BatchError('unknown proxy batch action')
    admin = _admin(scope)
    if args and args[0] == '--inside':
        return run_isolated(scope, admin, check_only=args[-1] == '--check')
    env = {**ENVIRONMENT, **{key: os.environ.get(key, '') for key in ('SUDO_USER', 'SUDO_UID', 'SUDO_GID')}}
    result = subprocess.run(
        ['/usr/bin/unshare', '--mount', '--propagation', 'private', '--', PYTHON, '-I', '-B', str(script), '--inside', *args],
        env=env, check=False,
    )
    return result.returncode


if __name__ == '__main__':
    try:
        rc = launch(Path(__file__), sys.argv[1:])
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
        print('The scoped proxy SSH batch could not be completed.', file=sys.stderr)
        rc = 2
    raise SystemExit(rc)
