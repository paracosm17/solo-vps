"""Read and persist the operator's single installation per external state directory."""

from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
from ipaddress import IPv6Address, ip_address
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
import uuid


from scripts.validate_config import ConfigError, validate_config
from scripts.operation_record import OperationRecordStore, registration_result
from scripts.operator_journal import OperationJournal
from scripts.operator_release import verify_release
from scripts.operator_observation import ObservationError, validate_controller_paths


class InstallationError(ValueError):
    pass


class RegistrationRequired(InstallationError):
    """There is no recorded installation at the selected state root."""


# SSH encodes the algorithm and 32-byte key as length-prefixed byte strings.
ED25519_WIRE_HEADER = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
DNS_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


@dataclass(frozen=True)
class TargetSettings:
    binding: str
    sentinel_url: str | None
    inventory: str
    host: str
    port: int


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


def target_settings(paths: dict, *, ssh_host_pin: dict | None = None) -> TargetSettings:
    return target_bytes(owned_path(Path(paths["config"])).read_bytes(),
                        owned_path(Path(paths["inventory"])).read_bytes(), ssh_host_pin=ssh_host_pin)


def target_bytes(config_bytes, inventory_bytes, *, ssh_host_pin=None) -> TargetSettings:
    """Validate static configuration without following any embedded paths."""
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise InstallationError("PyYAML is required for host configuration") from exc
    try:
        config = yaml.safe_load(config_bytes.decode())
        inventory = yaml.safe_load(inventory_bytes.decode())
        validate_config(config)
        # The maintained Make installation has one static YAML inventory and one target.
        hosts = inventory["all"]["hosts"]
        if (
            set(inventory) != {"all"} or set(inventory["all"]) != {"hosts"}
            or not isinstance(hosts, dict) or len(hosts) != 1
        ):
            raise InstallationError("select a single-target static inventory")
        ((name, target),) = hosts.items()
        if not isinstance(name, str) or not name or not isinstance(target, dict):
            raise InstallationError("select a named static inventory host with SSH settings")
        allowed = {
            "ansible_host", "ansible_user", "ansible_connection", "ansible_port",
            "ansible_ssh_private_key_file",
        }
        if target.keys() - allowed or target.get("ansible_connection", "ssh") != "ssh":
            raise InstallationError("inventory must use only the supported SSH connection settings")
        host, user = target.get("ansible_host"), target.get("ansible_user")
        if host != config["server"]["host"] or user != config["admin"]["user"]:
            raise InstallationError("select the matching managed-admin inventory and config")
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", host):
            address, scoped, scope = host.partition("%")
            if scoped and not re.fullmatch(r"[a-zA-Z0-9_.-]+", scope):
                raise InstallationError("inventory requires a literal SSH host or alias")
            IPv6Address(address)
        port = target.get("ansible_port", 22)
        if type(port) is not int or not 1 <= port <= 65535:
            raise InstallationError("inventory SSH port must be an integer from 1 to 65535")
        if "ansible_ssh_private_key_file" in target:
            identity = target["ansible_ssh_private_key_file"]
            if (
                not isinstance(identity, str) or not identity or identity != identity.strip()
                or re.search(r'[\x00-\x1f\x7f%$"\\]', identity)
                or any(token in identity for token in ("{{", "{#"))
            ):
                raise InstallationError("inventory SSH identity must be a literal file path")
        material = [name, target, host, user]
        binding = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
        connection = {**target, "ansible_connection": "ssh"}
        if ssh_host_pin is not None:
            connection.update(ansible_host=ssh_host_pin["host"], ansible_port=ssh_host_pin["port"])
        isolated = {"all": {"hosts": {"solo_vps": connection}}}
        return TargetSettings(
            binding, config.get("coolify", {}).get("sentinel_url"), yaml.safe_dump(isolated), host, port
        )
    except (ConfigError, AttributeError, KeyError, TypeError, ValueError, yaml.YAMLError, UnicodeError) as exc:
        if isinstance(exc, InstallationError):
            raise
        raise InstallationError("invalid installation config or inventory") from exc


def _literal_connect_host(host: str) -> str:
    if "%" not in host:
        try:
            return str(ip_address(host))
        except ValueError:
            pass
    try:
        # Exclude obsolete IPv4 spellings that the system resolver treats as IP literals.
        socket.inet_aton(host)
    except (OSError, ValueError):
        dns = host.removesuffix(".")
        if (
            0 < len(dns) <= 253
            and not re.fullmatch(r"[0-9.]+", dns)
            and all(DNS_LABEL.fullmatch(label) for label in dns.split("."))
        ):
            return host.lower()
    raise InstallationError("use a literal IP address or DNS name for the SSH pin endpoint")


def _ed25519_fingerprint(key: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9+/]{68}", key):
        raise InstallationError("SSH pin requires one raw OpenSSH Ed25519 public key")
    raw = base64.b64decode(key, validate=True)
    if not raw.startswith(ED25519_WIRE_HEADER):
        raise InstallationError("SSH pin requires one raw OpenSSH Ed25519 public key")
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    return f"SHA256:{digest}"


