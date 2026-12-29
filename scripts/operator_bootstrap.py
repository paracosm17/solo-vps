"""Install only the CLI files from an explicitly verified release commit."""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile

from scripts.operator_installation import InstallationError, installation_lock, owned_path
from scripts.operator_release import ReleaseError, clone_url, read_blobs, resolve_release, target_release, verify_release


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
    "scripts/operator_queries.py",
    "scripts/operator_next.py",
    "scripts/operator_versions.py",
    "scripts/operator_move.py",
    "scripts/operator_backup.py",
    "scripts/recovery_kit.py",
    "scripts/operator_setup.py",
    "scripts/setup_host.py",
    "scripts/configure_human_admin_key.py",
    "scripts/prepare_access.py",
    "scripts/operator_update.py",
    "scripts/prepare_source_update.py",
    "ansible/ansible.cfg",
    "ansible/library/solo_vps_operation_guard.py",
    "ansible/module_utils/solo_vps_guard.py",
    "ansible/module_utils/solo_vps_setup.py",
    "ansible/playbooks/operator-status.yml",
    "ansible/callback_plugins/solo_vps_result.py",
)
STABLE_FILES = (
    "scripts/operator_stable.py",
    "scripts/stable_release.py",
    "scripts/stable_host.py",
    "scripts/coolify_upgrade_checkpoint.py",
    "scripts/coolify_proxy_policy.py",
    "scripts/inspect_coolify_proxy.py",
    "scripts/inspect_coolify_sentinel.py",
    "config/coolify-release.yml",
    "ansible/roles/coolify/templates/docker-compose.solo-vps.yml.j2",
    "ansible/module_utils/solo_vps_stable.py",
)

EXISTING_FILES = ("scripts/existing_common.py", "scripts/operator_custody.py",
                  "scripts/operator_fleet.py", "scripts/fleet_evidence.py", "scripts/operator_reader.py",
                  "scripts/operator_notes.py")

MINI_FILES = (
    "scripts/agent_guide.py",
    "scripts/operator_mini.py",
    "scripts/mini_model.py",
    "scripts/mini_target.py",
    "scripts/operator_autopilot.py",
    "scripts/operator_replacement.py",
)


def fetch_install(tag: str | None, commit: str | None) -> Path:
    """Fetch only the official release into a disposable checkout. Never change registration."""
    from scripts.prepare_source_update import SourceUpdateError, git

    identity = resolve_release(tag) if tag else target_release()[0]
    if commit is not None and identity["commit"] != commit:
        raise InstallationError("the published commit differs from the requested pin")
    with tempfile.TemporaryDirectory(prefix="solo-cli-") as tmp:
        root = Path(tmp)
        source = root / "source"
        try:
            git("clone", "--no-checkout", "--branch", identity["tag"], "--depth", "1",
                clone_url(identity["repository"]), str(source), cwd=root)
            git("checkout", "--detach", identity["commit"], cwd=source)
        except SourceUpdateError as exc:
            raise InstallationError("could not fetch the exact published checkout") from exc
        return install(source, identity["tag"], identity["commit"])


def install(source: Path, tag: str, commit: str | None = None) -> Path:
    release = verify_release(source, tag, commit)
    try:
        bundle = BUNDLE if tag in ("v0.3.0", "0.3.0") else BUNDLE + STABLE_FILES
        if not tag.removeprefix("v").startswith("0."):
            bundle += MINI_FILES
            if not tag.removeprefix("v").startswith("1.0."):
                bundle += EXISTING_FILES
        files = read_blobs(source, release["commit"], bundle)
    except ReleaseError as exc:
        raise InstallationError("this release does not provide a verifiable compatible CLI bundle") from exc
    if set(files) != set(bundle):
        raise InstallationError("the CLI bundle is incomplete")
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
            if not re.fullmatch(r"(?:v[234]-)?[0-9a-f]{40}", str(current.readlink())):
                raise InstallationError("unrecognized installed CLI pointer")
        elif current.exists():
            raise InstallationError("unrecognized installed CLI pointer")
        # A previous launcher may have fetched this exact commit with only
        # the v1 or v2 file list. Preserve that directory, switch atomically.
        prefix = "" if bundle == BUNDLE else "v2-" if bundle == BUNDLE + STABLE_FILES else "v3-"
        if "scripts/operator_custody.py" in bundle:
            prefix = "v4-"
        target = root / (prefix + release["commit"])
        owned_path(target, missing=True, directory=True)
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
