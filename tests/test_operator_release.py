from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from unittest.mock import Mock

import yaml

from scripts.operator_release import (
    GitHubRateLimit, ReleaseError, read_blob, read_blobs, registered_manifest, resolve_release,
    target_release, verify_checkout, verify_release,
)


REPOSITORY = "paracosm17/solo-vps"
ORG = "smisla-net/solo-vps"
BY_ID = "https://api.github.com/repositories/1385408074"
TAG = "v0.2.8"
COMMIT = "a" * 40


def repository_row(name=REPOSITORY):
    owner_id, kind = (85677238, "User") if name == REPOSITORY else (375163361, "Organization")
    return dict(id=1385408074, name="solo-vps", full_name=name, private=False, visibility="public",
                fork=False, disabled=False, archived=False,
                owner=dict(login=name.split("/")[0], id=owner_id, type=kind))


class OperatorReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.parent_path = Path(self.temporary.name)
        self.parent_path.chmod(0o700)
        self.root = self.parent_path / "source"
        self.root.mkdir(mode=0o700)
        self.git("init", "-q")
        self.git("config", "user.name", "Release test")
        self.git("config", "user.email", "release@example.invalid")
        self.git("remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        manifest = Path(__file__).resolve().parents[1] / "config/coolify-release.yml"
        (self.root / "config").mkdir()
        (self.root / "config/coolify-release.yml").write_bytes(manifest.read_bytes())
        self.git("add", "config/coolify-release.yml")
        self.git("commit", "-qm", "fixture")
        (self.root / "README.md").write_text("second commit\n")
        self.git("add", "README.md")
        self.git("commit", "-qm", "later source commit")
        self.git("tag", TAG)
        self.commit = self.git("rev-parse", "HEAD")
        self.secure_tree(self.root)
        self.responses = {
            BY_ID: repository_row(),
            f"https://api.github.com/repos/{REPOSITORY}": repository_row(),
            f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}": {
                "tag_name": TAG,
                "draft": False,
                "prerelease": False,
                "html_url": f"https://github.com/{REPOSITORY}/releases/tag/{TAG}",
            },
            f"https://api.github.com/repos/{REPOSITORY}/git/ref/tags/{TAG}": {
                "ref": f"refs/tags/{TAG}",
                "object": {"type": "commit", "sha": self.commit},
            },
        }

    def secure_tree(self, root: Path) -> None:
        for current, directories, files in os.walk(root):
            Path(current).chmod(0o700)
            for name in directories:
                (Path(current) / name).chmod(0o700)
            for name in files:
                path = Path(current) / name
                path.chmod(0o600 if path.name in ("config", "index") else 0o644)

    def git(self, *arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments],
            cwd=self.root,
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()

    def opener(self, request, *, timeout):
        body = self.responses[request.full_url]
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    def transfer(self):
        self.responses = {url.replace(REPOSITORY, ORG): row for url, row in self.responses.items()}
        self.responses[BY_ID] = repository_row(ORG)
        self.responses[f"https://api.github.com/repos/{ORG}"] = repository_row(ORG)
        for url, row in self.responses.items():
            if "/releases/" in url:
                row["html_url"] = row["html_url"].replace(REPOSITORY, ORG)

    def test_transfer_uses_live_owner_for_fetch_and_preserves_v1_identity(self):
        old = verify_release(self.root, TAG, self.commit, opener=self.opener)
        self.transfer()
        self.assertEqual(resolve_release(TAG, opener=self.opener),
                         dict(repository=ORG, tag=TAG, commit=self.commit))
        self.assertEqual(verify_release(self.root, TAG, self.commit, opener=self.opener), old)
        for name in (REPOSITORY, ORG):
            for suffix in ("", ".git"):
                url = f"https://github.com/{name}{suffix}"
                self.git("remote", "set-url", "origin", url)
                with self.subTest(url=url), patch("scripts.operator_release._request_json",
                                                   side_effect=AssertionError("offline")):
                    self.assertEqual(verify_checkout(self.root, self.commit)["repository"], REPOSITORY)
                    self.assertEqual(registered_manifest(self.root, old)["version"], old["coolify_version"])
                self.assertEqual(verify_release(self.root, TAG, self.commit, opener=self.opener), old)
                self.assertEqual(self.git("remote", "get-url", "origin"), url)

    def test_repository_lookup_fails_closed_before_name_based_requests(self):
        row = repository_row()
        for change in (dict(id=1394654023), dict(id=float(row["id"])), dict(id=True), dict(id=None),
                       dict(name="solo-vps-demo"), dict(full_name=ORG), dict(full_name="smisla-net/solo-vps/"),
                       dict(full_name="other/solo-vps"), dict(full_name=[]), dict(visibility="private"),
                       dict(private=True), dict(archived=True), dict(disabled=True), dict(fork=True),
                       dict(owner={}), dict(owner=dict(row["owner"], id=375163361)),
                       dict(owner=dict(row["owner"], id=float(row["owner"]["id"]))),
                       dict(owner=dict(row["owner"], login="smisla-net")),
                       dict(owner=dict(row["owner"], type="Organization"))):
            fetch = Mock(return_value=io.BytesIO(json.dumps(dict(row, **change)).encode()))
            with self.subTest(change=change), self.assertRaises(ReleaseError):
                resolve_release(TAG, opener=fetch)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.args[0].full_url, BY_ID)

    def test_duplicate_and_redirected_metadata_cannot_resolve_a_release(self):
        good = json.dumps(repository_row()).encode()
        duplicate = io.BytesIO(b'{"id":1,' + good[1:])
        redirected = io.BytesIO(good)
        redirected.url = f"https://api.github.com/repos/{REPOSITORY}"
        for response in (redirected, duplicate):
            with self.assertRaises(ReleaseError):
                resolve_release(TAG, opener=Mock(return_value=response))
            self.assertTrue(response.closed)

    def test_name_reassignment_or_switch_mid_read_fails_closed(self):
        self.transfer()
        root = f"https://api.github.com/repos/{ORG}"
        for stale in (repository_row(), dict(repository_row(ORG), id=1394654023),
                      dict(repository_row(ORG), owner=repository_row()["owner"])):
            self.responses[root] = stale
            with self.subTest(stale=stale), self.assertRaises(ReleaseError):
                resolve_release(TAG, opener=self.opener)
        self.responses[root] = repository_row(ORG)
        self.responses[f"{root}/releases/tags/{TAG}"]["html_url"] = f"https://github.com/{REPOSITORY}/releases/tag/{TAG}"
        with self.assertRaises(ReleaseError):
            resolve_release(TAG, opener=self.opener)

    def test_offline_origin_is_single_literal_https_url_without_rewrites(self):
        good = f"https://github.com/{ORG}.git"
        for bad in (good + "/", good + " ", good + "?ref=main", good + "#fragment",
                    "git@github.com:" + ORG, "https://github.com/smisla-net/solo-vps-demo.git",
                    "https://github.com@other.example/" + ORG, "https://github.com/Smisla-Net/solo-vps"):
            self.git("remote", "set-url", "origin", bad)
            with self.subTest(bad=bad), self.assertRaises(ReleaseError):
                verify_checkout(self.root, self.commit)
        self.git("remote", "set-url", "origin", good)
        self.git("config", "--add", "remote.origin.url", good)
        with self.assertRaises(ReleaseError):
            verify_checkout(self.root, self.commit)
        self.git("config", "--replace-all", "remote.origin.url", good)
        self.git("config", "url.https://github.com/paracosm17/.insteadOf", "https://github.com/smisla-net/")
        with self.assertRaises(ReleaseError):
            verify_checkout(self.root, self.commit)

    def test_unpublished_stable_release_is_verified_against_local_commit_and_manifest(self):
        result = verify_release(self.root, TAG, opener=self.opener)
        manifest = self.root / "config/coolify-release.yml"
        self.assertEqual(result["repository"], REPOSITORY)
        self.assertEqual(result["tag"], TAG)
        self.assertEqual(result["commit"], self.commit)
        self.assertEqual(result["manifest_sha256"], hashlib.sha256(manifest.read_bytes()).hexdigest())
        self.assertEqual(result["coolify_version"], yaml.safe_load(manifest.read_text())["version"])
        self.assertRegex(result["fingerprint"], r"^sha256:[0-9a-f]{64}$")

    def test_release_verification_uses_git_plumbing_without_status(self):
        original = subprocess.run
        calls = []

        def observe(arguments, *args, **kwargs):
            calls.append(arguments)
            return original(arguments, *args, **kwargs)

        with patch("scripts.operator_release.subprocess.run", side_effect=observe):
            verify_release(self.root, TAG, opener=self.opener)
        git_calls = [call for call in calls if call and call[0] == "git"]
        self.assertTrue(any("ls-files" in call and "--stage" in call for call in git_calls))
        self.assertFalse(any("status" in call for call in git_calls))

    def corrupt_object_read(self, object_id):
        original = subprocess.run
        object_id = object_id.encode("ascii")

        def corrupt(arguments, *args, **kwargs):
            result = original(arguments, *args, **kwargs)
            if "cat-file" not in arguments or "--batch" not in arguments:
                return result
            contents = bytearray(result.stdout)
            cursor = 0
            while cursor < len(contents):
                end = contents.index(b"\n", cursor)
                identity, _, size = contents[cursor:end].split()
                cursor = end + 1 + int(size)
                if identity == object_id:
                    contents[cursor - 1] ^= 1
                cursor += 1
            result.stdout = bytes(contents)
            return result

        return patch("scripts.operator_release.subprocess.run", side_effect=corrupt)

    def test_verification_rejects_corrupt_commit_and_each_tree_in_the_blob_path(self):
        for kind, identity in (
            ("commit", self.commit),
            ("tree", self.git("rev-parse", "HEAD^{tree}")),
            ("tree", self.git("rev-parse", "HEAD:config")),
        ):
            with self.subTest(kind=kind, identity=identity), self.corrupt_object_read(identity):
                with self.assertRaisesRegex(ReleaseError, f"Git {kind} failed content verification"):
                    verify_checkout(self.root, self.commit)
                with self.assertRaisesRegex(ReleaseError, f"Git {kind} failed content verification"):
                    verify_release(self.root, TAG, opener=self.opener)
                with self.assertRaisesRegex(ReleaseError, f"Git {kind} failed content verification"):
                    read_blob(self.root, self.commit, "config/coolify-release.yml")

    def test_read_blob_authenticates_git_bytes_before_returning_them(self):
        path = "config/coolify-release.yml"
        identity = self.git("rev-parse", f"HEAD:{path}")
        self.assertEqual(read_blob(self.root, self.commit, path), (self.root / path).read_bytes())
        with self.corrupt_object_read(identity):
            with self.assertRaisesRegex(ReleaseError, "Git blob failed content verification"):
                read_blob(self.root, self.commit, path)
            with self.assertRaisesRegex(ReleaseError, "Git blob failed content verification"):
                verify_release(self.root, TAG, opener=self.opener)

    def test_read_blobs_reuses_one_verified_tree_and_never_reresolves_paths(self):
        names = ("README.md", "config/coolify-release.yml")
        original = subprocess.run
        calls = []

        def record(arguments, *args, **kwargs):
            calls.append(arguments)
            return original(arguments, *args, **kwargs)

        with patch("scripts.operator_release.subprocess.run", side_effect=record):
            blobs = read_blobs(self.root, self.commit, names)
        self.assertEqual(blobs, {name: (self.root / name).read_bytes() for name in names})
        self.assertEqual(sum("ls-files" in call for call in calls), 1)
        self.assertFalse(any(arg.startswith(f"{self.commit}:") for call in calls for arg in call))

    def test_shallow_checkout_does_not_need_unavailable_commit_parents(self):
        shallow = self.parent_path / "shallow"
        self.git("clone", "-q", "--depth=1", "--branch", TAG, self.root.as_uri(), str(shallow))
        self.git("-C", str(shallow), "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
        self.secure_tree(shallow)
        self.assertTrue((shallow / ".git/shallow").is_file())
        self.assertEqual(verify_release(shallow, TAG, opener=self.opener)["commit"], self.commit)

    def test_rejects_staged_only_change_without_running_status(self):
        readme = self.root / "README.md"
        readme.write_text("staged content, worktree restored\n")
        readme.chmod(0o644)
        self.git("add", "README.md")
        readme.write_text("second commit\n")
        readme.chmod(0o644)
        with self.assertRaisesRegex(ReleaseError, "index|staged|immutable"):
            verify_release(self.root, TAG, opener=self.opener)

    def test_registered_manifest_reads_blob_and_checks_all_registered_digests(self):
        release = verify_release(self.root, TAG, opener=self.opener)
        raw = (self.root / "config/coolify-release.yml").read_bytes()
        with patch("scripts.operator_release.read_blob", return_value=raw) as blob_reader:
            manifest = registered_manifest(self.root, release)
        blob_reader.assert_called_once_with(self.root, self.commit, "config/coolify-release.yml")
        self.assertEqual(manifest["version"], release["coolify_version"])
        for field, mismatch in (
            ("manifest_sha256", "0" * 64),
            ("fingerprint", "sha256:" + "0" * 64),
            ("coolify_version", "9.9.9"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ReleaseError, "manifest identity"):
                registered_manifest(self.root, {**release, field: mismatch})

    def test_annotated_tag_is_recursively_resolved_to_its_commit(self):
        self.git("tag", "-d", TAG)
        self.git("tag", "-a", TAG, "-m", "fixture release")
        annotated = self.git("rev-parse", f"refs/tags/{TAG}")
        self.responses[f"https://api.github.com/repos/{REPOSITORY}/git/ref/tags/{TAG}"] = {
            "ref": f"refs/tags/{TAG}",
            "object": {"type": "tag", "sha": annotated},
        }
        self.responses[f"https://api.github.com/repos/{REPOSITORY}/git/tags/{annotated}"] = {
            "object": {"type": "commit", "sha": self.commit},
        }
        result = verify_release(self.root, TAG, opener=self.opener)
        self.assertEqual(result["commit"], self.commit)

    def test_rejects_short_or_mismatched_expected_commit(self):
        with self.assertRaises(ReleaseError):
            verify_release(self.root, TAG, expected_commit=self.commit[:8], opener=self.opener)
        with self.assertRaises(ReleaseError):
            verify_release(self.root, TAG, expected_commit="c" * 40, opener=self.opener)

    def test_rejects_prerelease_draft_and_non_version_tags(self):
        for changes in (
            {"prerelease": True},
            {"draft": True},
            {"tag_name": "v0.2.9-rc.1"},
        ):
            response = dict(self.responses[
                f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}"
            ])
            response.update(changes)
            self.responses[
                f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}"
            ] = response
            with self.subTest(changes=changes), self.assertRaises(ReleaseError):
                verify_release(self.root, TAG, opener=self.opener)

    def test_git_fsmonitor_configuration_cannot_execute_during_checkout_check(self):
        marker = self.parent_path / "fsmonitor-was-run"
        self.git("config", "core.fsmonitor", f"!touch {marker}")
        verify_checkout(self.root, self.commit)
        self.assertFalse(marker.exists())

    def test_rejects_dirty_checkout_and_wrong_origin(self):
        untracked = self.root / "untracked.txt"
        untracked.write_text("local change")
        untracked.chmod(0o600)
        with self.assertRaisesRegex(ReleaseError, "uncommitted"):
            verify_release(self.root, TAG, opener=self.opener)
        (self.root / "untracked.txt").unlink()
        self.git("remote", "set-url", "origin", "https://github.com/attacker/repo.git")
        with self.assertRaisesRegex(ReleaseError, "origin"):
            verify_release(self.root, TAG, opener=self.opener)

    def test_rejects_tracked_change_even_when_git_index_flags_hide_it(self):
        path = self.root / "README.md"
        path.write_text("modified outside the immutable commit")
        path.chmod(0o644)
        self.git("update-index", "--assume-unchanged", "README.md")
        with self.assertRaisesRegex(ReleaseError, "differs from the immutable commit"):
            verify_release(self.root, TAG, opener=self.opener)

    def test_rejects_local_tag_that_does_not_match_published_commit(self):
        self.git("tag", "-f", TAG, "HEAD^")
        with self.assertRaisesRegex(ReleaseError, "local tag"):
            verify_release(self.root, TAG, opener=self.opener)

    def test_rejects_non_commit_reference_and_invalid_github_response(self):
        self.responses[f"https://api.github.com/repos/{REPOSITORY}/git/ref/tags/{TAG}"] = {
            "ref": "refs/tags/v0.2.7",
            "object": {"type": "blob", "sha": "d" * 40},
        }
        with self.assertRaises(ReleaseError):
            verify_release(self.root, TAG, opener=self.opener)

    def test_target_release_fetches_manifest_at_immutable_commit(self):
        manifest_bytes = (Path(__file__).resolve().parents[1] / "config/coolify-release.yml").read_bytes()
        blob_id = hashlib.sha1(b"blob " + str(len(manifest_bytes)).encode() + b"\0" + manifest_bytes).hexdigest()
        latest = {
            "tag_name": TAG,
            "draft": False,
            "prerelease": False,
            "html_url": f"https://github.com/{REPOSITORY}/releases/tag/{TAG}",
        }
        contents = {
            "path": "config/coolify-release.yml",
            "encoding": "base64",
            "size": len(manifest_bytes),
            "sha": blob_id,
            "content": __import__("base64").b64encode(manifest_bytes).decode(),
        }
        self.responses[f"https://api.github.com/repos/{REPOSITORY}/releases/latest"] = latest
        self.responses[
            f"https://api.github.com/repos/{REPOSITORY}/contents/config/coolify-release.yml?ref={self.commit}"
        ] = contents
        identity, manifest = target_release(opener=self.opener)
        self.assertEqual(identity["tag"], TAG)
        self.assertEqual(identity["commit"], self.commit)
        self.assertEqual(identity["manifest_sha256"], hashlib.sha256(manifest_bytes).hexdigest())
        self.assertEqual(identity["coolify_version"], manifest["version"])
        self.transfer()
        current, result = target_release(opener=self.opener)
        self.assertEqual(current, dict(identity, repository=ORG))
        self.assertEqual(result, manifest)
        self.responses[f"https://api.github.com/repos/{ORG}"] = repository_row()
        with self.assertRaises(ReleaseError):
            target_release(TAG, opener=self.opener)

    def test_target_release_rejects_manifest_blob_mismatch(self):
        manifest_bytes = (Path(__file__).resolve().parents[1] / "config/coolify-release.yml").read_bytes()
        self.responses[f"https://api.github.com/repos/{REPOSITORY}/releases/latest"] = {
            "tag_name": TAG,
            "draft": False,
            "prerelease": False,
            "html_url": f"https://github.com/{REPOSITORY}/releases/tag/{TAG}",
        }
        self.responses[
            f"https://api.github.com/repos/{REPOSITORY}/contents/config/coolify-release.yml?ref={self.commit}"
        ] = {
            "path": "config/coolify-release.yml",
            "encoding": "base64",
            "size": len(manifest_bytes),
            "sha": "e" * 40,
            "content": __import__("base64").b64encode(manifest_bytes).decode(),
        }
        with self.assertRaisesRegex(ReleaseError, "blob check"):
            target_release(opener=self.opener)

    def test_explicit_rate_limit_signals_only_return_a_valid_utc_time(self):
        for code, headers, retry in (
            (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "120"}, "1970-01-01T00:02:00+00:00"),
            (429, {"retry-after": "80"}, "1970-01-01T00:03:00+00:00"),
            (403, {"Retry-After": "80", "x-ratelimit-reset": "220", "x-ratelimit-remaining": "0"},
             "1970-01-01T00:03:40+00:00"),
            (429, {"retry-after": "private", "x-ratelimit-reset": "9" * 1000}, None),
            (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "10"}, None),
        ):
            body = io.BytesIO(b"private")
            opener = Mock(side_effect=HTTPError("https://example.org", code, "private", headers, body))
            with self.subTest(code=code, retry=retry), patch("scripts.operator_release.time.time", return_value=100):
                with self.assertRaises(GitHubRateLimit) as error:
                    target_release(opener=opener)
                self.assertEqual(error.exception.retry_at, retry)
                self.assertNotIn("private", str(error.exception))
                self.assertTrue(body.closed)
                self.assertEqual(opener.call_count, 1)

    def test_api_errors_do_not_disclose_response_body(self):
        private = "private-github-response"
        error = HTTPError(
            f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}",
            403,
            "Forbidden",
            {},
            io.BytesIO(private.encode()),
        )
        with self.assertRaises(ReleaseError) as caught:
            verify_release(self.root, TAG, opener=Mock(side_effect=error))
        self.assertNotIn(private, str(caught.exception))
        self.assertNotIsInstance(caught.exception, GitHubRateLimit)


if __name__ == "__main__":
    unittest.main()
