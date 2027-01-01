"""Offline move inventory. Use real recovery-kit archives with synthetic contents only."""

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from scripts import operator_move as move, solo_vps_cli
from scripts.recovery_kit import export_kit


ROOT = Path(__file__).resolve().parents[1]
DIGEST = "sha256:" + "a" * 64
COPY_ID = "c" * 64
SOPS_SHAPE = """AWS_ACCESS_KEY_ID: ENC[fixture]
AWS_SECRET_ACCESS_KEY: ENC[fixture]
RESTIC_PASSWORD: ENC[fixture]
sops:
  mac: ENC[fixture]
  age:
    - recipient: fixture
      enc: fixture
"""


class MoveTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name)
        self.inventory = self.home / ".local/share/solo-vps/config/move.toml"
        self.kit = self.home / "solo-vps-recovery-kit.tar.gz"
        self.data = self.home / "data"
        for name in ("config/config.yml", "secrets/backup.enc.yaml"):
            file = self.data / name
            file.parent.mkdir(parents=True)
            file.write_text(SOPS_SHAPE if name.startswith("secrets/") else "synthetic: PRIVATE-MARKER\n")
        export_kit(self.data, self.kit, source_revision="v0.2.9")
        self.sha = hashlib.sha256(self.kit.read_bytes()).hexdigest()
        self.now = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=1)
        self.copied = move.utc(self.now - timedelta(hours=2))
        self.restored = move.utc(self.now - timedelta(hours=1))
        self.text = "\n".join([
            'version = 1', 'ubuntu = "24.04"', 'coolify = "4.7.10"', 'source_revision = "v0.2.9"',
            'max_age_hours = 24', f'kit_sha256 = "{self.sha}"', '[review]',
            *(key + " = true" for key in move.REVIEW),
            "[app.blog]", 'postgres = ["db"]', 'volumes = ["uploads"]',
            f'image = "{DIGEST}"', f'pulled_image = "{DIGEST}"', f'pulled_at = "{self.copied}"',
        ]) + "\n"
        for key in ("restic", "coolify_db", "postgres.db", "volume.uploads"):
            self.text += (f'[{key}]\nlocation = "object_storage"\nbackup_at = "{self.copied}"\n'
                          f'copy_id = "{COPY_ID}"\nrestored_id = "{COPY_ID}"\nrestored_at = "{self.restored}"\n')
        self.text += 'method = "archive"\n'
        self.doc = tomllib.loads(self.text)

    def save(self, text):
        self.inventory.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.inventory.write_text(text)
        self.inventory.chmod(0o600)

    def invoke(self, *args, code=2, as_json=True, version=1):
        cmd = [str(ROOT / "bin/solo-vps"), "move", *args]
        if as_json:
            cmd.append("--json")
        run = subprocess.run(cmd, cwd=self.home, capture_output=True, text=True, timeout=10,
                             env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"})
        self.assertEqual(run.returncode, code, run.stderr)
        self.assertEqual(run.stderr, "")
        for private in (str(self.home), self.sha, DIGEST, COPY_ID, "PRIVATE-MARKER", "Traceback"):
            self.assertNotIn(private, run.stdout)
        if not as_json:
            return run.stdout
        self.assertEqual(len(run.stdout.splitlines()), 1)
        doc = json.loads(run.stdout)
        self.assertEqual(doc["schema"], f"solo-vps.move.v{version}")
        self.assertEqual(doc["exit_code"], code)
        self.assertEqual(doc["request_ok"], code == 0)
        self.assertIs(doc["cutover_ready"], False)
        return doc

    def generate(self, answers, code=0):
        stream = io.StringIO()
        with (patch("sys.stdin.isatty", return_value=True), patch.object(stream, "isatty", return_value=True),
              patch("builtins.input", side_effect=answers), redirect_stdout(stream)):
            rc = solo_vps_cli.main(["move", "--init", "--inventory", str(self.inventory)])
        self.assertEqual(rc, code, stream.getvalue())
        return stream.getvalue()

    def test_plan_restores_shared_data_once_before_each_app(self):
        self.save(self.text + '[app.api]\npostgres = ["db"]\nvolumes = []\n'
                  f'image = "{DIGEST}"\npulled_image = "{DIGEST}"\npulled_at = "{self.copied}"\n')
        steps = self.invoke("--plan", code=0)["steps"]
        self.assertEqual([s["action"] for s in steps], [
            "ISOLATE", "VERIFY_KIT", "STAGE_FILES", "RESTORE_PANEL", "RESTORE_DATABASE",
            "RESTORE_FILES", "CHECK_APP", "CHECK_APP", "OWNER_REVIEW"])
        self.assertEqual(steps[-3]["depends_on"], ["postgres/db", "volume/uploads"])
        self.assertEqual(steps[-2]["depends_on"], ["postgres/db"])
        self.assertIn("Requires postgres/db", self.invoke("--plan", as_json=False, code=0))

    def test_plan_lists_only_repairs_if_a_copy_or_review_is_missing(self):
        self.save(self.text.replace("jobs = true", "jobs = false").replace("object_storage", "vps"))
        steps = self.invoke("--plan")["steps"]
        self.assertEqual([s["action"] for s in steps], ["RESOLVE"] * 4 + ["REVIEW"])
        self.assertEqual(steps[-1]["resource"], "jobs")

    def test_issue_omits_resource_aliases_and_ids(self):
        self.save(self.text.replace("uploads", "my_private_uploads").replace("blog", "my_private_blog"))
        output = self.invoke("--issue", "--inventory", str(self.inventory), "--kit", str(self.kit),
                             as_json=False, code=0)
        self.assertIn("REHEARSAL_CANDIDATE", output)
        self.assertNotIn("my_private", output)
        self.assertNotIn("postgres", output)

    def test_compare_multiple_files_and_block_wrong_archive_without_disclosing_data(self):
        db = self.home / "PRIVATE-MARKER.dump"
        archive = self.home / "uploads.tar"
        db.write_bytes(b"a" * (1024 * 1024) + b"private tail")
        archive.write_bytes(b"private upload")
        text = self.text
        for section, file in (("postgres.db", db), ("volume.uploads", archive)):
            file.chmod(0o600)
            before, after = text.split(f"[{section}]")
            text = before + f"[{section}]" + after.replace(COPY_ID, hashlib.sha256(file.read_bytes()).hexdigest(), 2)
        self.save(text)
        opts = ("--check-copy", "postgres/db", str(db), "--check-copy", "volume/uploads", str(archive))
        self.assertNotIn("file_checks", self.invoke(code=0))
        doc = self.invoke(*opts, code=0)
        self.assertEqual(doc["file_checks"], {"selected": 2, "matched": 2})
        self.assertEqual([r.get("local_file_check") for r in doc["resources"]].count("MATCH"), 2)
        self.assertIn("2/2 selected files match", self.invoke(*opts, code=0, as_json=False))
        archive.write_bytes(b"private change")
        brief = self.invoke("--brief", *opts)
        self.assertEqual(brief["reason_code"], "COPY_HASH_MISMATCH")
        self.assertEqual(brief["first_blocker"], "volume/uploads")
        self.assertEqual(brief["file_checks"], {"selected": 2, "matched": 1})
        self.assertEqual(brief["next_action"], "CHECK_COPY")
        self.assertNotIn("resources", brief)
        issue = self.invoke("--issue", *opts, as_json=False)
        self.assertIn("COPY_HASH_MISMATCH", issue)
        self.assertNotIn("uploads", issue)
        self.assertNotIn(hashlib.sha256(db.read_bytes()).hexdigest(), issue)
        self.assertEqual(self.inventory.read_text(), text)

    def test_match_does_not_attest_to_restore_location_or_freshness(self):
        file = self.home / "db.dump"
        file.write_bytes(b"demo")
        file.chmod(0o600)
        item = self.doc["coolify_db"]
        item["copy_id"] = hashlib.sha256(file.read_bytes()).hexdigest()
        for reason, fields in (
            ("OTHER_COPY_TESTED", {}),
            ("NO_RESTORE", {"restored_id": "", "restored_at": ""}),
            ("STALE_COPY", {"backup_at": self.now - timedelta(hours=25)}),
            ("LOCAL_ONLY", {"location": "vps"}),
        ):
            item.update(fields)
            doc = move.report(self.doc, self.kit, now=self.now, selected=[("coolify_db", file)])
            self.assertEqual(doc["reason_code"], reason)
            self.assertEqual(doc["resources"][2]["local_file_check"], "MATCH")
            self.assertEqual(doc["exit_code"], 2)

    def test_invalid_selection_is_rejected_before_any_file_is_opened(self):
        self.doc["volume"]["uploads"]["method"] = "snapshot"
        for name in ("restic", "kit", "image/blog", "postgres/unknown", "volume/uploads", "coolify_db"):
            with self.subTest(name=name), patch.object(move, "compare_file") as compare:
                with self.assertRaisesRegex(move.InventoryError, "COPY_SELECTION_INVALID"):
                    move.report(self.doc, self.kit, selected=[("coolify_db", "one"), (name, "two")])
                compare.assert_not_called()
        self.assertEqual(self.invoke("--init", "--check-copy", "coolify_db", "one")["reason_code"], "INIT_INTERACTIVE")
        self.assertFalse(self.inventory.exists())

    def test_move_argument_errors_do_not_disclose_private_paths(self):
        for flags in ([], ["--json"], ["--issue"]):
            with self.subTest(flags=flags):
                result = subprocess.run(
                    [str(ROOT / "bin/solo-vps"), "move", *flags, "--check-copy", "postgres/db",
                     "/tmp/a", "PRIVATE-MARKER.dump"],
                    cwd=self.home, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("--help", result.stderr)
                self.assertNotIn("PRIVATE-MARKER", result.stderr)
                self.assertNotIn("/tmp/a", result.stderr)

    def test_missing_empty_shared_linked_and_special_files_are_blocked(self):
        path = self.home / "PRIVATE-MARKER"
        self.save(self.text)
        opts = ("--check-copy", "coolify_db", str(path))
        def blocked():
            self.assertEqual(self.invoke(*opts)["reason_code"], "COPY_FILE_UNAVAILABLE")
        blocked()
        path.touch(mode=0o600)
        blocked()
        path.write_bytes(b"private dump")
        path.chmod(0o644)
        blocked()
        path.unlink()
        path.symlink_to(self.kit)
        blocked()
        path.unlink()
        other = self.home / "another.dump"
        other.write_bytes(b"private dump")
        other.chmod(0o600)
        path.hardlink_to(other)
        blocked()
        path.unlink()
        os.mkfifo(path, 0o600)
        blocked()

    def test_replacement_during_hash_is_not_a_match(self):
        file = self.home / "db.dump"
        file.write_bytes(b"known")
        file.chmod(0o600)
        expected = hashlib.sha256(file.read_bytes()).hexdigest()
        original = os.fstat
        def swap(fd):
            before = original(fd)
            if file.exists():
                file.rename(self.home / "moved")
            return before
        with patch.object(move.os, "fstat", side_effect=swap):
            self.assertEqual(move.compare_file(file, expected), "COPY_FILE_UNAVAILABLE")

    def check_reason(self, reason, first):
        doc = move.report(self.doc, self.kit, now=self.now)
        self.assertEqual(doc["reason_code"], reason)
        self.assertEqual(doc["first_blocker"], first)
        self.assertFalse(doc["cutover_ready"])
        self.assertEqual(doc["request_ok"], reason == "REHEARSAL_CANDIDATE")
        self.assertIn(move.HINTS[reason], move.render(doc))
        return doc

    def test_real_launcher_offline_candidate_is_read_only(self):
        self.save(self.text)
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.home.rglob("*") if p.is_file()}
        before = snapshot()
        doc = self.invoke(code=0)
        self.assertEqual(doc["reason_code"], "REHEARSAL_CANDIDATE")
        self.assertEqual(doc["scope"], "OWNER_DECLARED")
        self.assertEqual(doc["next_action"], "PLAN_REHEARSAL")
        self.assertEqual(len(doc["resources"]), 6)
        self.assertLess(len(json.dumps(doc, separators=(",", ":"))), 2048)
        self.assertIn("Keep the original VPS", self.invoke(code=0, as_json=False))
        self.assertEqual(before, snapshot())

    def test_explicit_native_system_and_private_issue(self):
        self.generate(["13", "4.7.10", "a" * 40, "", "blog", "-", "-", "n"])
        spec = tomllib.loads(self.inventory.read_text())
        self.assertEqual((spec["version"], spec["system"]), (2, "debian-13-amd64"))
        self.assertNotIn("ubuntu", spec)
        data = dict(self.doc, version=2)
        del data["ubuntu"]
        for system, label in move.SYSTEMS.items():
            spec = dict(data, system=system)
            doc = move.report(spec, self.kit, now=self.now)
            self.assertTrue(doc["request_ok"])
            self.assertIn(label, move.rehearsal(spec, doc)[0]["instruction"])
            self.assertIn(label, move.render(doc))
            self.assertNotIn("system", move.brief_report(doc))
        for change in (dict(system="debian-12-amd64"), dict(ubuntu="24.04", system="debian-13-amd64"),
                       dict(version=True, ubuntu="24.04"), dict(version=1, system="ubuntu-26.04-amd64"), {}):
            with self.assertRaises(move.InventoryError):
                move.report(dict(data, **change), self.kit)
        self.save(self.text.replace("version = 1", "version = 2").replace('ubuntu = "24.04"',
                                                                          'system = "debian-13-amd64"'))
        self.assertEqual(self.invoke("--plan", code=0, version=2)["system"], "debian-13-amd64")
        issue = self.invoke("--issue", code=0, as_json=False)
        self.assertIn("REHEARSAL_CANDIDATE", issue)
        self.assertNotIn("debian", issue)

    def test_v2_inventory_keeps_a_v1_brief_on_success_and_refusal(self):
        source = self.text.replace("version = 1", "version = 2").replace(
            'ubuntu = "24.04"', 'system = "debian-13-amd64"')
        for data, code in ((source, 0), (source.split("[volume.uploads]")[0], 2)):
            with self.subTest(code=code):
                self.save(data)
                full = self.invoke(code=code, version=2)
                brief = self.invoke("--brief", code=code)
                self.assertEqual(full["system"], "debian-13-amd64")
                for field in ("resources", "system", "ubuntu", "coolify", "max_age_hours"):
                    self.assertNotIn(field, brief)
                for field in ("reason_code", "first_blocker", "blocked_count", "resource_count", "next_action"):
                    self.assertEqual(brief[field], full[field])
                self.assertEqual(brief["reason_code"], "MISSING_COPY" if code else "REHEARSAL_CANDIDATE")

    def test_init_private_shared_dependencies_and_empty_defaults(self):
        self.generate(["26.04", "4.7.10", "a" * 40, "", "bad.path", "blog", "db", "uploads", "y",
                       "site", "db", "", "-", "n"])
        self.assertEqual(self.inventory.stat().st_mode & 0o777, 0o600)
        data = tomllib.loads(self.inventory.read_text())
        self.assertEqual(data["app"]["site"]["volumes"], [])
        self.assertEqual(data["max_age_hours"], 24)
        self.assertEqual(set(data["review"]), set(move.REVIEW))
        doc = self.invoke()
        self.assertEqual(doc["reason_code"], "KIT_REVISION")
        self.assertCountEqual(doc["review_required"], move.REVIEW)
        self.assertEqual([r["resource"] for r in doc["resources"]].count("postgres/db"), 1)
        self.assertEqual(doc["resources"][-1]["status"], "IMAGE_MISSING")
        before = self.inventory.read_bytes()
        self.assertIn("INVENTORY_EXISTS", self.generate([], code=2))
        self.assertEqual(self.inventory.read_bytes(), before)

    def test_no_init_side_effects_on_abort_or_noninteractive_use(self):
        self.assertIn("INIT_CANCELLED", self.generate([EOFError()], code=2))
        self.assertEqual(self.invoke("--init")["reason_code"], "INIT_INTERACTIVE")
        self.assertIn("INIT_INTERACTIVE", self.invoke("--init", as_json=False))
        self.assertFalse(self.inventory.parent.exists())
        self.assertEqual(self.invoke()["reason_code"], "INVENTORY_MISSING")
        self.assertFalse(self.inventory.parent.exists())

    def test_inventory_cannot_replace_another_writers_file(self):
        def other_writer():
            self.save("preserve")
            return "new"
        with patch.object(move, "collect", side_effect=other_writer):
            self.assertIn("INVENTORY_EXISTS", self.generate([], code=2))
        self.assertEqual(self.inventory.read_text(), "preserve")
        self.assertEqual(list(self.inventory.parent.iterdir()), [self.inventory])

    def test_unlisted_volume_evidence_still_blocks(self):
        self.save(self.text.split("[volume.uploads]")[0])
        doc = self.invoke()
        self.assertEqual(doc["reason_code"], "MISSING_COPY")
        self.assertEqual(doc["first_blocker"], "volume/uploads")
        self.assertEqual(doc["next_action"], "CHECK_COPY")
        self.assertIn("volume/uploads", self.invoke(as_json=False))

    def test_brief_view_reports_all_blockers_with_bounded_size(self):
        names = ["upload" + str(i) for i in range(98)]
        self.save(self.text.split("[volume.uploads]")[0].replace('["uploads"]', json.dumps(names))
                  .replace(" = true", " = false"))
        brief = self.invoke("--brief")
        self.assertEqual(brief["resource_count"], 103)
        self.assertEqual(brief["blocked_count"], 98)
        self.assertEqual(brief["first_blocker"], "volume/upload0")
        self.assertEqual(brief["reason_code"], "MISSING_COPY")
        self.assertCountEqual(brief["review_required"], move.REVIEW)
        self.assertNotIn("resources", brief)
        self.assertLess(len(json.dumps(brief, separators=(",", ":"))), 512)
        self.assertIn("98/103", self.invoke("--brief", as_json=False))
        self.save(self.text)
        self.assertEqual(self.invoke("--brief", code=0)["next_action"], "PLAN_REHEARSAL")

    def test_source_only_copy_and_unidentified_method(self):
        item = self.doc["volume"]["uploads"]
        item["location"] = "vps"
        self.check_reason("LOCAL_ONLY", "volume/uploads")
        item["location"] = "external"
        del item["method"]
        self.check_reason("VOLUME_METHOD", "volume/uploads")

    def test_freshness_boundary_uses_copy_not_restore_date(self):
        item = self.doc["postgres"]["db"]
        item["backup_at"] = self.now - timedelta(hours=24)
        self.check_reason("REHEARSAL_CANDIDATE", None)
        item["backup_at"] = self.now - timedelta(hours=24, seconds=1)
        doc = self.check_reason("STALE_COPY", "postgres/db")
        self.assertEqual(doc["resources"][3]["age_hours"], 24)
        self.assertTrue(doc["resources"][3]["tested_copy"])

    def test_old_restore_does_not_cover_a_new_copy(self):
        item = self.doc["coolify_db"]
        item["restored_id"] = "d" * 64
        doc = self.check_reason("OTHER_COPY_TESTED", "coolify_db")
        self.assertFalse(doc["resources"][2]["tested_copy"])
        self.assertIn("different or unidentified", move.render(doc))
        item["restored_id"] = item["restored_at"] = ""
        self.check_reason("NO_RESTORE", "coolify_db")
        item["copy_id"] = ""
        self.check_reason("COPY_ID_MISSING", "coolify_db")

    def test_owner_must_account_for_mounts_access_jobs_and_dependencies(self):
        self.doc["review"].pop("mounts")
        self.doc["review"]["access"] = False
        doc = self.check_reason("REVIEW_REQUIRED", None)
        self.assertCountEqual(doc["review_required"], ["access", "mounts"])

    def test_image_must_match_the_independent_pull(self):
        image = self.doc["app"]["blog"]
        image["pulled_image"] = "sha256:" + "b" * 64
        self.check_reason("IMAGE_UNCHECKED", "image/blog")
        image["pulled_image"] = image["pulled_at"] = ""
        self.check_reason("IMAGE_UNCHECKED", "image/blog")
        image["image"] = ""
        self.check_reason("IMAGE_MISSING", "image/blog")

    def test_kit_integrity_revision_and_independent_copy_are_separate(self):
        self.doc["kit_sha256"] = ""
        doc = self.check_reason("KIT_OFFSITE", "kit")
        self.assertEqual(doc["resources"][0]["integrity"], "PASS")
        self.doc["kit_sha256"] = "0" * 64
        self.check_reason("KIT_OFFSITE", "kit")
        self.doc["source_revision"] = "b" * 40
        self.check_reason("KIT_REVISION", "kit")
        self.kit.chmod(0o644)
        self.check_reason("KIT_INVALID", "kit")
        self.kit.chmod(0o600)
        self.kit.write_bytes(b"not-a-kit")
        self.check_reason("KIT_INVALID", "kit")
        self.kit.unlink()
        self.check_reason("KIT_MISSING", "kit")

    def replace_kit(self, created=None):
        # Match the report's clock even if several exports span a second boundary.
        self.kit.unlink()
        with patch("scripts.recovery_kit.datetime") as clock:
            clock.now.return_value = created or self.now
            export_kit(self.data, self.kit, source_revision="v0.2.9")
        self.doc["kit_sha256"] = hashlib.sha256(self.kit.read_bytes()).hexdigest()

    def test_future_kit_is_invalid_before_credential_checks(self):
        (self.data / "secrets/backup.enc.yaml").unlink()
        self.replace_kit(self.now + timedelta(microseconds=1))
        self.check_reason("KIT_INVALID", "kit")

    def test_config_only_kit_does_not_cover_restic_access(self):
        (self.data / "secrets/backup.enc.yaml").unlink()
        self.replace_kit()
        self.check_reason("KIT_CREDENTIALS", "kit")

    def test_kit_needs_both_sops_shape_and_owner_check(self):
        self.doc["review"]["credentials"] = False
        self.check_reason("REVIEW_REQUIRED", None)
        for text in ("synthetic: PRIVATE-MARKER", SOPS_SHAPE.replace("mac:", "unused:"),
                     SOPS_SHAPE.replace("RESTIC_PASSWORD: ENC[fixture]", "RESTIC_PASSWORD: missing")):
            (self.data / "secrets/backup.enc.yaml").write_text(text)
            self.replace_kit()
            self.check_reason("KIT_CREDENTIALS", "kit")

    def test_bounded_kit_inspection_includes_expanded_size_and_count(self):
        with patch.object(move, "KIT_LIMIT", self.kit.stat().st_size + 1):
            self.check_reason("KIT_INVALID", "kit")
        with self.assertRaises(move.RecoveryKitError):
            move.read_verified_kit(self.kit, max_members=2)
        with patch.object(tarfile, "open") as opened:
            archive = opened.return_value.__enter__.return_value
            files = [tarfile.TarInfo(name) for name in ("config/config.yml", "manifest.json")]
            for member in files:
                member.size = 12000
            archive.__iter__.return_value = files
            archive.extractfile.return_value = io.BytesIO(b"fixture")
            with self.assertRaisesRegex(move.RecoveryKitError, "member size"):
                move.read_verified_kit(self.kit, max_payload_bytes=20480)
            archive.extractfile.assert_called_once_with(files[0])

    def test_inventory_is_private_bounded_and_outside_source(self):
        self.save(self.text)
        self.inventory.chmod(0o644)
        self.assertEqual(self.invoke()["reason_code"], "PRIVATE_FILE_REQUIRED")
        self.save(" " * (move.MAX_SIZE + 1))
        self.assertEqual(self.invoke()["reason_code"], "INVENTORY_INVALID")
        self.inventory.unlink()
        self.inventory.symlink_to(self.kit)
        self.assertEqual(self.invoke()["reason_code"], "PRIVATE_FILE_REQUIRED")
        self.assertEqual(self.invoke("--inventory", str(ROOT / "move.toml"))["reason_code"],
                         "PRIVATE_FILE_REQUIRED")

    def test_malformed_private_details_do_not_escape(self):
        for bad in (
            'password = "PRIVATE-MARKER"\n' + self.text,
            'broken = "PRIVATE-MARKER',
            self.text.replace("uploads", "PRIVATE-MARKER.x"),
            self.text.replace('["db"]', '["db", "db"]'),
            self.text.replace("postgres.db", "postgres.unrelated"),
            self.text.replace('volumes = ["uploads"]', ""),
            self.text.replace('version = 1', 'version = true'),
            self.text.replace(self.copied, "2100-01-01T00:00:00Z"),
            self.text.replace(self.restored, "2000-01-01T00:00:00Z"),
            self.text.replace(self.restored, ""),
            self.text.replace(self.copied, "2026-01-01"),
            self.text.replace("4.7.10", "PRIVATE-MARKER"),
        ):
            with self.subTest(sample=bad[:25]):
                self.save(bad)
                self.assertEqual(self.invoke()["reason_code"], "INVENTORY_INVALID")

    def test_custom_paths_kit_symlink_and_stateless_app(self):
        self.save(self.text.split("[postgres.db]")[0].replace('["db"]', '[]').replace('["uploads"]', '[]'))
        alias = self.home / "untrusted.tar.gz"
        alias.symlink_to(self.kit)
        self.assertEqual(self.invoke("--kit", str(alias))["reason_code"], "KIT_INVALID")
        custom = self.home / "other.toml"
        self.inventory.rename(custom)
        doc = self.invoke("--inventory", str(custom), "--kit", str(self.kit), code=0)
        self.assertEqual(len(doc["resources"]), 4)
