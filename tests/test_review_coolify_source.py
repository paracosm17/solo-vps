"""Offline Git fixtures for the maintainer's Coolify source report."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import review_coolify_source as review
from scripts.coolify_release import ARTIFACT_NAMES, DEFAULT_MANIFEST, load_release


class SourceReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "--quiet", "--object-format=sha1")
        self.git("remote", "add", "origin", review.OFFICIAL)
        self.release = load_release()
        self.release["version"] = "4.9.9"
        self.base_tag = "v4.9.9"
        self.tag = "v4.10.0"
        for name in ARTIFACT_NAMES:
            (self.root / name).write_bytes(b"fixture")
            self.release["artifacts"][name] = "sha256:" + hashlib.sha256(b"fixture").hexdigest()
        self.lock = self.root / "composer.lock"
        self.lock.write_text(json.dumps({"packages": [{
            "name": "laravel/framework", "version": "v12.0.0", "source": {"reference": "a" * 40},
        }]}))
        self.pins = {"composer.lock": hashlib.sha256(self.lock.read_bytes()).hexdigest(), "vendor/test.php": "b" * 64}
        self.migrations = self.root / "database/migrations"
        self.migrations.mkdir(parents=True)
        for name in ("modify", "remove", "rename"):
            (self.migrations / name).write_text(name)
        self.base = self.snapshot(self.base_tag)
        (self.migrations / "modify").write_text("changed")
        (self.migrations / "remove").unlink()
        (self.migrations / "rename").rename(self.migrations / "new name")
        (self.migrations / "new\nline").write_text("new")
        self.head = self.snapshot(self.tag)
        for name, value in (("load_release", self.release), ("bridge_pins", self.pins)):
            override = patch.object(review, name, return_value=value)
            override.start()
            self.addCleanup(override.stop)

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Fixture",
                   GIT_COMMITTER_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.org", GIT_COMMITTER_EMAIL="fixture@example.org")
        return subprocess.check_output(["git", *args], cwd=self.root, env=env, text=True).strip()

    def snapshot(self, tag):
        # Unrelated trees exercise the same comparison needed for depth-one tag fetches.
        self.git("add", "--all")
        oid = self.git("commit-tree", self.git("write-tree"), "-m", "fixture")
        self.git("update-ref", "refs/tags/" + tag, oid)
        return oid

    def run_review(self):
        return review.review(self.root, self.base, self.tag, self.head)

    def test_all_changes_without_checkout_or_mutation(self):
        manifest = DEFAULT_MANIFEST.read_bytes()
        self.lock.write_bytes(b"ignore uncommitted data")
        before = self.git("status", "--porcelain")
        result = self.run_review()
        self.assertEqual(result, self.run_review())
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.lock.read_bytes(), b"ignore uncommitted data")
        self.assertEqual(DEFAULT_MANIFEST.read_bytes(), manifest)
        self.assertEqual(result["decision"], "SOURCE_REVIEW_ONLY")
        self.assertFalse(result["qualified"])
        self.assertEqual(result["changed_paths"], 5)
        self.assertFalse(any(f["changed"] for f in result["artifacts"].values()))
        self.assertEqual(result["migrations"], {
            "database/migrations/modify": "M", "database/migrations/remove": "D",
            "database/migrations/rename": "D", "database/migrations/new name": "A",
            "database/migrations/new\nline": "A",
        })
        self.assertIn(r"new\nline", review.render(result))
        self.assertEqual(result["native_adapter"]["vendor_pins_unverified"], 1)
        self.assertEqual(result["native_adapter"]["origin_mismatches"], [])

    def test_candidate_changed_bytes_and_lock_are_visible(self):
        (self.root / ".env.production").write_text("new fixture")
        self.lock.write_text(self.lock.read_text().replace("v12.0.0", "v12.1.0"))
        self.head = self.snapshot(self.tag)
        data = self.run_review()
        self.assertTrue(data["artifacts"][".env.production"]["changed"])
        self.assertNotIn("new fixture", json.dumps(data))
        self.assertEqual(data["native_adapter"]["candidate_mismatches"], ["composer.lock"])
        self.assertEqual(data["native_adapter"]["candidate_framework"]["version"], "v12.1.0")

    def test_manifest_origin_drift_is_fatal(self):
        self.release["artifacts"][".env.production"] = "sha256:" + "a" * 64
        with self.assertRaisesRegex(ValueError, "active manifest"):
            self.run_review()

    def test_regular_release_files_required(self):
        path = self.root / ARTIFACT_NAMES[0]
        path.unlink()
        for symlink in (False, True):
            if symlink:
                path.symlink_to(ARTIFACT_NAMES[1])
            self.head = self.snapshot(self.tag)
            with self.assertRaisesRegex(ValueError, "non-regular"):
                self.run_review()

    def test_older_ambiguous_or_missing_tags_and_mismatched_commits(self):
        for tag in (self.base_tag, "v4.9.8", "v4.010.0", "v5.0.0-rc.1", "v5.0.0", "HEAD", "--help"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                review.review(self.root, self.base, tag, self.head)
        for base, head in ((self.base, "a" * 40), ("f" * 40, self.head), (self.base, self.head[:10]), (self.base, self.base)):
            with self.assertRaises(ValueError):
                review.review(self.root, base, self.tag, head)

    def test_malformed_lock_or_unexpected_origin(self):
        self.lock.write_text("{}")
        self.head = self.snapshot(self.tag)
        with self.assertRaisesRegex(ValueError, "composer.lock"):
            self.run_review()
        self.git("remote", "set-url", "origin", "https://example.org/other")
        with self.assertRaisesRegex(ValueError, "origin"):
            self.run_review()

    def test_json_for_complete_and_incomplete_reports(self):
        for head, status in ((self.head, 0), ("b" * 40, 1)):
            output = io.StringIO()
            argv = ["review", "--repo", str(self.root), "--from-commit", self.base, "--tag", self.tag, "--commit", head, "--json"]
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                self.assertEqual(review.main(), status)
            result = json.loads(output.getvalue())
            self.assertFalse(result["qualified"])
            self.assertEqual(result["decision"], "INCOMPLETE" if status else "SOURCE_REVIEW_ONLY")


class AdapterTests(unittest.TestCase):
    def test_current_source_pin_list_is_readable(self):
        pins = review.bridge_pins()
        self.assertIn("app/Helpers/SshMultiplexingHelper.php", pins)
        self.assertIn("bootstrap/helpers/proxy.php", pins)
        self.assertIn("composer.lock", pins)
        self.assertTrue(any(path.startswith("vendor/") for path in pins))
