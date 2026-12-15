from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from scripts.operator_release import ReleaseError
from scripts.prepare_source_update import SourceUpdateError, candidate_state, prepare, prepare_candidate


COMMIT = "a" * 40
IDENTITY = {
    "repository": "paracosm17/solo-vps",
    "tag": "v0.2.8",
    "commit": COMMIT,
    "manifest_sha256": "b" * 64,
    "fingerprint": "sha256:" + "c" * 64,
    "coolify_version": "4.7.8",
}


class PrepareSourceUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name)
        self.parent.chmod(0o700)
        self.current = self.parent / "solo-vps"
        self.current.mkdir(mode=0o700)
        self.current_commit = "d" * 40
        self.git_calls = []
        verifier_patch = unittest.mock.patch(
            "scripts.prepare_source_update.verify_checkout",
            return_value={"repository": "paracosm17/solo-vps", "commit": self.current_commit},
        )
        verifier_patch.start()
        self.addCleanup(verifier_patch.stop)

    def fake_git(self, *arguments, cwd: Path) -> str:
        self.git_calls.append(arguments)
        if arguments[:2] == ("rev-parse", "--show-toplevel"):
            return str(cwd)
        if arguments[:3] == ("rev-parse", "--verify", "HEAD^{commit}"):
            return self.current_commit
        if arguments[:2] == ("rev-parse", "--verify"):
            return self.current_commit
        if arguments[0] == "status":
            return ""
        if arguments[0] == "-C":
            return ""
        if arguments[0] == "clone":
            destination = Path(arguments[-1])
            destination.mkdir(mode=0o700)
            (destination / ".git").mkdir(mode=0o700)
            return ""
        if arguments[:2] == ("rev-parse", "--absolute-git-dir"):
            return str(cwd / ".git")
        raise AssertionError(arguments)

    def resolver(self, tag):
        return {**IDENTITY, "tag": tag}

    def verifier(self, source, tag, expected_commit=None):
        if expected_commit != COMMIT:
            raise ReleaseError("wrong expected commit")
        return {**IDENTITY, "tag": tag}

    def test_rejects_non_tag_version_before_network_or_git(self):
        resolver = Mock()
        with self.assertRaises(SourceUpdateError):
            prepare_candidate(self.current, "main;rm -rf /tmp/other", release_resolver=resolver)
        resolver.assert_not_called()
        self.assertEqual(self.git_calls, [])

    def test_rejects_dirty_source_before_resolving_or_cloning(self):
        resolver = Mock(side_effect=self.resolver)
        verifier = Mock(side_effect=SourceUpdateError("local changes in immutable tree"))
        with self.assertRaisesRegex(SourceUpdateError, "local changes"):
            prepare_candidate(
                self.current, "v0.2.8", git_runner=self.fake_git,
                release_resolver=resolver, current_verifier=verifier,
            )
        resolver.assert_not_called()
        verifier.assert_called_once_with(self.current, self.current_commit)
        self.assertFalse(any(call[0] == "status" for call in self.git_calls))
        self.assertFalse((self.parent / "solo-vps-v0.2.8").exists())

    def test_strict_candidate_verifies_current_commit_without_git_status(self):
        current_verifier = Mock(return_value={"repository": "paracosm17/solo-vps", "commit": self.current_commit})
        target = prepare_candidate(
            self.current, "v0.2.8", git_runner=self.fake_git,
            release_resolver=self.resolver, release_verifier=self.verifier,
            current_verifier=current_verifier,
        )
        self.assertTrue(target.is_dir())
        current_verifier.assert_called_once_with(self.current, self.current_commit)
        self.assertFalse(any(call[0] == "status" for call in self.git_calls))

    def test_clones_exact_tag_then_verifies_commit_and_writes_owned_ready_marker(self):
        self.assertEqual(candidate_state(self.current, "v0.2.8"), "NOT_STAGED")
        target = prepare_candidate(
            self.current,
            "v0.2.8",
            git_runner=self.fake_git,
            release_resolver=self.resolver,
            release_verifier=self.verifier,
        )
        self.assertEqual(target, self.parent / "solo-vps-v0.2.8")
        clone = next(call for call in self.git_calls if call[0] == "clone")
        self.assertIn("--no-checkout", clone)
        self.assertIn("--depth", clone)
        self.assertEqual(clone[-2], "https://github.com/paracosm17/solo-vps.git")
        self.assertEqual(clone[-1], str(target))
        checkout = next(call for call in self.git_calls if call[0] == "-C" and "checkout" in call)
        self.assertEqual(checkout[-1], COMMIT)
        marker = self.parent / ".solo-vps-v0.2.8.candidate.json"
        self.assertEqual(json.loads(marker.read_text()), {**IDENTITY, "schema_version": 1, "state": "ready"})
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        self.assertEqual(target.stat().st_mode & 0o777, 0o700)
        self.assertEqual((target / ".git").stat().st_mode & 0o777, 0o700)
        self.assertEqual(candidate_state(self.current, "v0.2.8", resolver=self.resolver, verifier=self.verifier),
                         "SOURCE_STAGED")
        with self.assertRaises(SourceUpdateError):
            candidate_state(self.current, "v0.2.8", resolver=lambda tag: {**IDENTITY, "commit": "e" * 40})

    def test_reuses_only_its_own_complete_candidate_after_reverification(self):
        target = prepare_candidate(
            self.current,
            "v0.2.8",
            git_runner=self.fake_git,
            release_resolver=self.resolver,
            release_verifier=self.verifier,
        )
        self.git_calls.clear()
        reused = prepare_candidate(
            self.current,
            "v0.2.8",
            git_runner=self.fake_git,
            release_resolver=self.resolver,
            release_verifier=self.verifier,
        )
        self.assertEqual(reused, target)
        self.assertFalse(any(call[0] == "clone" for call in self.git_calls))

    def test_never_overwrites_colliding_or_unfinished_paths(self):
        target = self.parent / "solo-vps-v0.2.8"
        target.mkdir()
        (target / "keep.txt").write_text("user data")
        with self.assertRaisesRegex(SourceUpdateError, "unmanaged"):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=self.fake_git,
                release_resolver=self.resolver,
                release_verifier=self.verifier,
            )
        self.assertEqual((target / "keep.txt").read_text(), "user data")

        marker = self.parent / ".solo-vps-v0.2.8.candidate.json"
        marker.write_text(json.dumps({**IDENTITY, "schema_version": 1, "state": "preparing"}))
        marker.chmod(0o600)
        with self.assertRaisesRegex(SourceUpdateError, "incomplete"):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=self.fake_git,
                release_resolver=self.resolver,
                release_verifier=self.verifier,
            )
        self.assertEqual((target / "keep.txt").read_text(), "user data")

    def test_failed_clone_preserves_partial_owned_path_and_marker(self):
        def failed_clone(*arguments, cwd):
            if arguments[0] == "clone":
                partial = Path(arguments[-1])
                partial.mkdir(mode=0o700)
                (partial / "partial").write_text("keep")
                raise SourceUpdateError("simulated interrupted clone")
            return self.fake_git(*arguments, cwd=cwd)

        with self.assertRaisesRegex(SourceUpdateError, "interrupted"):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=failed_clone,
                release_resolver=self.resolver,
                release_verifier=self.verifier,
            )
        target = self.parent / "solo-vps-v0.2.8"
        marker = self.parent / ".solo-vps-v0.2.8.candidate.json"
        self.assertTrue((target / "partial").is_file())
        self.assertEqual(candidate_state(self.current, "v0.2.8"), "STAGING_INCOMPLETE")
        self.assertEqual(json.loads(marker.read_text())["state"], "preparing")

    def test_unavailable_or_moved_release_is_rejected_before_checkout(self):
        def unavailable(tag):
            raise ReleaseError("published release unavailable")

        with self.assertRaisesRegex(SourceUpdateError, "release"):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=self.fake_git,
                release_resolver=unavailable,
                release_verifier=self.verifier,
            )
        self.assertFalse(any(call[0] == "clone" for call in self.git_calls))

        def mismatch(source, tag, expected_commit=None):
            raise ReleaseError("published tag changed")

        with self.assertRaisesRegex(SourceUpdateError, "identity"):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=self.fake_git,
                release_resolver=self.resolver,
                release_verifier=mismatch,
            )
        marker = self.parent / ".solo-vps-v0.2.8.candidate.json"
        self.assertEqual(json.loads(marker.read_text())["state"], "preparing")

    def test_candidate_marker_symlink_is_never_followed(self):
        outside = self.parent / "outside"
        outside.write_text("preserve")
        outside.chmod(0o600)
        marker = self.parent / ".solo-vps-v0.2.8.candidate.json"
        marker.symlink_to(outside)
        with self.assertRaises(SourceUpdateError):
            prepare_candidate(
                self.current,
                "v0.2.8",
                git_runner=self.fake_git,
                release_resolver=self.resolver,
                release_verifier=self.verifier,
            )
        self.assertEqual(outside.read_text(), "preserve")


