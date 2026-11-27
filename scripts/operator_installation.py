"""Read and persist the operator's single installation per external state directory."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid

import yaml

from scripts.validate_config import ConfigError, validate_config
from scripts.operation_record import OperationRecordStore, registration_result
from scripts.operator_release import verify_release
from scripts.operator_observation import ObservationError, validate_controller_paths


class InstallationError(ValueError):
    pass


def owned_path(value: Path, *, missing: bool = False, directory: bool = False) -> Path:
    """Reject links and writable/foreign ancestors before using an operator-owned path."""
    path = value.expanduser().absolute()
    if ".." in path.parts:
        raise InstallationError("use a path without parent traversal")
    private_ancestor = False
    for part in (*reversed(path.parents), path):
        try:
            st = part.lstat()
        except FileNotFoundError:
            if missing:
                return path
            raise InstallationError("a configured installation path is missing") from None
        if stat.S_ISLNK(st.st_mode) or st.st_uid not in (0, os.geteuid()):
            raise InstallationError("unsafe installation path owner or symbolic link")
        sticky_root = part != path and st.st_uid == 0 and st.st_mode & stat.S_ISVTX
        if not private_ancestor and st.st_mode & 0o022 and not sticky_root:
            raise InstallationError("an installation path is writable by another user")
        if part != path and not stat.S_ISDIR(st.st_mode):
            raise InstallationError("installation path requires a directory")
        if stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o077:
            private_ancestor = True
    if st.st_uid != os.geteuid() or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise InstallationError("installation path has the wrong type or owner")
    return path


def settings(args) -> tuple[Path, dict[str, str]]:
    def env(key, default):
        return Path(os.environ.get(key) or default).expanduser().absolute()

    base = env("SOLO_VPS_DATA_BASE", os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    data = env("SOLO_VPS_DATA_DIR", base / "solo-vps")
    state = env("SOLO_VPS_STATE_DIR", data / "state") / "cli"
    cfg = env("SOLO_VPS_CONFIG_DIR", data / "config")
    tools = env("SOLO_VPS_TOOLCHAIN_DIR", data / "toolchain")
    paths = {
        "config": env("CONFIG", cfg / "config.yml"),
        "inventory": env("INVENTORY", cfg / "hosts.yml"),
        "playbook": env("ANSIBLE_PLAYBOOK", env("QA_VENV", tools / "qa") / "bin/ansible-playbook"),
        "collections": env(
            "ANSIBLE_COLLECTIONS_PATH", env("QA_COLLECTIONS_DIR", tools / "ansible-collections")
        ),
    }
    for key in paths:
        if getattr(args, key, None):
            paths[key] = Path(getattr(args, key)).expanduser().absolute()
    return state, {key: str(path) for key, path in paths.items()}


def target_settings(paths: dict) -> tuple[str, str | None]:
    try:
        config = yaml.safe_load(owned_path(Path(paths["config"])).read_text())
        inventory = yaml.safe_load(owned_path(Path(paths["inventory"])).read_text())
        validate_config(config)
        # The maintained Make installation has one static YAML inventory and one target.
        hosts = inventory["all"]["hosts"]
        if set(inventory) != {"all"} or set(inventory["all"]) != {"hosts"} or len(hosts) != 1:
            raise InstallationError("select a single-target static inventory")
        ((name, target),) = hosts.items()
        if (
            target["ansible_host"] != config["server"]["host"]
            or target["ansible_user"] != config["admin"]["user"]
        ):
            raise InstallationError("select the matching managed-admin inventory and config")
        material = [name, target, config["server"]["host"], config["admin"]["user"]]
        binding = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
        return binding, config.get("coolify", {}).get("sentinel_url")
    except (ConfigError, AttributeError, KeyError, TypeError, ValueError, yaml.YAMLError, UnicodeError) as exc:
        if isinstance(exc, InstallationError):
            raise
        raise InstallationError("invalid installation config or inventory") from exc


@contextmanager
def installation_lock(directory: Path):
    owned_path(directory, missing=True, directory=True)
    for part in (*reversed(directory.parents), directory):
        if not part.exists():
            part.mkdir(mode=0o700, exist_ok=True)
    owned_path(directory, directory=True)
    if stat.S_IMODE(directory.stat().st_mode) != 0o700:
        raise InstallationError("CLI state directory must be private (0700)")
    descriptor = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def load(directory: Path) -> dict:
    owned_path(directory, missing=True, directory=True)
    path = directory / "installation.json"
    if not os.path.lexists(path):
        raise InstallationError("installation not registered; run solo-vps register")
    owned_path(path)
    if stat.S_IMODE(directory.stat().st_mode) != 0o700 or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise InstallationError("CLI registration requires private state permissions (0700/0600)")
    if path.stat().st_size > 64 * 1024:
        raise InstallationError("installation record exceeds size limit")
    try:
        result = json.loads(path.read_bytes())
        if type(result["schema_version"]) is not int or result["schema_version"] != 1:
            raise InstallationError("unsupported installation schema, registration preserved")
        if not re.fullmatch("[0-9a-f]{32}", result["registration_operation_id"]):
            raise InstallationError("invalid installation record")
        if type(result["registration_reported"]) is not bool or not re.fullmatch(
            "[0-9a-f]{64}", result["target_binding"]
        ):
            raise InstallationError("invalid installation record")
        pending = result["pending_operation_id"]
        if pending is not None and not re.fullmatch("[0-9a-f]{32}", pending):
            raise InstallationError("invalid installation record")
        release = result["release"]
        if (
            not re.fullmatch(r"v?\d+\.\d+\.\d+", release["tag"])
            or not re.fullmatch(r"\d+\.\d+\.\d+", release["coolify_version"])
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", release["fingerprint"])
            or not re.fullmatch(r"[a-f0-9]{64}", release["manifest_sha256"])
        ):
            raise InstallationError("invalid installation record")
        if not re.fullmatch("[0-9a-f]{32}", result["installation_id"]):
            raise InstallationError("invalid installation identity")
        if not re.fullmatch("[0-9a-f]{40}", result["release"]["commit"]):
            raise InstallationError("invalid registered source identity")
        for key in ("source", "config", "inventory", "playbook", "collections"):
            if not Path(result[key]).is_absolute():
                raise InstallationError("invalid registered controller path")
        return result
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise InstallationError("invalid installation record") from exc


def save(directory: Path, record: dict) -> None:
    name = directory / "installation.json"
    owned_path(name, missing=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as staged:
        try:
            json.dump(record, staged, sort_keys=True)
            staged.write("\n")
            staged.flush()
            os.fsync(staged.fileno())
            os.replace(staged.name, name)
            dir_fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def register(args, verifier=verify_release) -> str:
    directory, paths = settings(args)
    source = owned_path(Path(args.source), directory=True)
    if any(Path(value).is_relative_to(source) for value in [directory, *paths.values()]):
        raise InstallationError("keep installation state and controller inputs outside the source checkout")
    binding, _ = target_settings(paths)
    try:
        validate_controller_paths(
            Path(paths["playbook"]), Path(paths["collections"]), allow_missing=True
        )
    except ObservationError as exc:
        raise InstallationError("unsafe Ansible controller path; run make qa-tools or select trusted paths") from exc
    owned_path(directory, missing=True, directory=True)
    exists = os.path.lexists(directory / "installation.json")
    previous = load(directory) if exists else None
    pin = previous["release"]["commit"] if previous else args.commit
    if args.commit and args.commit != pin:
        raise InstallationError("this installation already has another registered revision")
    release = verifier(source, args.tag, pin)
    identity = dict(**paths, source=str(source), release=release, target_binding=binding)
    with installation_lock(directory):
        if os.path.lexists(directory / "installation.json"):
            record = load(directory)
            if any(record.get(key) != value for key, value in identity.items()):
                raise InstallationError(
                    "conflicting registration; select the original inputs or a separate state directory"
                )
        else:
            record = dict(
                schema_version=1,
                installation_id=uuid.uuid4().hex,
                **identity,
                registered_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                registration_operation_id=uuid.uuid4().hex,
                registration_reported=False,
                pending_operation_id=None,
            )
            save(directory, record)
        if not record["registration_reported"]:
            result = registration_result(
                release["commit"],
                release["coolify_version"],
                record["registration_operation_id"],
                record["registered_at"],
            )
            OperationRecordStore(directory).publish(result)
            record["registration_reported"] = True
            save(directory, record)
    return record["installation_id"]
