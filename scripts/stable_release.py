"""Resolve a Coolify Stable patch from public data. Never load upstream code."""

from __future__ import annotations

from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import re

from scripts.coolify_release import load_release

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "config/coolify-release.yml"
REPO = "coollabsio/coolify"
API = "/repos/" + REPO
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
LIMIT = 2_000_000
# Initial reviewed pair. Later patches get their origin from the last local receipt.
BASE_COMMIT = "f55221789d0f39a1157de2e4728b5538cb916d33"
BASE_DIGEST = "sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0"


class Blocked(Exception):
    """Only fixed public codes cross the process boundary."""


def require(ok, code):
    if not ok:
        raise Blocked(code)


def fingerprint(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def version(value):
    require(isinstance(value, str) and VERSION.fullmatch(value), "UNKNOWN_VERSION")
    return tuple(map(int, value.split(".")))


def read(host, path):
    connection = HTTPSConnection(host, timeout=20)
    try:
        connection.request("GET", path, headers={"User-Agent": "solo-vps-stable"})
        response = connection.getresponse()
        if response.status == 429 or (response.status == 403 and response.getheader("X-RateLimit-Remaining") == "0"):
            raise Blocked("RATE_LIMIT")
        require(response.status == 200, "PROVIDER_UNAVAILABLE")
        body = response.read(LIMIT + 1)
        require(0 < len(body) <= LIMIT, "INVALID_METADATA")
        return body
    except (OSError, HTTPException):
        raise Blocked("PROVIDER_UNAVAILABLE") from None
    finally:
        connection.close()


def fetch(host, path):
    try:
        return json.loads(read(host, path))
    except (ValueError, UnicodeError):
        raise Blocked("INVALID_METADATA") from None


def github(path):
    return fetch("api.github.com", API + path)


def release_commit(number):
    version(number)
    tag = "v" + number
    record = github("/releases/tags/" + tag)
    require(record["tag_name"] == tag and record["draft"] is False and record["prerelease"] is False
            and record["published_at"] and record["html_url"] == f"https://github.com/{REPO}/releases/tag/{tag}",
            "NOT_STABLE")
    ref = github("/git/ref/tags/" + tag)
    require(ref["ref"] == "refs/tags/" + tag, "TAG_MISMATCH")
    obj = ref["object"]
    if obj["type"] == "tag" and COMMIT.fullmatch(obj["sha"]):
        annotated = github("/git/tags/" + obj["sha"])
        require(annotated["tag"] == tag, "TAG_MISMATCH")
        obj = annotated["object"]
    require(obj["type"] == "commit" and COMMIT.fullmatch(obj["sha"]), "TAG_MISMATCH")
    return obj["sha"]


def registry(repository, tag):
    """Use Docker Hub's public index, then check the local pulled OCI revision independently."""
    require(repository in (REPO, "coollabsio/sentinel", "library/traefik"), "IMAGE_UNKNOWN")
    version(tag.removeprefix("v"))
    row = fetch("hub.docker.com", f"/v2/repositories/{repository}/tags/{tag}")
    amd = [item for item in row["images"] if item["os"] == "linux" and item["architecture"] == "amd64"]
    require(row["name"] == tag and DIGEST.fullmatch(row["digest"]) and len(amd) == 1
            and DIGEST.fullmatch(amd[0]["digest"]), "IMAGE_UNKNOWN")
    return row["digest"]


def migrations(commit):
    rows = github("/contents/database/migrations?ref=" + commit)
    require(isinstance(rows, list) and 0 < len(rows) < 1000, "MIGRATION_REVIEW")
    result = {}
    for item in rows:
        name = item["name"]
        require(item["type"] == "file" and re.fullmatch(r"[a-zA-Z0-9_.-]{1,255}", name)
                and COMMIT.fullmatch(item["sha"]) and name not in result, "MIGRATION_REVIEW")
        result[name] = item["sha"]
    return result


def candidate(installed, origin_commit=BASE_COMMIT, manifest=None):
    """Use the same Stable data as UpdateCoolify, with an independent publication check."""
    base = manifest or load_release(MANIFEST)
    current, floor = version(installed), version(base["version"])
    require(base["version"] == "4.7.10" and current[:2] == floor[:2] and current >= floor
            and COMMIT.fullmatch(origin_commit)
            and ((current == floor) == (origin_commit == BASE_COMMIT)), "UNSUPPORTED_ORIGIN")
    try:
        latest = fetch("cdn.coollabs.io", "/coolify/versions.json")["stable"]["coolify"]["version"]
        target = version(latest)
        require(current <= target, "DOWNGRADE_REFUSED")
        require(target[:2] == current[:2], "INTEGRATION_REVIEW")
        if current == target:
            return {"version": installed, "migrations": 0}
        commit = release_commit(latest)
        for name, checksum in base["artifacts"].items():
            data = read("raw.githubusercontent.com", f"/{REPO}/{commit}/{name}")
            require("sha256:" + sha256(data).hexdigest() == checksum, "ARTIFACT_REVIEW")
        compare = github(f"/compare/{origin_commit}...{commit}?per_page=1")
        require(compare["status"] == "ahead" and compare["merge_base_commit"]["sha"] == origin_commit,
                "HISTORY_DIVERGED")
        before = migrations(origin_commit)
        after = migrations(commit)
        require(before.items() <= after.items(), "MIGRATION_REVIEW")
        added = sorted(after.keys() - before.keys())
        require(len(added) <= 128 and all(name.endswith(".php") for name in added), "MIGRATION_REVIEW")
        return {"version": latest, "commit": commit, "digest": registry(REPO, latest),
                "migrations": len(added), "migration_tree": fingerprint(after),
                "required_migrations": [name[:-4] for name in added],
                "artifacts": base["artifacts"]}
    except (KeyError, TypeError, AttributeError, ValueError):
        raise Blocked("INVALID_METADATA") from None