def _read_host_pin(args, target: TargetSettings) -> dict | None:
    key_path = getattr(args, "host_public_key", None)
    confirmed = getattr(args, "confirm_host_key", None)
    host = getattr(args, "connect_host", None)
    port = getattr(args, "connect_port", None)
    if all(option is None for option in (key_path, confirmed, host, port)):
        return None
    if key_path is None or confirmed is None:
        raise InstallationError("SSH pin requires both --host-public-key and --confirm-host-key")
    host = _literal_connect_host(target.host if host is None else host)
    if port is None:
        port = target.port
    elif re.fullmatch(r"[0-9]{1,5}", port) and 1 <= int(port) <= 65535:
        port = int(port)
    else:
        raise InstallationError("SSH pin port must be an integer from 1 to 65535")
    try:
        descriptor = os.open(key_path.expanduser(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise InstallationError("SSH pin requires a regular public key file")
            line = stream.read(4097)
    except OSError as exc:
        raise InstallationError("cannot open SSH pin public key file") from exc
    match = re.fullmatch(
        rb"ssh-ed25519[ \t]+([A-Za-z0-9+/]+)(?:[ \t]+[^\x00-\x08\x0a-\x1f\x7f]*)?(?:\r?\n)?",
        line,
    )
    if len(line) > 4096 or match is None:
        raise InstallationError("SSH pin requires one raw OpenSSH Ed25519 public key")
    key = match[1].decode("ascii")
    fingerprint = _ed25519_fingerprint(key)
    if confirmed != fingerprint:
        raise InstallationError("SSH pin fingerprint does not match the confirmed host key")
    return {"host": host, "port": port, "key": key, "fingerprint": fingerprint}


def _validate_saved_pin(pin: dict) -> None:
    if (
        not isinstance(pin, dict) or set(pin) != {"host", "port", "key", "fingerprint"}
        or not isinstance(pin["host"], str) or _literal_connect_host(pin["host"]) != pin["host"]
        or type(pin["port"]) is not int or not 1 <= pin["port"] <= 65535
        or not isinstance(pin["key"], str) or _ed25519_fingerprint(pin["key"]) != pin["fingerprint"]
    ):
        raise InstallationError("invalid registered SSH host pin")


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
        raise RegistrationRequired(
            "installation not registered. Run solo-vps register --help for a released checkout. "
            "On a guided VPS use sudo bin/solo-vps update --channel stable --plan to inspect upstream patches."
        )
    owned_path(path)
    if stat.S_IMODE(directory.stat().st_mode) != 0o700 or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise InstallationError("CLI registration requires private state permissions (0700/0600)")
    if path.stat().st_size > 64 * 1024:
        raise InstallationError("installation record exceeds size limit")
    try:
        return validate_registration(json.loads(path.read_bytes()))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise InstallationError("invalid installation record") from exc


def validate_registration(result: dict) -> dict:
    """Validate already-read bytes without following any path supplied by the record."""
    try:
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
        if "ssh_host_pin" in result:
            _validate_saved_pin(result["ssh_host_pin"])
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
    if directory.is_relative_to(source) or any(Path(value).is_relative_to(source) for value in paths.values()):
        raise InstallationError("keep installation state and controller inputs outside the source checkout")
    target = target_settings(paths)
    ssh_host_pin = _read_host_pin(args, target)
    try:
        validate_controller_paths(
            Path(paths["playbook"]), Path(paths["collections"]), allow_missing=True
        )
    except ObservationError as exc:
        raise InstallationError("unsafe Ansible controller path; run make qa-tools or select trusted paths") from exc
    owned_path(directory, missing=True, directory=True)
    exists = os.path.lexists(directory / "installation.json")
    previous = load(directory) if exists else None
    commit = previous["release"]["commit"] if previous else args.commit
    if args.commit and args.commit != commit:
        raise InstallationError("this installation already has another registered revision")
    release = verifier(source, args.tag, commit)
    identity = dict(**paths, source=str(source), release=release, target_binding=target.binding)
    with installation_lock(directory):
        if os.path.lexists(directory / "installation.json"):
            record = load(directory)
            if any(record.get(key) != value for key, value in identity.items()):
                raise InstallationError(
                    "conflicting registration; select the original inputs or a separate state directory"
                )
            if ssh_host_pin is not None:
                enrolled = record.get("ssh_host_pin")
                if enrolled is None:
                    if _has_pending_operation(directory, record):
                        raise InstallationError("reconcile the pending controller operation before enrolling the SSH pin")
                    record["ssh_host_pin"] = ssh_host_pin
                    save(directory, record)
                elif enrolled != ssh_host_pin:
                    raise InstallationError("this installation already has another SSH host pin or endpoint")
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
            if ssh_host_pin is not None:
                record["ssh_host_pin"] = ssh_host_pin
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


def _has_pending_operation(directory: Path, record: dict) -> bool:
    if record["pending_operation_id"] is not None:
        return True
    journal = OperationJournal(directory, record["installation_id"]).read()
    return journal is not None and (
        journal["phase"]["last_completed"] != "complete" or not journal["report_published"]
    )
