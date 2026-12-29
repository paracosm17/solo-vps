#!/usr/bin/env python3
"""Prepare or verify a separate exact-commit Solo VPS source checkout."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING or __package__:
    from scripts.operator_release import REPOSITORY, ReleaseError, clone_url, resolve_release, verify_checkout, verify_release
else:
    from operator_release import REPOSITORY, ReleaseError, clone_url, resolve_release, verify_checkout, verify_release


VERSION_RE = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
FINGERPRINT_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")


class SourceUpdateError(ValueError):
    pass


def git(*args: str, cwd: Path) -> str:
    environment = {
        "PATH": os.defpath,
        "HOME": str(cwd),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_ALLOW_PROTOCOL": "https",
    }
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "http.followRedirects=false",
                *args,
            ],
            cwd=cwd,
            env=environment,
            text=True,
            capture_output=True,
            umask=0o077,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceUpdateError(f"git {args[0]} failed") from exc
    if result.returncode:
        raise SourceUpdateError(f"git {args[0]} failed")
    return result.stdout.strip()


def _validate_release(identity: object, tag: str) -> tuple[dict, str]:
    if not isinstance(identity, dict):
        raise SourceUpdateError("official release identity response is invalid")
    if identity.get("tag") != tag:
        raise SourceUpdateError("official release identity does not match the requested repository and tag")
    if not isinstance(identity.get("commit"), str) or not COMMIT_RE.fullmatch(identity["commit"]):
        raise SourceUpdateError("official release did not resolve to a full commit ID")
    try:
        url = clone_url(identity.get("repository"))
    except ReleaseError as exc:
        raise SourceUpdateError("official release identity does not match the requested repository and tag") from exc
    # The URL is ephemeral. Old ready markers and registrations retain their v1 key.
    return dict(identity, repository=REPOSITORY), url


def _candidate_paths(current: Path, tag: str) -> tuple[Path, Path]:
    target = current.parent / f"solo-vps-{tag}"
    marker = current.parent / f".solo-vps-{tag}.candidate.json"
    return target, marker


def _read_marker(marker: Path) -> dict:
    try:
        metadata = marker.lstat()
    except OSError as exc:
        raise SourceUpdateError("candidate marker cannot be inspected") from exc
    if not stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode):
        raise SourceUpdateError("candidate marker must be a regular file")
    if metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077:
        raise SourceUpdateError("candidate marker must be private and operator-owned")
    try:
        value = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceUpdateError("candidate marker is malformed; preserve and inspect it") from exc
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise SourceUpdateError("candidate marker version is unsupported; preserve and inspect it")
    return value


def _create_marker(marker: Path, record: dict) -> None:
    try:
        descriptor = os.open(
            marker,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise SourceUpdateError("candidate marker already exists; preserve and inspect it") from exc
    except OSError as exc:
        raise SourceUpdateError("candidate marker could not be created") from exc


def _write_ready_marker(marker: Path, record: dict) -> None:
    temporary = marker.with_name(f".{marker.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    descriptor = -1
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, marker)
        directory = os.open(marker.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
        raise SourceUpdateError("candidate completion marker could not be written atomically") from exc
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _verify_candidate(
    target: Path,
    marker: Path,
    release: dict,
    release_verifier: Callable,
) -> Path:
    if target.is_symlink() or not target.is_dir():
        raise SourceUpdateError("owned candidate checkout is missing or unsafe")
    record = _read_marker(marker)
    if record.get("state") != "ready":
        raise SourceUpdateError("candidate clone is incomplete; preserve and inspect it")
    for key, value in release.items():
        if record.get(key) != value:
            raise SourceUpdateError("candidate marker does not match the published release identity")
    try:
        verified = release_verifier(target, release["tag"], release["commit"])
    except ReleaseError as exc:
        raise SourceUpdateError("candidate checkout no longer matches the official release identity") from exc
    if not isinstance(verified, dict):
        raise SourceUpdateError("candidate release verification returned an invalid identity")
    for key in ("repository", "tag", "commit", "manifest_sha256", "fingerprint", "coolify_version"):
        if record.get(key) != verified.get(key):
            raise SourceUpdateError("candidate manifest identity differs from its completed marker")
    return target


def candidate_state(current: Path, tag: str, *, resolver=None, verifier=None) -> str:
    """Inspect without repairing, deleting, executing or registering a partial clone."""
    if not isinstance(tag, str) or not VERSION_RE.fullmatch(tag):
        raise SourceUpdateError("an exact release tag is required")
    target, marker = _candidate_paths(current, tag)
    if marker.is_symlink() or target.is_symlink():
        return "CANDIDATE_CONFLICT"
    if not marker.exists():
        return "CANDIDATE_CONFLICT" if target.exists() else "NOT_STAGED"
    record = _read_marker(marker)
    if record.get("tag") != tag or record.get("repository") != REPOSITORY:
        return "CANDIDATE_CONFLICT"
    if record.get("state") == "preparing":
        return "STAGING_INCOMPLETE"
    release, _ = _validate_release((resolver or resolve_release)(tag), tag)
    _verify_candidate(target, marker, release, verifier or verify_release)
    return "SOURCE_STAGED"


def prepare_candidate(
    current: Path,
    version: str,
    *,
    git_runner: Callable | None = None,
    release_resolver: Callable | None = None,
    release_verifier: Callable | None = None,
    current_verifier: Callable | None = None,
) -> Path:
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise SourceUpdateError("RELEASE_VERSION must be an exact stable tag such as v0.2.8")
    try:
        current = current.expanduser().resolve(strict=True)
    except OSError as exc:
        raise SourceUpdateError("current source checkout is unavailable") from exc
    runner = git_runner or git
    resolver = release_resolver or resolve_release
    verifier = release_verifier or verify_release
    verify_current = current_verifier or verify_checkout
    try:
        parent_metadata = current.parent.lstat()
    except OSError as exc:
        raise SourceUpdateError("candidate parent directory is unavailable") from exc
    if (
        not stat.S_ISDIR(parent_metadata.st_mode)
        or stat.S_ISLNK(parent_metadata.st_mode)
        or parent_metadata.st_uid != os.geteuid()
        or parent_metadata.st_mode & 0o022
    ):
        raise SourceUpdateError("candidate parent must be an operator-owned private directory")

    try:
        if runner("rev-parse", "--show-toplevel", cwd=current) != str(current):
            raise SourceUpdateError("run this command from the root of the current Solo VPS checkout")
        current_commit = runner("rev-parse", "--verify", "HEAD^{commit}", cwd=current)
        if not isinstance(current_commit, str) or not COMMIT_RE.fullmatch(current_commit):
            raise SourceUpdateError("current source does not resolve to a full commit ID")
        verify_current(current, current_commit)
    except SourceUpdateError:
        raise
    except ReleaseError as exc:
        raise SourceUpdateError("current source has local changes or failed immutable-tree verification") from exc

    try:
        release, url = _validate_release(resolver(version), version)
    except ReleaseError as exc:
        raise SourceUpdateError("published stable release could not be verified") from exc

    target, marker = _candidate_paths(current, version)
    if marker.exists() or marker.is_symlink():
        if target.exists() or target.is_symlink():
            return _verify_candidate(target, marker, release, verifier)
        record = _read_marker(marker)
        if record.get("state") == "ready":
            raise SourceUpdateError("completed candidate checkout is missing; preserve and inspect its marker")
        raise SourceUpdateError("candidate clone is incomplete; preserve and inspect it")
    if target.exists() or target.is_symlink():
        raise SourceUpdateError(f"unmanaged target already exists; preserve and inspect it: {target}")

    preparing = {
        "schema_version": 1,
        "state": "preparing",
        **release,
    }
    _create_marker(marker, preparing)

    try:
        runner(
            "clone",
            "--no-checkout",
            "--branch",
            version,
            "--depth",
            "1",
            url,
            str(target),
            cwd=current.parent,
        )
        if target.is_symlink() or not target.is_dir():
            raise SourceUpdateError("git clone did not create the expected candidate directory")
        target.chmod(0o700)
        git_directory = target / ".git"
        if git_directory.is_symlink() or not git_directory.is_dir():
            raise SourceUpdateError("candidate clone did not create private Git metadata")
        git_directory.chmod(0o700)
        runner("-C", str(target), "checkout", "--detach", release["commit"], cwd=current.parent)
        verified = verifier(target, version, release["commit"])
        if not isinstance(verified, dict):
            raise SourceUpdateError("candidate release verification returned an invalid identity")
        for key, value in release.items():
            if verified.get(key) != value:
                raise SourceUpdateError("cloned candidate differs from the published stable release")
        for key in ("manifest_sha256", "fingerprint", "coolify_version"):
            if not isinstance(verified.get(key), str):
                raise SourceUpdateError("candidate manifest identity is incomplete")
        if not re.fullmatch(r"[0-9a-f]{64}", verified["manifest_sha256"]):
            raise SourceUpdateError("candidate manifest digest is invalid")
        if not FINGERPRINT_RE.fullmatch(verified["fingerprint"]):
            raise SourceUpdateError("candidate manifest fingerprint is invalid")
        complete = {
            "schema_version": 1,
            "state": "ready",
            **verified,
        }
        _write_ready_marker(marker, complete)
    except SourceUpdateError:
        raise
    except ReleaseError as exc:
        raise SourceUpdateError("candidate release identity verification failed; partial files were preserved") from exc
    except OSError as exc:
        raise SourceUpdateError("exact candidate checkout could not be prepared; partial files were preserved") from exc

    return target



def prepare(current: Path, version: str) -> Path:
    """Keep the documented Make workflow for every published exact tag."""
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise SourceUpdateError("RELEASE_VERSION must be an exact tag such as v0.2.3")
    try:
        current = current.resolve(strict=True)
    except OSError as exc:
        raise SourceUpdateError("current source checkout is unavailable") from exc
    if git("rev-parse", "--show-toplevel", cwd=current) != str(current):
        raise SourceUpdateError("run this command from the root of the current Solo VPS checkout")
    if git("status", "--porcelain", "--untracked-files=all", cwd=current):
        raise SourceUpdateError("current source checkout has local changes; review and preserve them first")

    target = current.parent / f"solo-vps-{version}"
    if target.exists() or target.is_symlink():
        raise SourceUpdateError(f"target already exists: {target}")
    release, url = _validate_release(resolve_release(version), version)
    git("clone", "--branch", version, "--depth", "1", "--no-checkout", url, str(target), cwd=current.parent)
    git("checkout", "--detach", release["commit"], cwd=target)
    verify_checkout(target, release["commit"])
    if git("describe", "--tags", "--exact-match", cwd=target) != version:
        raise SourceUpdateError(f"cloned checkout did not resolve to exact tag {version}; inspect {target}")
    if git("status", "--porcelain", "--untracked-files=all", cwd=target):
        raise SourceUpdateError(f"cloned checkout is not clean; inspect {target}")
    return target

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--current", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        target = prepare(args.current, args.version)
    except (OSError, ReleaseError, SourceUpdateError) as exc:
        print(f"ERROR source update preparation: {exc}", file=sys.stderr)
        return 2
    print(f"PASS exact release checkout prepared or verified: {target}")
    print(f"NEXT: cd {target}")
    print("NEXT: make setup && make paths && make validate && make doctor")
    print("NEXT: compare state paths, read release notes, then run the required platform preflight or make verify")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
