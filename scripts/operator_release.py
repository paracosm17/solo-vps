#!/usr/bin/env python3
"""Verify an official published Solo VPS source release without executing it."""

from __future__ import annotations

from hashlib import sha1, sha256
import base64
import json
import os
from pathlib import Path
import stat
import re
import subprocess
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPHandler, HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import yaml

try:
    from scripts.coolify_release import release_fingerprint, validate_manifest
except ModuleNotFoundError:
    from coolify_release import release_fingerprint, validate_manifest


REPOSITORY = "paracosm17/solo-vps"
API_ROOT = f"https://api.github.com/repos/{REPOSITORY}"
TAG_PATTERN = re.compile(r"v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
MAX_RESPONSE_BYTES = 1_000_000
MAX_ANNOTATED_TAG_DEPTH = 8


class _RejectRedirects(HTTPRedirectHandler):
    handler_order = 499

    def redirect_request(self, request, response, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, "redirect refused", headers, None)


class ReleaseError(ValueError):
    """A release identity could not be established safely."""


def _request_json(url: str, opener: Callable | None) -> object:
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "solo-vps-operator",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        if opener is None:
            # Refuse HTTP redirects so the official HTTPS API remains the
            # identity source even if GitHub or an intermediary responds oddly.
            client = build_opener(HTTPSHandler(), _RejectRedirects())
            response = client.open(request, timeout=15)
        else:
            response = opener(request, timeout=15)
        with response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, HTTPError, URLError) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise ReleaseError("official GitHub release identity could not be read") from exc
    if len(body) > MAX_RESPONSE_BYTES:
        raise ReleaseError("official GitHub response exceeds the size limit")
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseError("official GitHub response is not valid JSON") from exc


def _canonical_origin(value: str) -> bool:
    return value in (
        f"https://github.com/{REPOSITORY}",
        f"https://github.com/{REPOSITORY}.git",
    )


def _git(source: Path, *arguments: str) -> str:
    environment = {
        "PATH": os.defpath,
        "HOME": str(source),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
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
                "core.pager=cat",
                *arguments,
            ],
            cwd=source,
            env=environment,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReleaseError("local Git identity could not be inspected") from exc
    if result.returncode:
        raise ReleaseError("local Git identity could not be inspected")
    return result.stdout.strip()


def _resolve_remote_tag(tag: str, opener: Callable | None) -> str:
    release = _request_json(
        f"{API_ROOT}/releases/tags/{quote(tag, safe='')}",
        opener,
    )
    if not isinstance(release, dict):
        raise ReleaseError("GitHub did not return a release record")
    if release.get("draft") is not False or release.get("prerelease") is not False:
        raise ReleaseError("only published stable releases are accepted")
    if release.get("tag_name") != tag or not isinstance(release.get("html_url"), str):
        raise ReleaseError("GitHub release tag identity does not match the request")
    expected_url = f"https://github.com/{REPOSITORY}/releases/tag/{quote(tag, safe='')}"
    if release["html_url"] != expected_url:
        raise ReleaseError("GitHub release URL does not match the canonical repository")

    reference = _request_json(
        f"{API_ROOT}/git/ref/tags/{quote(tag, safe='')}",
        opener,
    )
    if not isinstance(reference, dict) or reference.get("ref") != f"refs/tags/{tag}":
        raise ReleaseError("GitHub tag reference does not match the requested release")
    obj = reference.get("object")
    for _ in range(MAX_ANNOTATED_TAG_DEPTH + 1):
        if not isinstance(obj, dict):
            raise ReleaseError("GitHub tag object is malformed")
        object_type = obj.get("type")
        object_sha = obj.get("sha")
        if not isinstance(object_sha, str) or not COMMIT_PATTERN.fullmatch(object_sha):
            raise ReleaseError("GitHub tag object has an invalid full object ID")
        if object_type == "commit":
            return object_sha
        if object_type != "tag":
            raise ReleaseError("GitHub release tag does not resolve to a commit")
        annotated = _request_json(f"{API_ROOT}/git/tags/{object_sha}", opener)
        if not isinstance(annotated, dict):
            raise ReleaseError("GitHub annotated tag object is malformed")
        obj = annotated.get("object")
    raise ReleaseError("GitHub annotated tag nesting exceeds the supported depth")


def _git_bytes(source: Path, *arguments: str) -> bytes:
    environment = {
        "PATH": os.defpath,
        "HOME": str(source),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
    }
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=source,
            env=environment,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReleaseError("local Git tree could not be inspected") from exc
    if result.returncode:
        raise ReleaseError("local Git tree could not be inspected")
    return result.stdout


