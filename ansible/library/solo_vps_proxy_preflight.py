#!/usr/bin/python3
"""Stage and run the fixed proxy upgrade preflight under a target reservation."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.solo_vps_guard import GuardError, OPEN_SAFE, directory, preflight_reservation, private_lock


STATE_ROOT = Path("/var/lib/solo-vps")
OWNER_UID = 0
OWNER_GID = 0
BUNDLE = {
    "upgrade": "coolify_proxy_upgrade.py",
    "policy": "coolify_proxy_policy.py",
    "release": "coolify_release.py",
    "manifest": "release.yml",
    "networks": "solo_vps_proxy_networks.py",
    "docker": "solo_vps_proxy_docker.py",
    "bridge": "solo_vps_proxy_native.php",
}

# The legacy CLI entry point writes its own lifecycle state. Run only its fixed
# preflight branch. Load source directly so previous bytecode cannot shadow the
# staged controller bundle. The child performs runtime reads only.
READ_PREFLIGHT = """
import json
from pathlib import Path
import sys
from types import ModuleType

helpers = Path(sys.argv[1])
for name in ('coolify_release', 'coolify_proxy_policy', 'coolify_proxy_upgrade'):
    source = helpers / (name + '.py')
    helper = ModuleType(name)
    helper.__file__ = str(source)
    sys.modules[name] = helper
    exec(compile(source.read_bytes(), str(source), 'exec'), helper.__dict__)
print(json.dumps(helper.execute(helpers / 'release.yml', sys.argv[2], 'preflight')))
"""


class PreflightError(ValueError):
    def __init__(self, message, changed):
        super().__init__(message)
        self.changed = changed


@contextmanager
def _private_directory(name, parent_fd):
    try:
        os.mkdir(name, 0o700, dir_fd=parent_fd)
        changed = True
    except FileExistsError:
        changed = False
    with directory(name, OWNER_UID, parent_fd=parent_fd) as fd:
        yield fd, changed


def _normalize_private_directory(fd):
    info = os.fstat(fd)
    group_changed = info.st_gid != OWNER_GID
    mode_changed = stat.S_IMODE(info.st_mode) != 0o700
    if group_changed:
        os.fchown(fd, -1, OWNER_GID)
    if mode_changed:
        os.fchmod(fd, 0o700)
    return group_changed or mode_changed


def _install(dir_fd, name, content):
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_uid != OWNER_UID or info.st_nlink != 1:
            raise ValueError("unsafe proxy helper destination")
        if info.st_gid == OWNER_GID and stat.S_IMODE(info.st_mode) == 0o600:
            fd = os.open(name, os.O_RDONLY | OPEN_SAFE, dir_fd=dir_fd)
            with os.fdopen(fd, "rb") as existing:
                if not os.path.samestat(info, os.fstat(fd)):
                    raise ValueError("unsafe proxy helper destination")
                if existing.read(len(content) + 1) == content:
                    return False

    temp = f".{name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | OPEN_SAFE, 0o600, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            if os.fstat(fd).st_gid != OWNER_GID:
                os.fchown(fd, -1, OWNER_GID)
            os.fchmod(fd, 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(fd)
        os.replace(temp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    finally:
        try:
            os.unlink(temp, dir_fd=dir_fd)
        except FileNotFoundError:
            pass
    return True


def run_preflight(content, admin_user):
    reservation = STATE_ROOT / "operation-guard/reservation.json"
    with preflight_reservation(reservation, OWNER_UID) as root_fd:
        with _private_directory("proxy-upgrade", root_fd) as (state_fd, state_changed):
            # Legacy upgrade/resume/rollback still use this native lock.
            with private_lock(state_fd, "lock", OWNER_UID, exclusive=True, create=True):
                changed = state_changed
                try:
                    changed = _normalize_private_directory(state_fd) or changed
                    with _private_directory("helpers", state_fd) as (helper_fd, helpers_changed):
                        changed = helpers_changed or changed
                        changed = _normalize_private_directory(helper_fd) or changed
                        for name, payload in content.items():
                            changed = _install(helper_fd, name, payload) or changed
                        if changed:
                            os.fsync(helper_fd)
                except (OSError, ValueError) as exc:
                    raise PreflightError(
                        "Proxy upgrade preflight could not prepare the private proxy helpers", changed,
                    ) from exc
                return changed, _read_preflight(admin_user, changed)


def _read_preflight(admin_user, changed):
    helpers = STATE_ROOT / "proxy-upgrade/helpers"
    try:
        from ansible.module_utils import solo_vps_proxy_completion as completion
        if completion.SUPPORTED:
            return completion.qualified_preflight(helpers, admin_user)
        result = subprocess.run(
            ["/usr/bin/python3", "-B", "-I", "-c", READ_PREFLIGHT, str(helpers), admin_user],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError, subprocess.SubprocessError) as exc:
        raise PreflightError(
            "Proxy upgrade preflight checks failed; inspect the private proxy lifecycle state", changed,
        ) from exc


def main():
    module = AnsibleModule(
        argument_spec={
            "admin_user": {"type": "str", "required": True},
            **{key: {"type": "str", "required": True, "no_log": True} for key in BUNDLE},
        },
        supports_check_mode=True,
    )
    if module.check_mode:
        module.exit_json(changed=False, skipped=True)
    if os.geteuid() != OWNER_UID:
        module.fail_json(msg="root is required for proxy upgrade preflight", changed=False)
    try:
        content = {name: base64.b64decode(module.params[key], validate=True) for key, name in BUNDLE.items()}
        changed, evidence = run_preflight(content, module.params["admin_user"])
    except GuardError:
        module.fail_json(msg="target operation reservation is active or cannot be verified", changed=False)
    except PreflightError as exc:
        module.fail_json(msg=str(exc), changed=exc.changed)
    except (OSError, ValueError):
        module.fail_json(msg="Proxy upgrade preflight could not prepare the private proxy helpers", changed=False)
    module.exit_json(changed=changed, evidence=evidence)


if __name__ == "__main__":
    main()
