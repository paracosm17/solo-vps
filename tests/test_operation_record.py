"""Bounded private publication and retrieval for completed operation reports."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import concurrent.futures
import unittest
from unittest.mock import patch

from scripts import operation_record


def result(operation_id: str, *, outcome: str = "SUCCESS", warnings: list[str] | None = None) -> dict:
    return {
        "schema_version": 1,
        "operation_id": operation_id,
        "created_at": "2026-11-27T12:00:00Z",
        "updated_at": "2026-11-27T12:05:00Z",
        "outcome": outcome,
        "exit_code": 0 if outcome in {"SUCCESS", "NO_OP"} else 1,
        "phase": {"active": None, "last_completed": "complete", "stopped_at": None},
        "execution_state": "STOPPED",
        "source": {
            "active_commit": "89abcdef0123456789abcdef0123456789abcdef",
            "target_commit": "89abcdef0123456789abcdef0123456789abcdef",
        },
        "runtime": {
            "expected_coolify": "4.7.8",
            "observed_coolify": "4.7.8",
            "observation": "OBSERVED",
            "observed_at": "2026-11-27T12:04:30Z",
        },
        "changes": {"source": "UNCHANGED", "host": "NONE"},
        "checks": {"passed": ["coolify", "host", "audit"], "failed": [], "skipped": []},
        "next_action": "NONE",
        "warnings": warnings or [],
        "installation_identity": "private-installation-identity",
        "target_host": "private.example.test",
        "raw_stderr": "PRIVATE-STDERR-MARKER",
        "environment": {"TOKEN": "PRIVATE-ENV-MARKER"},
        "checkpoint_reference": "/private/checkpoint/archive",
    }


class OperationRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="solo-vps-operation-record-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "state" / "cli"

    def test_publish_and_read_latest_allowlisted_report(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        report = store.latest()
        self.assertIsNotNone(report)
        self.assertIn("SUCCESS", report)
        self.assertIn("4.7.8", report)
        for marker in (
            "private-installation-identity",
            "private.example.test",
            "PRIVATE-STDERR-MARKER",
            "PRIVATE-ENV-MARKER",
            "/private/checkpoint/archive",
        ):
            self.assertNotIn(marker, report)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / "reports").stat().st_mode & 0o777, 0o700)
        self.assertEqual(next((self.root / "reports").glob("*.md")).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "latest").stat().st_mode & 0o777, 0o600)

    def test_latest_result_is_allowlisted_and_bound_to_markdown(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        structured = store.latest_result()
        self.assertEqual(structured["operation_id"], "op-2026-0001")
        for private_key in ("installation_identity", "target_host", "raw_stderr", "environment", "checkpoint_reference"):
            self.assertNotIn(private_key, structured)
        pointer = json.loads((self.root / "latest").read_text())
        sidecar = self.root / "reports" / ".metadata" / f"{pointer['report']}.json"
        marker = json.loads(sidecar.read_text())
        marker["result"]["outcome"] = "FAILED"
        sidecar.write_text(json.dumps(marker, sort_keys=True, separators=(",", ":")) + "\n")
        sidecar.chmod(0o600)
        with self.assertRaises(operation_record.OperationRecordError):
            store.latest_result()

    def test_structured_result_limit_is_enforced_independently(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        oversized_json = result("op-large")
        oversized_json["checks"]["passed"] = ["audit"] * 34_000
        with self.assertRaisesRegex(operation_record.OperationRecordError, "structured operation result"):
            store.publish(oversized_json)
        self.assertFalse(self.root.exists())

    def test_duplicate_metadata_fields_are_refused_even_if_last_value_matches(self):
        store = operation_record.OperationRecordStore(self.root)
        path = store.publish(result("op-real"))
        sidecar = store.metadata / (path.name + ".json")
        for item in (store.pointer, sidecar):
            original = item.read_bytes()
            item.write_bytes(b'{"operation_id":"other",' + original[1:])
            with self.assertRaises(operation_record.OperationRecordError):
                store.latest_entry()
            item.write_bytes(original)
            self.assertEqual(store.latest_id(), "op-real")

    def test_republishing_malformed_older_record_does_not_replace_latest(self):
        store = operation_record.OperationRecordStore(self.root)
        first = store.publish(result("op-a"))
        store.publish(result("op-b"))
        sidecar = store.metadata / (first.name + ".json")
        marker = json.loads(sidecar.read_bytes())
        before = (store.pointer.read_bytes(), store.pointer.stat().st_ino, first.stat().st_mtime_ns)
        for key, invalid in (("exit_code", 0.0), ("exit_code", False), ("schema_version", 1.0),
                             ("schema_version", True)):
            with self.subTest(field=key, value=invalid):
                malformed = dict(marker, result=dict(marker["result"], **{key: invalid}))
                raw = json.dumps(malformed).encode()
                sidecar.write_bytes(raw)
                with self.assertRaises(operation_record.OperationRecordError):
                    store.publish(result("op-a"))
                self.assertEqual(sidecar.read_bytes(), raw)
                self.assertEqual((store.pointer.read_bytes(), store.pointer.stat().st_ino,
                                  first.stat().st_mtime_ns), before)
                self.assertEqual(store.latest_result()["operation_id"], "op-b")
        sidecar.write_text(json.dumps(marker))
        store.publish(result("op-a"))
        self.assertEqual(store.latest_id(), "op-a")

    def test_legacy_markdown_only_sidecar_remains_readable(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        pointer = json.loads((self.root / "latest").read_text())
        sidecar = self.root / "reports" / ".metadata" / f"{pointer['report']}.json"
        marker = json.loads(sidecar.read_text())
        marker.pop("result")
        sidecar.write_text(json.dumps(marker, sort_keys=True, separators=(",", ":")) + "\n")
        sidecar.chmod(0o600)
        self.assertIn("SUCCESS", store.latest())
        self.assertIsNone(store.latest_result())

    def test_report_write_before_metadata_failure_can_be_retried(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-previous"))
        original_create = operation_record._atomic_create

        def fail_sidecar(directory, destination, content):
            if directory == store.metadata:
                raise operation_record.OperationRecordError("simulated interruption before sidecar")
            return original_create(directory, destination, content)

        with patch.object(operation_record, "_atomic_create", side_effect=fail_sidecar):
            with self.assertRaises(operation_record.OperationRecordError):
                store.publish(result("op-retry"))
        self.assertEqual(store.latest_id(), "op-previous")
        retried = store.publish(result("op-retry"))
        self.assertTrue(retried.is_file())
        self.assertEqual(store.latest_id(), "op-retry")
        self.assertEqual(store.latest_result()["operation_id"], "op-retry")

    def test_read_does_not_change_directory_permissions(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        self.root.chmod(0o750)
        with self.assertRaises(operation_record.OperationRecordError):
            store.latest()
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o750)

    def test_same_id_update_is_copy_on_write_when_pointer_publication_fails(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        initial = result("op-2026-0001")
        store.publish(initial)
        original_report = store.latest()
        updated = result("op-2026-0001", warnings=["No reviewed direct transition is available."])
        original_replace = operation_record.os.replace

        def fail_latest(source, destination):
            if Path(destination).name == "latest":
                raise OSError("simulated pointer replacement failure")
            return original_replace(source, destination)

        with patch.object(operation_record.os, "replace", side_effect=fail_latest):
            with self.assertRaises(operation_record.OperationRecordError):
                store.publish(updated)
        self.assertEqual(store.latest(), original_report)

    def test_foreign_report_collision_is_refused_without_overwrite(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        reports = self.root / "reports"
        reports.mkdir(parents=True)
        payload = operation_record._render(result("operator-note"))
        digest = hashlib.sha256(payload).hexdigest()
        foreign = reports / f"operator-note.{digest}.md"
        foreign.write_text("keep this operator note\n")
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("operator-note"))
        self.assertEqual(foreign.read_text(), "keep this operator note\n")

    def test_retention_never_deletes_unmarked_operator_notes(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        reports = self.root / "reports"
        reports.mkdir(parents=True)
        foreign = reports / "operator-note.md"
        foreign.write_text("manual note\n")
        now = datetime(2026, 11, 27, tzinfo=timezone.utc)
        for index in range(22):
            store.publish(result(f"op-{index:04d}"), now=now + timedelta(seconds=index))
        self.assertEqual(foreign.read_text(), "manual note\n")

    def test_unknown_check_names_and_warning_text_are_rejected(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        invalid_checks = result("op-2026-0001")
        invalid_checks["checks"]["passed"].append("custom / token PRIVATE")
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(invalid_checks)
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("op-2026-0001", warnings=["PRIVATE-WARNING-MARKER"]))

    def test_concurrent_publish_and_retention_leave_valid_latest(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        now = datetime(2026, 11, 27, tzinfo=timezone.utc)

        def publish(index: int) -> None:
            store.publish(result(f"parallel-{index:03d}"), now=now + timedelta(seconds=index))

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(publish, range(24)))
        latest_id = store.latest_id()
        self.assertTrue(latest_id.startswith("parallel-"))
        self.assertIn(latest_id, store.latest())
        self.assertEqual(len(list((self.root / "reports").glob("*.md"))), 20)

    def test_symlinked_latest_pointer_is_rejected(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        (self.root / "latest").unlink()
        target = Path(self.temp.name) / "foreign-pointer"
        target.write_text("op-foreign\n")
        (self.root / "latest").symlink_to(target)
        with self.assertRaises(operation_record.OperationRecordError):
            store.latest()

    def test_foreign_latest_pointer_is_not_replaced(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        self.root.mkdir(parents=True)
        foreign = self.root / "latest"
        foreign.write_text("operator-owned pointer\n")
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("op-2026-0001"))
        self.assertEqual(foreign.read_text(), "operator-owned pointer\n")

    def test_symlinked_latest_pointer_is_not_replaced_on_publish(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        self.root.mkdir(parents=True)
        target = Path(self.temp.name) / "foreign-pointer"
        target.write_text("preserve this target\n")
        pointer = self.root / "latest"
        pointer.symlink_to(target)
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("op-2026-0001"))
        self.assertTrue(pointer.is_symlink())
        self.assertEqual(target.read_text(), "preserve this target\n")

    def test_registration_result_is_stable_and_publishable(self) -> None:
        record = operation_record.registration_result(
            "89abcdef0123456789abcdef0123456789abcdef",
            "4.7.8",
            "de305d5475b4431badb2eb6b9e546014",
            "2026-11-27T12:00:00Z",
        )
        store = operation_record.OperationRecordStore(self.root)
        store.publish(record)
        first = store.latest()
        self.assertIn("registration", first)
        self.assertEqual(record["operation_id"], "de305d5475b4431badb2eb6b9e546014")
        store.publish(record)
        self.assertEqual(store.latest_id(), record["operation_id"])

    def test_no_completed_report_returns_none(self) -> None:
        self.assertIsNone(operation_record.OperationRecordStore(self.root).latest())

    def test_pointer_failure_preserves_previous_report(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        original_replace = operation_record.os.replace

        def fail_latest(source, destination):
            if Path(destination).name == "latest":
                raise OSError("simulated pointer replacement failure")
            return original_replace(source, destination)

        with patch.object(operation_record.os, "replace", side_effect=fail_latest):
            with self.assertRaises(operation_record.OperationRecordError):
                store.publish(result("op-2026-0002"))
        self.assertIn("op-2026-0001", store.latest())
        self.assertEqual(json.loads((self.root / "latest").read_text())["operation_id"], "op-2026-0001")

    def test_failed_report_write_does_not_change_latest(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001"))
        with patch.object(operation_record.os, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(operation_record.OperationRecordError):
                store.publish(result("op-2026-0002"))
        self.assertIn("op-2026-0001", store.latest())

    def test_warn_text_with_secret_material_is_rejected(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        for warning in (
            "provider returned password=PRIVATE-WARNING-MARKER",
            "https://owner.example/private",
            "safe prefix\n- injected line",
        ):
            with self.subTest(warning=warning):
                with self.assertRaises(operation_record.OperationRecordError):
                    store.publish(result("op-2026-0001", warnings=[warning]))

    def test_markdown_warning_cannot_inject_html(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        store.publish(result("op-2026-0001", warnings=["No reviewed direct transition is available."]))
        report = store.latest()
        self.assertNotIn("<script>", report)
        self.assertIn("No reviewed direct transition is available.", report)

    def test_report_size_is_bounded(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        oversized = result("op-2026-0001", warnings=["safe warning " * 25_000])
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(oversized)
        self.assertFalse((self.root / "latest").exists())

    def test_invalid_id_and_unsafe_state_paths_are_rejected(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("../outside"))
        self.root.mkdir(parents=True)
        report_dir = self.root / "reports"
        elsewhere = Path(self.temp.name) / "elsewhere"
        elsewhere.mkdir()
        report_dir.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(operation_record.OperationRecordError):
            store.publish(result("op-2026-0001"))

    def test_retention_deletes_only_oldest_managed_reports(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        now = datetime(2026, 11, 27, tzinfo=timezone.utc)
        for index in range(22):
            item_id = f"op-{index:04d}"
            store.publish(result(item_id), now=now + timedelta(seconds=index))
        reports = sorted((self.root / "reports").glob("op-*.md"))
        self.assertEqual(len(reports), 20)
        self.assertFalse(any(path.name.startswith("op-0000.") for path in reports))
        self.assertFalse(any(path.name.startswith("op-0001.") for path in reports))
        self.assertTrue(any(path.name.startswith("op-0021.") for path in reports))
        self.assertEqual(store.latest_id(), "op-0021")

    def test_latest_survives_equal_mtime_retention_within_count_budget(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        now = datetime(2026, 11, 27, tzinfo=timezone.utc)
        for index in range(20):
            store.publish(result(f"op-{index:04d}"), now=now)
        latest_path = store.publish(result("aaa-new"), now=now)
        self.assertEqual(store.latest_id(), "aaa-new")
        self.assertTrue(latest_path.is_file())
        self.assertIn("aaa-new", store.latest())
        self.assertEqual(len(list((self.root / "reports").glob("*.md"))), 20)

    def test_age_retention_keeps_newer_report_and_latest(self) -> None:
        store = operation_record.OperationRecordStore(self.root)
        now = datetime(2026, 11, 27, tzinfo=timezone.utc)
        store.publish(result("op-old"), now=now - timedelta(days=91))
        store.publish(result("op-new"), now=now)
        self.assertFalse(any(path.name.startswith("op-old.") for path in (self.root / "reports").glob("*.md")))
        self.assertEqual(store.latest_id(), "op-new")


if __name__ == "__main__":
    unittest.main()