class PublicMakePrepareSourceUpdateTests(unittest.TestCase):
    def test_preserves_exact_tag_contract_for_old_releases_and_rejects_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / "solo-vps"
            current.mkdir()
            target = Path(directory) / "solo-vps-v0.1.0"
            calls = []
            def fake_git(*arguments, cwd):
                calls.append(arguments)
                if arguments[:2] == ("rev-parse", "--show-toplevel"):
                    return str(current)
                if arguments[0] == "status":
                    return ""
                if arguments[0] == "clone":
                    return ""
                if arguments[0] == "describe":
                    return "v0.1.0"
                raise AssertionError(arguments)
            with unittest.mock.patch("scripts.prepare_source_update.git", side_effect=fake_git):
                self.assertEqual(prepare(current, "v0.1.0"), target)
                target.mkdir()
                with self.assertRaisesRegex(SourceUpdateError, "already exists"):
                    prepare(current, "v0.1.0")
            self.assertEqual(calls[2][:5], ("clone", "--branch", "v0.1.0", "--depth", "1"))

    def test_preserves_existing_public_make_dirty_checkout_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / "solo-vps"
            current.mkdir()
            with unittest.mock.patch(
                "scripts.prepare_source_update.git",
                side_effect=[str(current), " M Makefile"],
            ) as git:
                with self.assertRaisesRegex(SourceUpdateError, "local changes"):
                    prepare(current, "v0.1.0")
            self.assertEqual(git.call_count, 2)


if __name__ == "__main__":
    unittest.main()