def _require_owned_directory(path: Path, label: str) -> None:
    try:
        metadata = path.stat()
    except OSError as exc:
        raise ReleaseError(f"{label} directory is unavailable") from exc
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
        raise ReleaseError(f"{label} directory must be owned by the current operator")
    if metadata.st_mode & 0o022:
        raise ReleaseError(f"{label} directory must not be writable by group or others")


def _verify_checkout_tree(source: Path, commit: str) -> None:
    root_metadata = source.lstat()
    if stat.S_ISLNK(root_metadata.st_mode):
        raise ReleaseError("registered source directory cannot be a symlink")
    _require_owned_directory(source, "registered source")
    dot_git = source / ".git"
    try:
        dot_git_metadata = dot_git.lstat()
    except OSError as exc:
        raise ReleaseError("registered source Git metadata is unavailable") from exc
    if stat.S_ISLNK(dot_git_metadata.st_mode) or dot_git_metadata.st_uid != os.geteuid():
        raise ReleaseError("registered source Git metadata must be operator-owned and cannot be a symlink")
    if dot_git_metadata.st_mode & 0o022:
        raise ReleaseError("registered source Git metadata must not be writable by group or others")
    try:
        git_directory_text = _git(source, "rev-parse", "--absolute-git-dir")
        git_directory = Path(git_directory_text).resolve(strict=True)
    except (OSError, ReleaseError) as exc:
        raise ReleaseError("registered source Git metadata is unavailable") from exc
    _require_owned_directory(git_directory, "registered source Git metadata")

    listing = _git_bytes(source, "ls-tree", "-r", "--full-tree", "-z", commit)
    committed: dict[str, tuple[str, str]] = {}
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        try:
            header, encoded_path = entry.split(b"\t", 1)
            mode, object_type, object_id = header.decode("ascii").split()
            relative = encoded_path.decode("utf-8", "surrogateescape")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ReleaseError("registered source commit contains an invalid tree entry") from exc
        if object_type != "blob" or mode not in ("100644", "100755"):
            raise ReleaseError("registered source must contain only regular committed files")
        committed[relative] = (mode, object_id)

    index_listing = _git_bytes(source, "ls-files", "--stage", "-z")
    indexed: dict[str, tuple[str, str]] = {}
    for entry in index_listing.split(b"\0"):
        if not entry:
            continue
        try:
            header, encoded_path = entry.split(b"\t", 1)
            mode, object_id, stage = header.decode("ascii").split()
            relative = encoded_path.decode("utf-8", "surrogateescape")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ReleaseError("registered source index contains an invalid entry") from exc
        if stage != "0" or relative in indexed:
            raise ReleaseError("registered source index contains unresolved staged entries")
        indexed[relative] = (mode, object_id)
    if indexed != committed:
        raise ReleaseError("registered source index differs from the immutable commit")

    working: set[str] = set()
    directories = [source]
    while directories:
        directory = directories.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            raise ReleaseError("registered source worktree could not be inspected") from exc
        for entry in entries:
            if directory == source and entry.name == ".git":
                continue
            path = Path(entry.path)
            try:
                metadata = entry.stat(follow_symlinks=False)
            except OSError as exc:
                raise ReleaseError("registered source worktree could not be inspected") from exc
            if stat.S_ISLNK(metadata.st_mode):
                raise ReleaseError("registered source worktree contains an uncommitted symbolic link")
            if metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
                raise ReleaseError("registered source files must be operator-owned and not writable by group or others")
            if stat.S_ISDIR(metadata.st_mode):
                if metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
                    raise ReleaseError("registered source directories must be operator-owned and not group-writable")
                directories.append(path)
                continue
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ReleaseError("registered source worktree contains an unsafe file")
            relative = path.relative_to(source).as_posix()
            working.add(relative)
            expected = committed.get(relative)
            if expected is None:
                raise ReleaseError("registered source worktree contains uncommitted files")
            mode, object_id = expected
            executable = bool(metadata.st_mode & 0o111)
            if executable != (mode == "100755"):
                raise ReleaseError("registered source file mode differs from the immutable commit")
            git_digest = sha1()
            size = metadata.st_size
            git_digest.update(b"blob " + str(size).encode("ascii") + b"\0")
            bytes_read = 0
            try:
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        git_digest.update(chunk)
                        bytes_read += len(chunk)
            except OSError as exc:
                raise ReleaseError("registered source file could not be read") from exc
            if bytes_read != size:
                raise ReleaseError("registered source file changed during verification")
            git_object_id = git_digest.hexdigest()
            # The Git object ID is computed from file bytes, not a worktree diff,
            # external diff driver, clean filter, or local index flags.
            if git_object_id != object_id:
                raise ReleaseError("registered source file differs from the immutable commit")
    if working != set(committed):
        raise ReleaseError("registered source worktree does not contain the complete immutable commit")


