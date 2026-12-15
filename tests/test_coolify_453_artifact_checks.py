"""Offline contract checks for reviewed Coolify upstream-artifact checks.

Use unittest: the repository's pinned QA toolchain does not include pytest.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/check-coolify-453-artifacts.py"
MANIFEST = REPO / "config/coolify-release.yml"


def _invoke(args: list[str], *, match: bool, draft=False, keep_evidence=False, active=False, replace=False):
    namespace = runpy.run_path(str(SCRIPT))
    main = namespace["main"]
    raw_by_name = {name: f"test-content-for-{name}\n".encode() for name in namespace["NAMES"]}
    target_version = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))["version"]

    with tempfile.TemporaryDirectory(prefix="coolify-453-artifacts-") as directory:
        staging = Path(directory) / "coolify-release.yml"
        staging.write_bytes(MANIFEST.read_bytes())
        if match:
            text = staging.read_text(encoding="utf-8")
            data = yaml.safe_load(text)
            for name, raw in raw_by_name.items():
                old = data["artifacts"][name]
                updated = "sha256:" + hashlib.sha256(raw).hexdigest()
                text = text.replace(name + ": " + old, name + ": " + updated)
                data["artifacts"][name] = updated
            integration = {key: value for key, value in data.items() if key != "qualification"}
            fingerprint = "sha256:" + hashlib.sha256(
                json.dumps(integration, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            text = text.replace(data["qualification"]["release_sha256"], fingerprint)
            staging.write_text(text, encoding="utf-8")
        if draft:
            data = yaml.safe_load(staging.read_text())
            data["qualification"]["level"] = "V0"
            if not keep_evidence:
                data["qualification"]["evidence"] = ""
            data["qualification"]["release_sha256"] = "sha256:" + "0" * 64
            staging.write_text(yaml.safe_dump(data))
        before = staging.read_bytes()

        class FakeResponse:
            def __init__(self, content: bytes):
                self.content = content

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self.content

        def fake_urlopen(url, timeout):
            assert url.startswith(f"https://raw.githubusercontent.com/coollabsio/coolify/v{target_version}/")
            assert timeout == 30
            if replace and not staging.is_symlink():
                staging.unlink()
                staging.symlink_to(manifest)
            return FakeResponse(raw_by_name[url.rsplit("/", 1)[-1]])

        manifest = staging
        if draft:
            args = [*args, "--draft", str(staging)]
            if not active:
                manifest = Path(directory) / "active.yml"
                manifest.write_bytes(MANIFEST.read_bytes())
        with patch.dict(main.__globals__, {"MANIFEST": manifest, "urlopen": fake_urlopen}), \
                patch.object(sys, "argv", [str(SCRIPT), *args]):
            result = main()
        if manifest != staging:
            assert manifest.read_bytes() == MANIFEST.read_bytes()
        return result, before, staging.read_bytes(), raw_by_name


class TestCoolify453ArtifactChecks(unittest.TestCase):
    def test_discrepancy_fails_closed(self):
        result, before, after, _ = _invoke([], match=False)
        self.assertEqual(result, 1)
        self.assertEqual(after, before)

    def test_sync_never_carries_existing_evidence_forward(self):
        for draft in (False, True):
            result, before, after, _ = _invoke(["--sync"], match=False, draft=draft, keep_evidence=True)
            self.assertEqual((result, after), (1, before))

    def test_even_v0_cannot_sync_the_active_path(self):
        result, before, after, _ = _invoke(["--sync"], match=False, draft=True, active=True)
        self.assertEqual((result, after), (1, before))

    def test_sync_stops_if_the_draft_was_replaced_during_download(self):
        result, _, after, _ = _invoke(["--sync"], match=False, draft=True, replace=True)
        self.assertEqual((result, after), (1, MANIFEST.read_bytes()))

    def test_sync_refuses_another_checkouts_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / "config/coolify-release.yml"
            checkout.parent.mkdir()
            checkout.write_text("unparsed")
            result, _, _, _ = _invoke(["--sync", "--draft", str(checkout)], match=False)
            self.assertEqual(result, 1)
            self.assertEqual(checkout.read_text(), "unparsed")

    def test_sync_refreshes_only_a_draft_even_with_unchanged_files(self):
        result, before, after, _ = _invoke(["--sync"], match=True, draft=True)
        self.assertEqual(result, 0)
        self.assertNotEqual(before, after)
        self.assertEqual(yaml.safe_load(after)["qualification"]["level"], "V0")

    def test_sync_refreshes_checksums_and_fingerprint(self):
        result, before, after, payloads = _invoke(["--sync"], match=False, draft=True)
        self.assertEqual(result, 0)
        self.assertNotEqual(after, before)
        data = yaml.safe_load(after)
        self.assertEqual(data["qualification"]["level"], "V0")
        self.assertEqual(data["qualification"]["evidence"], "")
        for name, raw in payloads.items():
            self.assertEqual(data["artifacts"][name], "sha256:" + hashlib.sha256(raw).hexdigest())
        integration = {key: value for key, value in data.items() if key != "qualification"}
        expected = "sha256:" + hashlib.sha256(
            json.dumps(integration, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.assertEqual(data["qualification"]["release_sha256"], expected)

    def test_matching_sources_do_not_modify_manifest(self):
        result, before, after, _ = _invoke([], match=True)
        self.assertEqual(result, 0)
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
