"""Install only the CLI files from an explicitly verified release commit."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

from scripts.operator_installation import InstallationError, installation_lock, owned_path
from scripts.operator_release import read_blobs, verify_release


BUNDLE = (
    "bin/solo-vps",
    "scripts/solo_vps_cli.py",
    "scripts/operator_bootstrap.py",
    "scripts/operator_installation.py",
    "scripts/operator_journal.py",
    "scripts/operation_record.py",
    "scripts/operator_release.py",
    "scripts/coolify_release.py",
    "scripts/validate_config.py",
    "scripts/operator_observation.py",
    "scripts/operator_update.py",
    "ansible/ansible.cfg",
    "ansible/library/solo_vps_operation_guard.py",
    "ansible/module_utils/solo_vps_guard.py",
    "ansible/playbooks/operator-status.yml",
    "ansible/callback_plugins/solo_vps_result.py",
)


def install(source: Path, tag: str, commit: str) -> Path:
    release = verify_release(source, tag, commit)
    root = Path.home() / ".local/lib/solo-vps-cli"
    binary = Path.home() / ".local/bin/solo-vps"
    current = root / "current"
    entry = current / "bin/solo-vps"
    owned_path(binary.parent, missing=True, directory=True)
    with installation_lock(root):
        if binary.is_symlink():
            if binary.readlink() != entry:
                raise InstallationError("another launcher already owns ~/.local/bin/solo-vps")
        elif binary.exists():
            raise InstallationError("another command already owns ~/.local/bin/solo-vps")
        if current.is_symlink():
            if current.readlink().name != str(current.readlink()) or len(current.readlink().name) != 40:
                raise InstallationError("unrecognized installed CLI pointer")
        elif current.exists():
            raise InstallationError("unrecognized installed CLI pointer")
        target = root / release["commit"]
        owned_path(target, missing=True, directory=True)
        files = read_blobs(source, release["commit"], BUNDLE)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=root) as temporary:
            stage = Path(temporary)
            if target.exists():
                contents = {
                    str(p.relative_to(target)) for p in target.rglob("*") if not p.is_dir() or p.is_symlink()
                }
                if contents != set(files) or any(
                    owned_path(target / n).read_bytes() != b for n, b in files.items()
                ):
                    raise InstallationError("installed CLI bundle differs from its verified release")
            else:
                checkout = stage / "bundle"
                for name, content in files.items():
                    file = checkout / name
                    file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                    file.write_bytes(content)
                    file.chmod(0o700 if name == "bin/solo-vps" else 0o600)
                checkout.rename(target)
            # A crash before either link is published can be retried using the same pinned bundle.
            if not current.is_symlink() or current.readlink() != Path(target.name):
                switch = stage / "current"
                switch.symlink_to(target.name)
                os.replace(switch, current)
            if not binary.is_symlink():
                binary.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                binary.symlink_to(entry)
    return binary