def verify_checkout(source: Path, commit: str) -> dict:
    """Verify a clean local checkout at a full immutable commit, without network."""
    if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
        raise ReleaseError("registered source commit must be a full lowercase Git object ID")
    unnormalized_source = source.expanduser().absolute()
    if unnormalized_source.is_symlink():
        raise ReleaseError("registered source directory cannot be a symlink")
    resolved_source = unnormalized_source.resolve()
    if not resolved_source.is_dir():
        raise ReleaseError("registered source directory is unavailable")
    origin = _git(resolved_source, "remote", "get-url", "origin")
    if not _canonical_origin(origin):
        raise ReleaseError("registered source origin is not the canonical Solo VPS repository")
    head = _git(resolved_source, "rev-parse", "--verify", "HEAD^{commit}")
    resolved_commit = _git(resolved_source, "rev-parse", "--verify", f"{commit}^{{commit}}")
    if head != commit or resolved_commit != commit:
        raise ReleaseError("registered checkout does not match the full expected commit")
    _verify_checkout_tree(resolved_source, commit)
    return {"repository": REPOSITORY, "commit": commit}


def read_blob(source: Path, commit: str, name: str) -> bytes:
    """Read a repository blob by immutable commit and safe relative path."""
    checkout = verify_checkout(source, commit)
    del checkout
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise ReleaseError("registered source path must be a safe repository-relative path")
    resolved_source = source.expanduser().resolve()
    object_id = _git(resolved_source, "rev-parse", "--verify", f"{commit}:{relative.as_posix()}")
    if not re.fullmatch(r"[0-9a-f]{40}", object_id):
        raise ReleaseError("registered source file does not resolve to a Git blob")
    content = _git_bytes(resolved_source, "cat-file", "blob", object_id)
    actual_id = sha1(b"blob " + str(len(content)).encode("ascii") + b"\0" + content).hexdigest()
    if actual_id != object_id:
        raise ReleaseError("registered source Git blob failed content verification")
    return content


def resolve_release(tag: str, *, opener: Callable | None = None) -> dict:
    """Resolve one official published stable tag to its immutable full commit."""
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ReleaseError("release tag must be an exact stable semantic version")
    return {
        "repository": REPOSITORY,
        "tag": tag,
        "commit": _resolve_remote_tag(tag, opener),
    }


def verify_release(
    source: Path,
    tag: str,
    expected_commit: str | None = None,
    *,
    opener: Callable | None = None,
) -> dict:
    """Verify a clean official checkout against a published stable GitHub tag.

    GitHub HTTPS API is used as the release identity source. Local Git operations
    inspect metadata only. No source-controlled command, hook, or filter is run.
    """
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ReleaseError("release tag must be an exact stable semantic version")
    if expected_commit is not None and (
        not isinstance(expected_commit, str) or not COMMIT_PATTERN.fullmatch(expected_commit)
    ):
        raise ReleaseError("expected commit must be a full lowercase Git object ID")

    identity = resolve_release(tag, opener=opener)
    remote_commit = identity["commit"]
    if expected_commit is not None and remote_commit != expected_commit:
        raise ReleaseError("published release resolves to a different expected commit")

    checkout = verify_checkout(source, remote_commit)
    resolved_source = source.expanduser().resolve()
    local_tag_commit = _git(
        resolved_source,
        "rev-parse",
        "--verify",
        f"refs/tags/{tag}^{{commit}}",
    )
    if local_tag_commit != remote_commit:
        raise ReleaseError("local tag does not match the published release commit")

    manifest = resolved_source / "config/coolify-release.yml"
    if manifest.is_symlink() or not manifest.is_file():
        raise ReleaseError("registered source release manifest is unavailable or unsafe")
    resolved_manifest = manifest.resolve()
    if resolved_source not in resolved_manifest.parents:
        raise ReleaseError("registered source release manifest escapes its checkout")
    try:
        manifest_bytes = manifest.read_bytes()
        committed_manifest = read_blob(resolved_source, remote_commit, "config/coolify-release.yml")
        if manifest_bytes != committed_manifest:
            raise ReleaseError("registered source release manifest differs from the verified commit")
        parsed_manifest = yaml.safe_load(committed_manifest)
        validated = validate_manifest(parsed_manifest)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValueError) as exc:
        if isinstance(exc, ReleaseError):
            raise
        raise ReleaseError("registered source release manifest failed validation") from exc
    # Recheck only Git plumbing and raw worktree bytes. `git status` can invoke
    # a configured clean filter while refreshing the index.
    verify_checkout(resolved_source, remote_commit)

    return {
        **checkout,
        "tag": tag,
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "fingerprint": release_fingerprint(validated),
        "coolify_version": validated["version"],
    }


