"""Compare a newer Coolify tag with the current Solo VPS target, offline.

Use python3 -m scripts.review_coolify_source from a Solo VPS checkout.
Reads local Git objects only. A successful report never qualifies an upgrade.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

from scripts.coolify_release import ARTIFACT_NAMES, load_release


OFFICIAL = "https://github.com/coollabsio/coolify.git"
BRIDGE = Path(__file__).with_name("solo_vps_proxy_native.php")
STABLE = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
COMMIT = re.compile(r"[0-9a-f]{40}")


class Source:
    """Read exact object identities, independent of the working tree or a merge base."""

    def __init__(self, repo: Path):
        self.directory = repo.resolve(strict=True)
        if self.read("config", "--local", "--get", "remote.origin.url").strip() != OFFICIAL.encode():
            raise ValueError(f"expected a local checkout with origin {OFFICIAL}")

    def read(self, *args: str) -> bytes:
        # Prevent inherited worktree/object overrides, lazy remote reads and replace refs.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_CEILING_DIRECTORIES=str(self.directory.parent))
        try:
            return subprocess.check_output(
                ["git", "--no-replace-objects", "-C", str(self.directory), *args],
                env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            raise ValueError(f"cannot read local Git {args[0]} data, check both tags and all blobs") from None

    def verify(self, tag: str, expected: str) -> None:
        if not COMMIT.fullmatch(expected):
            raise ValueError("supply both full lowercase commit IDs from independent release records")
        actual = self.read("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}").strip()
        if actual != expected.encode():
            raise ValueError(f"{tag} does not match the expected commit")

    def files(self, commit: str, names: list[str]) -> dict[str, bytes]:
        blobs = {}
        for row in self.read("ls-tree", "-z", commit, "--", *names).split(b"\0"):
            if row:
                meta, path = row.split(b"\t", 1)
                mode, kind, oid = meta.split()
                if mode in (b"100644", b"100755") and kind == b"blob":
                    blobs[path.decode()] = self.read("cat-file", "blob", oid.decode())
        return blobs

    def changes(self, base: str, head: str) -> dict[str, str]:
        raw = self.read("diff-tree", "-r", "--no-commit-id", "--name-status", "-z",
                        "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", base, head)
        fields = raw.decode("utf-8", "surrogateescape").split("\0")
        if fields.pop() or len(fields) % 2:
            raise ValueError("incomplete tree comparison")
        return dict(zip(fields[1::2], fields[::2]))


def bridge_pins() -> dict[str, str]:
    """Use the disabled adapter's own pin list. Never run PHP or upstream code."""
    source = BRIDGE.read_text(encoding="utf-8")
    constants = dict(re.findall(r"^const (\w+) = '([^']+)';$", source, re.M))
    block = re.search(r"^const PINNED_SOURCES = \[\n(.+?)^\];$", source, re.M | re.S)
    if not block:
        raise ValueError("missing native adapter pins")
    pins = {}
    for line in block[1].splitlines():
        row = re.fullmatch(r"\s*(?:'([^']+)'|(\w+)) => '([0-9a-f]{64})',", line)
        if not row or not (path := row[1] or constants.get(row[2])) or path in pins:
            raise ValueError("unexpected native adapter pin format")
        pins[path] = row[3]
    return pins


def framework(raw: bytes) -> dict:
    try:
        package, = [p for p in json.loads(raw)["packages"] if p["name"] == "laravel/framework"]
        version, commit = package["version"], package["source"]["reference"]
        if re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", version) and COMMIT.fullmatch(commit):
            return {"version": version, "commit": commit}
    except (ValueError, TypeError, KeyError):
        pass
    raise ValueError("cannot identify laravel/framework in composer.lock")


def review(repo: Path, base: str, tag: str, head: str) -> dict:
    release = load_release()
    origin = "v" + release["version"]
    if not STABLE.fullmatch(tag) or tuple(map(int, tag[1:].split("."))) <= tuple(map(int, origin[1:].split("."))):
        raise ValueError(f"expected an exact stable vX.Y.Z newer than {origin}")
    if base == head:
        raise ValueError("both tags point to the same commit")
    source = Source(repo)
    source.verify(origin, base)
    source.verify(tag, head)
    pins = bridge_pins()
    tracked = {p: digest for p, digest in pins.items() if not p.startswith("vendor/")}
    required = [*ARTIFACT_NAMES, "composer.lock"]
    old, new = (source.files(commit, required + list(tracked)) for commit in (base, head))
    for name in required:
        if name not in old or name not in new:
            raise ValueError(f"missing or non-regular release file {name}")
    artifacts = {}
    for name in ARTIFACT_NAMES:
        before, after = ("sha256:" + hashlib.sha256(files[name]).hexdigest() for files in (old, new))
        if before != release["artifacts"][name]:
            raise ValueError(f"{origin} differs from the active manifest for {name}")
        artifacts[name] = {"origin": before, "candidate": after, "changed": before != after}

    def mismatches(files):
        return sorted(p for p, digest in tracked.items() if p not in files or hashlib.sha256(files[p]).hexdigest() != digest)

    changes = source.changes(base, head)
    return {
        "schema_version": 1, "decision": "SOURCE_REVIEW_ONLY", "qualified": False,
        "origin": {"tag": origin, "commit": base, "manifest": release["qualification"]["release_sha256"]},
        "candidate": {"tag": tag, "commit": head},
        "artifacts": artifacts, "changed_paths": len(changes),
        "migrations": {p: status for p, status in changes.items() if p.startswith("database/migrations/")},
        "native_adapter": {
            "tracked_pins": len(tracked), "vendor_pins_unverified": len(pins) - len(tracked),
            "origin_mismatches": mismatches(old), "candidate_mismatches": mismatches(new),
            "origin_framework": framework(old["composer.lock"]), "candidate_framework": framework(new["composer.lock"]),
        },
    }


def render(report: dict) -> str:
    adapter = report["native_adapter"]
    lines = [f"{report[side]['tag']}  {report[side]['commit']}" for side in ("origin", "candidate")]
    lines.append(f"{report['changed_paths']} changed paths, {len(report['migrations'])} migration changes")
    for name, item in report["artifacts"].items():
        lines.append(f"{'changed' if item['changed'] else 'same'}  {name}  {item['candidate']}")
    lines.extend(f"{status}  {json.dumps(p)}" for p, status in report["migrations"].items())
    lines.append(f"Native adapter, {adapter['tracked_pins']} source pins, {adapter['vendor_pins_unverified']} vendor files unverified")
    for side in ("origin", "candidate"):
        package = adapter[side + "_framework"]
        lines.append(f"{side} Laravel {package['version']} {package['commit']}, {len(adapter[side + '_mismatches'])} source mismatches")
        lines.extend("  " + p for p in adapter[side + "_mismatches"])
    lines.append("SOURCE_REVIEW_ONLY  Review data migrations, non-root backups, HTTPS, API delivery and rollback before qualification.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="local Coolify repository (bare or working tree)")
    parser.add_argument("--from-commit", required=True, help="expected commit for the current Solo VPS target")
    parser.add_argument("--tag", required=True, help="newer stable Coolify tag, including v")
    parser.add_argument("--commit", required=True, help="expected commit for the candidate")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = review(args.repo, args.from_commit, args.tag, args.commit)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        reason = str(exc) if type(exc) is ValueError else "cannot read source inputs"
        if args.json:
            print(json.dumps({"schema_version": 1, "decision": "INCOMPLETE", "qualified": False, "reason": reason}))
        else:
            print("INCOMPLETE  " + reason, file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True, separators=(",", ":")) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
