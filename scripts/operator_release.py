#!/usr/bin/env python3
"""Verify an official published Solo VPS source release without executing it."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha1, sha256
from http.client import HTTPException
import base64
import json
import os
from pathlib import Path
import stat
import re
import subprocess
import time
from typing import TYPE_CHECKING, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener


if TYPE_CHECKING or __package__:
    from scripts.coolify_release import release_fingerprint, validate_manifest
else:
    from coolify_release import release_fingerprint, validate_manifest


# Stable key in schema v1 registrations, custody manifests and candidate receipts.
# This field is part of existing fingerprints. Never use it as a network locator.
REPOSITORY = "paracosm17/solo-vps"
PUBLISHER = "smisla-net/solo-vps"
REPOSITORY_ID = 1385408074
REPOSITORY_OWNERS = {
    PUBLISHER: (375163361, "Organization"),
}
GITHUB_API = "https://api.github.com"
TAG_PATTERN = re.compile(r"v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
MANIFEST_PATH = "config/coolify-release.yml"
MAX_RESPONSE_BYTES = 1_000_000
MAX_ANNOTATED_TAG_DEPTH = 8


class _RejectRedirects(HTTPRedirectHandler):
    handler_order = 499

    def redirect_request(self, request, response, code, message, headers, new_url):
        raise HTTPError(request.full_url, code, "redirect refused", headers, None)


def manifest_parser():
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ReleaseError("PyYAML is required to validate a release manifest") from exc
    return yaml


class ReleaseError(ValueError):
    """A release identity could not be established safely."""


class GitHubRateLimit(ReleaseError):
    """A temporary discovery stop. Never include the response body or raw headers."""

    def __init__(self, retry_at: str | None):
        self.retry_at = retry_at
        suffix = f" after {retry_at}" if retry_at else " later"
        super().__init__("GitHub API rate limit reached. Retry" + suffix + ".")


def _rate_limit(error: HTTPError) -> GitHubRateLimit | None:
    if error.code not in (403, 429):
        return None
    headers = {key.lower(): value for key, value in (error.headers or {}).items()}
    exhausted = headers.get("x-ratelimit-remaining") == "0"
    if error.code == 403 and not exhausted and "retry-after" not in headers:
        return None
    now = int(time.time())
    times = []
    for key, offset in (("retry-after", now), ("x-ratelimit-reset", 0)):
        if key == "x-ratelimit-reset" and not exhausted:
            continue
        value = headers.get(key)
        if isinstance(value, str) and re.fullmatch("[0-9]{1,10}", value) and offset + int(value) > now:
            times.append(offset + int(value))
    retry = datetime.fromtimestamp(max(times), timezone.utc).isoformat() if times else None
    return GitHubRateLimit(retry)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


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
            if getattr(response, "status", 200) != 200 or getattr(response, "url", url) != url:
                raise ReleaseError("official GitHub release identity could not be read")
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, HTTPError, URLError, HTTPException) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
            limit = _rate_limit(exc)
            if limit is not None:
                raise limit from None
        raise ReleaseError("official GitHub release identity could not be read") from exc
    if len(body) > MAX_RESPONSE_BYTES:
        raise ReleaseError("official GitHub response exceeds the size limit")
    try:
        return json.loads(body, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise ReleaseError("official GitHub response is not valid JSON") from exc


def _repository_name(row: object) -> str:
    """Bind a public repository to its stable ID and one exact GitHub owner."""
    name = row.get("full_name") if isinstance(row, dict) else None
    owner = row.get("owner") if isinstance(row, dict) else None
    if (not isinstance(name, str) or name not in REPOSITORY_OWNERS
            or type(row.get("id")) is not int or row["id"] != REPOSITORY_ID
            or row.get("name") != "solo-vps" or row.get("visibility") != "public"
            or any(row.get(field) is not False for field in ("private", "fork", "archived", "disabled"))
            or not isinstance(owner, dict) or type(owner.get("id")) is not int
            or owner.get("login") != name.split("/")[0]
            or (owner["id"], owner.get("type")) != REPOSITORY_OWNERS[name]):
        raise ReleaseError("GitHub release URL does not match the canonical repository")
    return name


@contextmanager
def _repository_scope(opener: Callable | None):
    # Discover by ID so a stale or reassigned name is never a starting point.
    # Recheck the exact named endpoint before returning any result to the caller.
    name = _repository_name(_request_json(f"{GITHUB_API}/repositories/{REPOSITORY_ID}", opener))
    root = f"{GITHUB_API}/repos/{name}"
    yield name, root
    if _repository_name(_request_json(root, opener)) != name:
        raise ReleaseError("GitHub release URL does not match the canonical repository")


def clone_url(repository: str) -> str:
    if not isinstance(repository, str) or repository not in REPOSITORY_OWNERS:
        raise ReleaseError("GitHub release URL does not match the canonical repository")
    return f"https://github.com/{repository}.git"


def _verify_origin(source: Path) -> None:
    # Require one literal fetch URL. Git expands insteadOf for remote get-url.
    raw = _git_bytes(source, "config", "--null", "--get-all", "remote.origin.url")
    effective = _git_bytes(source, "remote", "get-url", "--all", "origin")
    # Old registrations name an immutable checkout. Recognise that origin
    # offline only. It must never pass clone_url or publisher discovery.
    for name in (*REPOSITORY_OWNERS, REPOSITORY):
        for suffix in ("", ".git"):
            url = f"https://github.com/{name}{suffix}".encode()
            if raw == url + b"\0" and effective == url + b"\n":
                return
    raise ReleaseError("registered source origin is not the canonical Solo VPS repository")


def _git_environment(source: Path) -> dict[str, str]:
    return {
        "PATH": os.defpath,
        "HOME": str(source),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "",
    }


def _git(source: Path, *arguments: str) -> str:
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
            env=_git_environment(source),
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


def _resolve_remote_tag(tag: str, repository: str, root: str, opener: Callable | None) -> str:
    release = _request_json(
        f"{root}/releases/tags/{quote(tag, safe='')}",
        opener,
    )
    if not isinstance(release, dict):
        raise ReleaseError("GitHub did not return a release record")
    if release.get("draft") is not False or release.get("prerelease") is not False:
        raise ReleaseError("only published stable releases are accepted")
    if release.get("tag_name") != tag or not isinstance(release.get("html_url"), str):
        raise ReleaseError("GitHub release tag identity does not match the request")
    expected_url = f"https://github.com/{repository}/releases/tag/{quote(tag, safe='')}"
    if release["html_url"] != expected_url:
        raise ReleaseError("GitHub release URL does not match the canonical repository")

    reference = _request_json(
        f"{root}/git/ref/tags/{quote(tag, safe='')}",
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
        annotated = _request_json(f"{root}/git/tags/{object_sha}", opener)
        if not isinstance(annotated, dict):
            raise ReleaseError("GitHub annotated tag object is malformed")
        obj = annotated.get("object")
    raise ReleaseError("GitHub annotated tag nesting exceeds the supported depth")


def _git_bytes(source: Path, *arguments: str, input_data: bytes | None = None) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=source,
            env=_git_environment(source),
            input=input_data,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReleaseError("local Git tree could not be inspected") from exc
    if result.returncode:
        raise ReleaseError("local Git tree could not be inspected")
    return result.stdout


def _read_git_objects(source: Path, object_ids: set[str], kind: str) -> dict[str, bytes]:
    if not object_ids:
        return {}
    requested = sorted(object_ids)
    query = ("\n".join(requested) + "\n").encode("ascii")
    output = _git_bytes(source, "cat-file", "--batch", input_data=query)
    objects = {}
    offset = 0
    for object_id in requested:
        header_end = output.find(b"\n", offset)
        header = output[offset:header_end].split(b" ")
        if (
            header_end < 0 or len(header) != 3
            or header[:2] != [object_id.encode("ascii"), kind.encode("ascii")]
            or not header[2].isdigit() or len(header[2]) > len(str(len(output)))
        ):
            raise ReleaseError(f"registered source Git {kind} is unavailable or malformed")
        size = int(header[2])
        end = header_end + 1 + size
        if output[end:end + 1] != b"\n":
            raise ReleaseError(f"registered source Git {kind} is unavailable or malformed")
        content = output[header_end + 1:end]
        digest = sha1(f"{kind} {size}\0".encode("ascii"))
        digest.update(content)
        if digest.hexdigest() != object_id:
            raise ReleaseError(f"registered source Git {kind} failed content verification")
        objects[object_id] = content
        offset = end + 1
    if offset != len(output):
        raise ReleaseError("registered source Git returned unexpected object data")
    return objects


def _committed_paths(source: Path, commit: str) -> dict[str, tuple[str, str]]:
    commit_bytes = _read_git_objects(source, {commit}, "commit")[commit]
    root_header = commit_bytes.partition(b"\n")[0]
    if not re.fullmatch(rb"tree [a-f0-9]{40}", root_header):
        raise ReleaseError("registered source Git commit has an invalid root tree")
    trees: dict[str, bytes] = {}
    pending = [("", root_header[5:].decode("ascii"))]
    committed = {}
    while pending:
        # Batch a level at a time and reuse verified trees shared by multiple directories.
        unread = {object_id for _, object_id in pending if object_id not in trees}
        if unread:
            trees.update(_read_git_objects(source, unread, "tree"))
        current, pending = pending, []
        for prefix, tree_id in current:
            tree = trees[tree_id]
            offset = 0
            names: set[bytes] = set()
            while offset < len(tree):
                name_end = tree.find(b"\0", offset)
                if name_end < 0 or name_end + 21 > len(tree):
                    raise ReleaseError("registered source commit contains an invalid tree entry")
                mode, separator, name = tree[offset:name_end].partition(b" ")
                if not separator or name in (b"", b".", b"..", b".git") or b"/" in name or name in names:
                    raise ReleaseError("registered source commit contains an invalid tree entry")
                names.add(name)
                relative = prefix + name.decode("utf-8", "surrogateescape")
                object_id = tree[name_end + 1:name_end + 21].hex()
                offset = name_end + 21
                if mode == b"40000":
                    pending.append((relative + "/", object_id))
                elif mode in (b"100644", b"100755"):
                    committed[relative] = (mode.decode("ascii"), object_id)
                else:
                    raise ReleaseError("registered source must contain only regular committed files")
    return committed


def _require_owned_directory(path: Path, label: str) -> None:
    try:
        metadata = path.stat()
    except OSError as exc:
        raise ReleaseError(f"{label} directory is unavailable") from exc
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
        raise ReleaseError(f"{label} directory must be owned by the current operator")
    if metadata.st_mode & 0o022:
        raise ReleaseError(f"{label} directory must not be writable by group or others")


def _verify_checkout_tree(source: Path, commit: str) -> dict[str, tuple[str, str]]:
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

    committed = _committed_paths(source, commit)
    index_listing = _git_bytes(source, "ls-files", "--stage", "-z")
    indexed: dict[str, tuple[str, str]] = {}
    for index_entry in index_listing.split(b"\0"):
        if not index_entry:
            continue
        try:
            header, encoded_path = index_entry.split(b"\t", 1)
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
    return committed


def _verified_checkout(source: Path, commit: str) -> tuple[Path, dict[str, tuple[str, str]]]:
    if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
        raise ReleaseError("registered source commit must be a full lowercase Git object ID")
    unnormalized_source = source.expanduser().absolute()
    if unnormalized_source.is_symlink():
        raise ReleaseError("registered source directory cannot be a symlink")
    resolved_source = unnormalized_source.resolve()
    if not resolved_source.is_dir():
        raise ReleaseError("registered source directory is unavailable")
    _verify_origin(resolved_source)
    head = _git(resolved_source, "rev-parse", "--verify", "HEAD^{commit}")
    resolved_commit = _git(resolved_source, "rev-parse", "--verify", f"{commit}^{{commit}}")
    if head != commit or resolved_commit != commit:
        raise ReleaseError("registered checkout does not match the full expected commit")
    return resolved_source, _verify_checkout_tree(resolved_source, commit)


def verify_checkout(source: Path, commit: str) -> dict:
    """Verify a clean local checkout at a full immutable commit, without network."""
    _verified_checkout(source, commit)
    return {"repository": REPOSITORY, "commit": commit}


def _verified_blob_id(committed: dict[str, tuple[str, str]], name: str) -> str:
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise ReleaseError("registered source path must be a safe repository-relative path")
    try:
        return committed[relative.as_posix()][1]
    except KeyError as exc:
        raise ReleaseError("registered source file does not resolve to a Git blob") from exc


def _read_committed_blobs(
    source: Path, committed: dict[str, tuple[str, str]], names: Iterable[str]
) -> dict[str, bytes]:
    requested = {name: _verified_blob_id(committed, name) for name in names}
    contents = _read_git_objects(source, set(requested.values()), "blob")
    return {name: contents[object_id] for name, object_id in requested.items()}


def read_blobs(source: Path, commit: str, names: Iterable[str]) -> dict[str, bytes]:
    """Read repository blobs from one verified checkout at an immutable commit."""
    resolved_source, committed = _verified_checkout(source, commit)
    return _read_committed_blobs(resolved_source, committed, names)


def read_blob(source: Path, commit: str, name: str) -> bytes:
    """Read a repository blob by immutable commit and safe relative path."""
    return read_blobs(source, commit, (name,))[name]


def resolve_release(tag: str, *, opener: Callable | None = None) -> dict:
    """Resolve a stable tag. The live repository name is for fetching only."""
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ReleaseError("release tag must be an exact stable semantic version")
    with _repository_scope(opener) as (name, root):
        return dict(repository=name, tag=tag, commit=_resolve_remote_tag(tag, name, root, opener))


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
    yaml = manifest_parser()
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

    resolved_source, committed = _verified_checkout(source, remote_commit)
    local_tag_commit = _git(
        resolved_source,
        "rev-parse",
        "--verify",
        f"refs/tags/{tag}^{{commit}}",
    )
    if local_tag_commit != remote_commit:
        raise ReleaseError("local tag does not match the published release commit")

    manifest = resolved_source / MANIFEST_PATH
    if manifest.is_symlink() or not manifest.is_file():
        raise ReleaseError("registered source release manifest is unavailable or unsafe")
    resolved_manifest = manifest.resolve()
    if resolved_source not in resolved_manifest.parents:
        raise ReleaseError("registered source release manifest escapes its checkout")
    try:
        manifest_bytes = manifest.read_bytes()
        committed_manifest = _read_committed_blobs(resolved_source, committed, (MANIFEST_PATH,))[MANIFEST_PATH]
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
        "repository": REPOSITORY,
        "commit": remote_commit,
        "tag": tag,
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "fingerprint": release_fingerprint(validated),
        "coolify_version": validated["version"],
    }


def registered_manifest(source: Path, release: dict) -> dict:
    """Read the registered release manifest from its immutable, verified blob."""
    yaml = manifest_parser()
    if not isinstance(release, dict):
        raise ReleaseError("registered release identity is invalid")
    commit = release.get("commit")
    if (release.get("repository") != REPOSITORY or not isinstance(commit, str)
            or not COMMIT_PATTERN.fullmatch(commit)):
        raise ReleaseError("registered release identity is invalid")
    try:
        raw_manifest = read_blob(source, commit, MANIFEST_PATH)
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


def _published_version(row: object, repository: str) -> str:
    if (not isinstance(row, dict) or row.get("draft") is not False or row.get("prerelease") is not False
            or not isinstance(row.get("tag_name"), str)):
        raise ReleaseError("expected a published stable release")
    tag = row["tag_name"]
    if (len(tag) > 64 or not TAG_PATTERN.fullmatch(tag)
            or row.get("html_url") != f"https://github.com/{repository}/releases/tag/{tag}"):
        raise ReleaseError("unexpected published release identity")
    return tag


def published_tags(*, opener: Callable | None = None) -> list[str]:
    """Bound discovery and check page completeness before filtering drafts and previews."""
    return published_history(opener=opener)[1]


def published_history(*, opener: Callable | None = None) -> tuple[str, list[str]]:
    """Return the owner for release links and the stable tags from the same read."""
    with _repository_scope(opener) as (name, root):
        return name, _published_tags(name, root, opener)


def _published_tags(name: str, root: str, opener: Callable | None) -> list[str]:
    tags = []
    for page in range(1, 4):
        url = f"{root}/releases?per_page=30&page={page}"
        rows = _request_json(url, opener)
        if not isinstance(rows, list) or len(rows) > 30:
            raise ReleaseError("invalid release history")
        for row in rows:
            if not isinstance(row, dict):
                raise ReleaseError("invalid release history item")
            if row.get("draft") is True or row.get("prerelease") is True:
                continue
            tags.append(_published_version(row, name))
        if len(rows) < 30:
            return tags
    raise ReleaseError("release history is truncated")


PROVIDERS = {"coolify": "coollabsio/coolify", "traefik": "traefik/traefik", "sentinel": "coollabsio/sentinel"}


def upstream_version(component, *, opener: Callable | None = None) -> str:
    """Discover a provider version for comparison only, never for release selection."""
    repository = PROVIDERS[component]
    row = _request_json(f"https://api.github.com/repos/{repository}/releases/latest", opener)
    return _published_version(row, repository).removeprefix("v")


def upstream_coolify(*, opener: Callable | None = None) -> str:
    return upstream_version("coolify", opener=opener)


def target_release(tag: str | None = None, *, opener: Callable | None = None) -> tuple[dict, dict]:
    """Read a stable target and its verified manifest directly from GitHub.

    The manifest bytes are fetched by immutable commit through the official
    GitHub Contents API. No target source checkout or repository code is used.
    """
    yaml = manifest_parser()
    if tag is not None and (not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag)):
        raise ReleaseError("release tag must be an exact stable semantic version")
    with _repository_scope(opener) as (name, root):
        if tag is None:
            tag = _published_version(_request_json(f"{root}/releases/latest", opener), name)
        commit = _resolve_remote_tag(tag, name, root, opener)
        resolved = dict(repository=name, tag=tag, commit=commit)
        contents_url = f"{root}/contents/{MANIFEST_PATH}?{urlencode({'ref': commit})}"
        content_record = _request_json(contents_url, opener)
    if not isinstance(content_record, dict):
        raise ReleaseError("GitHub did not return the release manifest")
    if (
        content_record.get("path") != MANIFEST_PATH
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
    except (yaml.YAMLError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError) as exc:
        raise ReleaseError("GitHub release manifest failed validation") from exc
    identity = {
        **resolved,
        "manifest_sha256": sha256(raw_manifest).hexdigest(),
        "fingerprint": release_fingerprint(manifest),
        "coolify_version": manifest["version"],
    }
    return identity, manifest
