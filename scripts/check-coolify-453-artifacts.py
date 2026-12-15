#!/usr/bin/env python3
"""Check/synchronize SHA-256 of the manifest-selected Coolify artifacts.

Historical filename retained for compatibility. This is source-integrity tooling,
not a substitute for controlled VPS or production evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
from urllib.request import urlopen

import yaml

try:
    from scripts.coolify_release import ARTIFACT_NAMES, release_fingerprint, validate_manifest
except ModuleNotFoundError:
    from coolify_release import ARTIFACT_NAMES, release_fingerprint, validate_manifest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "config/coolify-release.yml"
NAMES = ARTIFACT_NAMES


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help="synchronize only a separate V0 draft with empty evidence")
    parser.add_argument("--draft", type=Path, help="path to a private draft outside the Solo VPS checkout, requires --sync")
    args = parser.parse_args()

    if args.sync != (args.draft is not None):
        print("REFUSED: use --sync with --draft PATH outside the Solo VPS checkout.")
        return 1
    path = MANIFEST
    if args.sync:
        path = args.draft.resolve()
        if (not path.is_file() or path.is_relative_to(ROOT)
                or (path.name == MANIFEST.name and path.parent.name == "config")):
            print("REFUSED: expected a separate draft file outside the Solo VPS checkout.")
            return 1
        original = path.stat()
        if original.st_nlink != 1 or os.path.samestat(original, MANIFEST.stat()):
            print("REFUSED: expected an independent draft file.")
            return 1
    initial = text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    version = data.get("version")
    origin = data.get("upgrade_from", {}).get("version")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        parser.error("expected an exact manifest-selected Coolify target version")
    if not isinstance(origin, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", origin) or tuple(map(int, version.split("."))) <= tuple(map(int, origin.split("."))):
        parser.error("expected a supported origin older than the reviewed target")
    base = f"https://raw.githubusercontent.com/coollabsio/coolify/v{version}"
    if set(data.get("artifacts", {})) != set(NAMES):
        parser.error("unexpected release artifacts")
    qualification = data.get("qualification")
    if args.sync and not (isinstance(qualification, dict) and qualification.get("level") == "V0"
                          and qualification.get("evidence") == ""):
        print("REFUSED: existing qualification cannot be reused. Review the candidate separately.")
        return 1
    try:
        if args.sync:
            # Dry-check a draft's structure even when its integration fields just changed.
            data["qualification"]["release_sha256"] = release_fingerprint(data)
        validate_manifest(data)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1

    differences = []
    for name in NAMES:
        with urlopen(f"{base}/{name}", timeout=30) as response:
            raw = response.read()
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        recorded = data["artifacts"][name]
        print(f"{name}: downloaded {digest}; manifest {recorded}")
        if digest != recorded:
            differences.append((name, recorded, digest))
    if not differences and (not args.sync or yaml.safe_load(text) == data):
        print("PASS: all three upstream SHA-256 values match")
        return 0
    if not args.sync:
        print("FAIL: at least one checksum differs. Review the exact upstream tag before changing the manifest.")
        return 1

    for name, old, new in differences:
        pattern = rf"(?m)^(  {re.escape(name)}: ){re.escape(old)}$"
        text, count = re.subn(pattern, lambda m: m.group(1) + new, text)
        if count != 1:
            raise SystemExit(f"cannot uniquely update checksum for {name}")
        data["artifacts"][name] = new
    fingerprint = release_fingerprint(data)
    text, count = re.subn(r"(?m)^(  release_sha256: )sha256:[0-9a-f]{64}$", lambda m: m.group(1) + fingerprint, text)
    if count != 1:
        raise SystemExit("cannot uniquely update release fingerprint")
    validate_manifest(yaml.safe_load(text))
    with path.open("r+", encoding="utf-8") as draft:
        current = os.fstat(draft.fileno())
        if not os.path.samestat(original, current) or current.st_nlink != 1 or draft.read() != initial:
            print("REFUSED: draft changed during the download.")
            return 1
        draft.seek(0)
        draft.write(text)
        draft.truncate()
    print("SYNCED: separate V0 draft only. Review integration changes and collect new evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
