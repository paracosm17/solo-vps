#!/usr/bin/env python3
"""Prepare a private, independently pinned Ansible runtime for one release."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

import yaml
from typing import Any, Callable, Iterator, Mapping, Sequence


COMPLETE_MARKER = ".solo-vps-runtime-ready.json"
PREPARING_MARKER = ".solo-vps-runtime-preparing.json"
RUNTIME_REQUIREMENTS = Path("tools/runtime-requirements.txt")
COLLECTION_REQUIREMENTS = Path("ansible/requirements.yml")
COLLECTION_NAME = "community.general"
PYTHON_IDENTITY_CODE = (
    "import json,platform,sys,sysconfig; "
    "print(json.dumps({'version':platform.python_version(),"
    "'abi':sysconfig.get_config_var('SOABI') or '',"
    "'implementation':sys.implementation.name}))"
)
RELEASE_RE = re.compile(r"^[0-9a-f]{40}$")
CORE_PIN_RE = re.compile(r"(?m)^ansible-core==([0-9]+\.[0-9]+\.[0-9]+)\s*$")
COLLECTION_PIN_RE = re.compile(
    r'(?ms)^\s*- name:\s*community\.general\s*\n\s+version:\s*["\']?([0-9]+\.[0-9]+\.[0-9]+)["\']?\s*$'
)
Runner = Callable[..., subprocess.CompletedProcess[str]]


class RuntimeEnvironmentError(ValueError):
    """Runtime inputs are unsupported or a candidate could not be safely prepared."""


def _run(
    runner: Runner,
    argv: Sequence[str | Path],
    *,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    step: str,
) -> str:
    try:
        result = runner(
            [str(item) for item in argv],
            cwd=str(cwd),
            env=dict(env) if env is not None else None,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as exc:
        raise RuntimeEnvironmentError(f"runtime preparation could not execute {step}") from exc
    if result.returncode != 0:
        raise RuntimeEnvironmentError(f"runtime preparation failed during {step}")
    return result.stdout or ""


def _read_regular(path: Path, *, source_root: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise RuntimeEnvironmentError(f"required runtime input is not a regular file: {path.relative_to(source_root)}")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise RuntimeEnvironmentError("cannot read pinned runtime inputs") from exc


def _parse_pins(runtime_contents: bytes, collection_contents: bytes) -> tuple[str, str]:
    try:
        runtime_text = runtime_contents.decode("utf-8")
        collection_text = collection_contents.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeEnvironmentError("runtime dependency inputs must be UTF-8 text") from exc

    runtime_lines = [
        line.strip()
        for line in runtime_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    core_matches = [match.group(1) for line in runtime_lines if (match := CORE_PIN_RE.fullmatch(line))]

    try:
        collection_data = yaml.safe_load(collection_text)
    except yaml.YAMLError as exc:
        raise RuntimeEnvironmentError("Ansible collection input is invalid YAML") from exc
    if (
        not isinstance(collection_data, dict)
        or set(collection_data) != {"collections"}
        or not isinstance(collection_data["collections"], list)
        or len(collection_data["collections"]) != 1
        or not isinstance(collection_data["collections"][0], dict)
        or set(collection_data["collections"][0]) != {"name", "version"}
        or collection_data["collections"][0].get("name") != COLLECTION_NAME
        or not isinstance(collection_data["collections"][0].get("version"), str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", collection_data["collections"][0]["version"])
    ):
        raise RuntimeEnvironmentError(
            "runtime inputs must contain only exact ansible-core and community.general pins"
        )
    collection_version = collection_data["collections"][0]["version"]
    if len(runtime_lines) != 1 or len(core_matches) != 1:
        raise RuntimeEnvironmentError(
            "runtime inputs must contain only one exact ansible-core and community.general pin"
        )
    return core_matches[0], collection_version


def _python_identity(
    executable: str | Path,
    *,
    cwd: Path,
    runner: Runner,
) -> tuple[str, dict[str, str]]:
    resolved = shutil.which(str(executable))
    if resolved is None and Path(executable).is_file():
        resolved = str(Path(executable).resolve())
    if resolved is None:
        raise RuntimeEnvironmentError("the selected Python interpreter is unavailable")
    executable_path = Path(resolved).resolve()
    output = _run(
        runner,
        [executable_path, "-c", PYTHON_IDENTITY_CODE],
        cwd=cwd,
        step="Python identity probe",
    )
    try:
        identity = json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeEnvironmentError("the selected Python interpreter returned invalid identity data") from exc
    if (
        not isinstance(identity, dict)
        or not isinstance(identity.get("version"), str)
        or not isinstance(identity.get("abi"), str)
        or not isinstance(identity.get("implementation"), str)
    ):
        raise RuntimeEnvironmentError("the selected Python interpreter returned incomplete identity data")
    canonical = {
        "executable": str(executable_path),
        "version": identity["version"],
        "abi": identity["abi"],
        "implementation": identity["implementation"],
        "platform": platform.system() + "-" + platform.machine(),
    }
    return str(executable_path), canonical


def _fingerprint(
    release_id: str,
    python_executable: str,
    python_identity: Mapping[str, str],
    runtime_contents: bytes,
    collection_contents: bytes,
) -> str:
    data = {
        "release_id": release_id,
        "python_executable": python_executable,
        "python_identity": dict(python_identity),
        "runtime_requirements_sha256": hashlib.sha256(runtime_contents).hexdigest(),
        "collection_requirements_sha256": hashlib.sha256(collection_contents).hexdigest(),
    }
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def fingerprint_for(
    source_root: Path | str,
    release_id: str,
    *,
    python_executable: str | Path = sys.executable,
    runner: Runner = subprocess.run,
) -> str:
    """Return the deterministic per-release runtime fingerprint without writes."""
    root = Path(source_root).expanduser().resolve()
    if not RELEASE_RE.fullmatch(release_id):
        raise RuntimeEnvironmentError("release ID must be a full lowercase Git commit ID")
    runtime_contents = _read_regular(root / RUNTIME_REQUIREMENTS, source_root=root)
    collection_contents = _read_regular(root / COLLECTION_REQUIREMENTS, source_root=root)
    _parse_pins(runtime_contents, collection_contents)
    executable, identity = _python_identity(python_executable, cwd=root, runner=runner)
    return _fingerprint(
        release_id, executable, identity, runtime_contents, collection_contents
    )


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    if path.exists() and (path.is_symlink() or not path.is_file()):
        raise RuntimeEnvironmentError("runtime preparation lock is not a regular file")
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise RuntimeEnvironmentError("cannot open runtime preparation lock") from exc
    try:
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _private_directory(path: Path, *, create: bool) -> None:
    if path.is_symlink():
        raise RuntimeEnvironmentError("refusing a symlinked runtime state directory")
    try:
        if create:
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.is_dir():
            raise RuntimeEnvironmentError("runtime state directory is unavailable")
        if path.stat().st_uid != os.geteuid():
            raise RuntimeEnvironmentError("runtime state directory is owned by another user")
        os.chmod(path, 0o700)
    except OSError as exc:
        raise RuntimeEnvironmentError("cannot secure runtime state directory") from exc


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_json(path: Path, data: Mapping[str, Any]) -> None:
    encoded = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    except OSError as exc:
        raise RuntimeEnvironmentError("cannot write runtime completion marker") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _assert_core_pin(python: Path, expected: str, *, cwd: Path, runner: Runner) -> None:
    output = _run(
        runner,
        [python, "-m", "pip", "show", "ansible-core"],
        cwd=cwd,
        step="pinned Ansible package verification",
    )
    version = next((line.partition(":")[2].strip() for line in output.splitlines() if line.startswith("Version:")), "")
    if version != expected:
        raise RuntimeEnvironmentError("prepared environment does not contain the exact pinned ansible-core version")


def _assert_collection(
    galaxy: Path,
    collection_doc: Path,
    collections_dir: Path,
    expected: str,
    *,
    cwd: Path,
    runner: Runner,
) -> None:
    environment = {**os.environ, "ANSIBLE_COLLECTIONS_PATH": str(collections_dir)}
    output = _run(
        runner,
        [galaxy, "collection", "list", COLLECTION_NAME],
        cwd=cwd,
        env=environment,
        step="pinned collection verification",
    )
    if not re.search(rf"(?m)^\s*community\.general\s+{re.escape(expected)}\s*$", output):
        raise RuntimeEnvironmentError("prepared environment does not contain the exact pinned community.general collection")
    _run(
        runner,
        [collection_doc, "-t", "module", "community.general.ufw"],
        cwd=cwd,
        env=environment,
        step="required Ansible module verification",
    )


def _verify_runtime_contents(
    directory: Path,
    *,
    core_version: str,
    collection_version: str,
    source_root: Path,
    runner: Runner,
) -> None:
    venv = directory / "venv"
    collections = directory / "collections"
    python = venv / "bin/python"
    galaxy = venv / "bin/ansible-galaxy"
    doc = venv / "bin/ansible-doc"
    playbook = venv / "bin/ansible-playbook"
    for executable in (python, galaxy, doc, playbook):
        if executable.is_symlink() and executable.name != "python":
            raise RuntimeEnvironmentError("per-release runtime executable is a symlink")
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise RuntimeEnvironmentError("per-release runtime executable is missing")
    if collections.is_symlink() or not collections.is_dir():
        raise RuntimeEnvironmentError("per-release collection path is unavailable")
    _assert_core_pin(python, core_version, cwd=source_root, runner=runner)
    _assert_collection(galaxy, doc, collections, collection_version, cwd=source_root, runner=runner)



def _verify_environment(
    directory: Path,
    *,
    fingerprint: str,
    release_id: str,
    core_version: str,
    collection_version: str,
    source_root: Path,
    runner: Runner,
) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise RuntimeEnvironmentError("per-release runtime path is not a managed directory")
    marker_path = directory / COMPLETE_MARKER
    if marker_path.is_symlink() or not marker_path.is_file() or marker_path.stat().st_size > 4096:
        raise RuntimeEnvironmentError("per-release runtime environment is incomplete")
    marker_info = marker_path.stat()
    if marker_info.st_uid != os.geteuid() or marker_info.st_mode & 0o777 != 0o600:
        raise RuntimeEnvironmentError("per-release runtime marker permissions are invalid")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeEnvironmentError("per-release runtime marker is invalid") from exc
    if (
        not isinstance(marker, dict)
        or marker.get("release_id") != release_id
        or marker.get("fingerprint") != fingerprint
        or marker.get("ansible_core") != core_version
        or marker.get("community.general") != collection_version
    ):
        raise RuntimeEnvironmentError("per-release runtime identity does not match the requested inputs")
    _verify_runtime_contents(
        directory,
        core_version=core_version,
        collection_version=collection_version,
        source_root=source_root,
        runner=runner,
    )


def _remove_owned_incomplete(
    directory: Path, *, release_id: str, fingerprint: str
) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise RuntimeEnvironmentError("refusing to remove an unowned runtime path")
    marker_path = directory / PREPARING_MARKER
    if marker_path.is_symlink() or not marker_path.is_file() or marker_path.stat().st_size > 4096:
        raise RuntimeEnvironmentError("incomplete per-release runtime has no ownership marker")
    marker_info = marker_path.stat()
    if marker_info.st_uid != os.geteuid() or marker_info.st_mode & 0o777 != 0o600:
        raise RuntimeEnvironmentError("incomplete runtime ownership marker permissions are invalid")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeEnvironmentError("incomplete runtime ownership marker is invalid") from exc
    if (
        not isinstance(marker, dict)
        or marker.get("schema_version") != 1
        or marker.get("release_id") != release_id
        or marker.get("fingerprint") != fingerprint
        or not isinstance(marker.get("preparation_token"), str)
        or not re.fullmatch(r"[0-9a-f]{32}", marker["preparation_token"])
    ):
        raise RuntimeEnvironmentError("refusing to remove a runtime directory not created by Solo VPS")
    # Keep the ownership marker until both sides of the rename are durable.
    try:
        retired_path = Path(tempfile.mkdtemp(prefix=".discard-", dir=directory.parent))
        directory.rename(retired_path / directory.name)
        _sync_directory(retired_path)
        _sync_directory(directory.parent)
        shutil.rmtree(retired_path)
    except OSError as exc:
        raise RuntimeEnvironmentError("cannot remove the owned incomplete per-release runtime") from exc




def prepare_environment(
    source_root: Path | str,
    toolchain_root: Path | str,
    release_id: str,
    *,
    python_executable: str | Path = sys.executable,
    runner: Runner = subprocess.run,
) -> dict[str, Any]:
    """Prepare or reuse a checked environment scoped to one source commit."""
    if not RELEASE_RE.fullmatch(release_id):
        raise RuntimeEnvironmentError("release ID must be a full lowercase Git commit ID")
    root = Path(source_root).expanduser().resolve()
    runtime_contents = _read_regular(root / RUNTIME_REQUIREMENTS, source_root=root)
    collection_contents = _read_regular(root / COLLECTION_REQUIREMENTS, source_root=root)
    core_version, collection_version = _parse_pins(runtime_contents, collection_contents)
    python_path, python_identity = _python_identity(python_executable, cwd=root, runner=runner)
    fingerprint = _fingerprint(
        release_id, python_path, python_identity, runtime_contents, collection_contents
    )

    state_root = Path(toolchain_root).expanduser()
    _private_directory(state_root, create=True)
    locks = state_root / ".locks"
    _private_directory(locks, create=True)
    environments = state_root / "releases"
    _private_directory(environments, create=True)
    release_directory = environments / release_id
    _private_directory(release_directory, create=True)
    final_path = release_directory / fingerprint
    lock_path = locks / f"{release_id}-{fingerprint}.lock"

    with _locked(lock_path):
        if final_path.exists() or final_path.is_symlink():
            if final_path.is_symlink():
                raise RuntimeEnvironmentError("per-release runtime path is a symlink")
            if not final_path.is_dir():
                raise RuntimeEnvironmentError("per-release runtime path is not a managed directory")
            completion_marker = final_path / COMPLETE_MARKER
            if completion_marker.exists() or completion_marker.is_symlink():
                _verify_environment(
                    final_path,
                    fingerprint=fingerprint,
                    release_id=release_id,
                    core_version=core_version,
                    collection_version=collection_version,
                    source_root=root,
                    runner=runner,
                )
                return _result(final_path, fingerprint, reused=True)
            _remove_owned_incomplete(final_path, release_id=release_id, fingerprint=fingerprint)

        candidate_created = False
        try:
            preparing = {
                "schema_version": 1,
                "release_id": release_id,
                "fingerprint": fingerprint,
                "preparation_token": uuid.uuid4().hex,
            }
            with tempfile.TemporaryDirectory(prefix=".candidate-", dir=release_directory) as staging:
                staging_path = Path(staging)
                _atomic_json(staging_path / PREPARING_MARKER, preparing)
                # Venv entry points embed their installation path. Build after the marked directory is published.
                staging_path.rename(final_path)
                candidate_created = True
                _sync_directory(release_directory)
            inputs = final_path / "inputs"
            inputs.mkdir(mode=0o700)
            runtime_input = inputs / RUNTIME_REQUIREMENTS.name
            collection_input = inputs / COLLECTION_REQUIREMENTS.name
            runtime_input.write_bytes(runtime_contents)
            collection_input.write_bytes(collection_contents)
            venv = final_path / "venv"
            collections = final_path / "collections"
            _run(runner, [python_path, "-m", "venv", venv], cwd=root, step="virtual environment creation")
            pip = venv / "bin/python"
            galaxy = venv / "bin/ansible-galaxy"
            _run(
                runner,
                [pip, "-m", "pip", "install", "--disable-pip-version-check", "--no-cache-dir", "-r", runtime_input],
                cwd=root,
                step="pinned Ansible installation",
            )
            collections.mkdir(mode=0o700)
            environment = {**os.environ, "ANSIBLE_COLLECTIONS_PATH": str(collections)}
            _run(
                runner,
                [
                    galaxy, "collection", "install", "--server", "https://galaxy.ansible.com/api/",
                    "--no-deps", "-r", collection_input, "-p", collections,
                ],
                cwd=root,
                env=environment,
                step="pinned Ansible collection installation",
            )
            _verify_runtime_contents(
                final_path,
                core_version=core_version,
                collection_version=collection_version,
                source_root=root,
                runner=runner,
            )
            marker = {
                "schema_version": 1,
                "release_id": release_id,
                "fingerprint": fingerprint,
                "python": python_identity,
                "ansible_core": core_version,
                "community.general": collection_version,
            }
            _atomic_json(final_path / COMPLETE_MARKER, marker)
            (final_path / PREPARING_MARKER).unlink()
        except RuntimeEnvironmentError:
            if candidate_created:
                _remove_owned_incomplete(final_path, release_id=release_id, fingerprint=fingerprint)
            raise
        except (OSError, subprocess.SubprocessError) as exc:
            if candidate_created:
                _remove_owned_incomplete(final_path, release_id=release_id, fingerprint=fingerprint)
            raise RuntimeEnvironmentError("per-release runtime candidate could not be completed") from exc

        return _result(final_path, fingerprint, reused=False)


def _result(directory: Path, fingerprint: str, *, reused: bool) -> dict[str, Any]:
    return {
        "ready": True,
        "reused": reused,
        "fingerprint": fingerprint,
        "path": str(directory),
        "venv": str(directory / "venv"),
        "python": str(directory / "venv/bin/python"),
        "ansible_playbook": str(directory / "venv/bin/ansible-playbook"),
        "collections": str(directory / "collections"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepare", choices=("prepare",))
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--toolchain-root", required=True, type=Path)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--python", default=sys.executable)
    arguments = parser.parse_args()
    try:
        result = prepare_environment(
            arguments.source_root,
            arguments.toolchain_root,
            arguments.release_id,
            python_executable=arguments.python,
        )
    except RuntimeEnvironmentError as exc:
        print(f"ERROR runtime environment: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