def registered_manifest(source: Path, release: dict) -> dict:
    """Read the registered release manifest from its immutable, verified blob."""
    if not isinstance(release, dict):
        raise ReleaseError("registered release identity is invalid")
    commit = release.get("commit")
    if (release.get("repository") != REPOSITORY or not isinstance(commit, str)
            or not COMMIT_PATTERN.fullmatch(commit)):
        raise ReleaseError("registered release identity is invalid")
    try:
        raw_manifest = read_blob(source, commit, "config/coolify-release.yml")
        parsed = yaml.safe_load(raw_manifest)
        manifest = validate_manifest(parsed)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValueError) as exc:
        if isinstance(exc, ReleaseError):
            raise
        raise ReleaseError("registered source release manifest failed validation") from exc
    actual_sha = sha256(raw_manifest).hexdigest()
    actual_fingerprint = release_fingerprint(manifest)
    if (release.get("manifest_sha256") != actual_sha
            or release.get("fingerprint") != actual_fingerprint
            or release.get("coolify_version") != manifest["version"]):
        raise ReleaseError("registered release manifest identity does not match installation state")
    return manifest


def target_release(tag: str | None = None, *, opener: Callable | None = None) -> tuple[dict, dict]:
    """Read a stable target and its verified manifest directly from GitHub.

    The manifest bytes are fetched by immutable commit through the official
    GitHub Contents API. No target source checkout or repository code is used.
    """
    if tag is None:
        latest = _request_json(f"{API_ROOT}/releases/latest", opener)
        if not isinstance(latest, dict):
            raise ReleaseError("GitHub did not return the latest stable release")
        if latest.get("draft") is not False or latest.get("prerelease") is not False:
            raise ReleaseError("latest published release is not stable")
        latest_tag = latest.get("tag_name")
        latest_url = latest.get("html_url")
        if not isinstance(latest_tag, str) or latest_url != (
            f"https://github.com/{REPOSITORY}/releases/tag/{quote(latest_tag, safe='')}"
        ):
            raise ReleaseError("latest release is not from the canonical repository")
        tag = latest_tag
    resolved = resolve_release(tag, opener=opener)
    contents_url = f"{API_ROOT}/contents/config/coolify-release.yml?{urlencode({'ref': resolved['commit']})}"
    content_record = _request_json(contents_url, opener)
    if not isinstance(content_record, dict):
        raise ReleaseError("GitHub did not return the release manifest")
    if (
        content_record.get("path") != "config/coolify-release.yml"
        or content_record.get("encoding") != "base64"
        or not isinstance(content_record.get("content"), str)
        or not isinstance(content_record.get("sha"), str)
        or not COMMIT_PATTERN.fullmatch(content_record["sha"])
    ):
        raise ReleaseError("GitHub release manifest response has an invalid identity")
    try:
        encoded = "".join(content_record["content"].split()).encode("ascii")
        raw_manifest = base64.b64decode(encoded, validate=True)
    except (UnicodeEncodeError, ValueError) as exc:
        raise ReleaseError("GitHub release manifest content is malformed") from exc
    if len(raw_manifest) > MAX_RESPONSE_BYTES or content_record.get("size") != len(raw_manifest):
        raise ReleaseError("GitHub release manifest size does not match its response")
    blob_id = sha1(b"blob " + str(len(raw_manifest)).encode("ascii") + b"\0" + raw_manifest).hexdigest()
    if blob_id != content_record["sha"]:
        raise ReleaseError("GitHub release manifest failed its immutable Git blob check")
    try:
        manifest = validate_manifest(yaml.safe_load(raw_manifest))
    except (UnicodeDecodeError, yaml.YAMLError, ValueError) as exc:
        raise ReleaseError("GitHub release manifest failed validation") from exc
    identity = {
        **resolved,
        "manifest_sha256": sha256(raw_manifest).hexdigest(),
        "fingerprint": release_fingerprint(manifest),
        "coolify_version": manifest["version"],
    }
    return identity, manifest
