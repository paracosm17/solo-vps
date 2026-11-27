"""Durable local phase journal and recovery guard tests."""
from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import operator_journal


COMMIT_A = "89abcdef0123456789abcdef0123456789abcdef"
COMMIT_B = "0123456789abcdef0123456789abcdef01234567"
FINGERPRINT = "a" * 64
OPERATION_ID = "de305d5475b4431badb2eb6b9e546014"
PLAN_ID = "b" * 64


class OperatorJournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="solo-vps-journal-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "state" / "cli"
        self.root.mkdir(parents=True, mode=0o700)
        self.root.chmod(0o700)
        self.installation_id = "c" * 32
        self.journal = operator_journal.OperationJournal(self.root, self.installation_id)

    def begin(self, *, operation_id: str = OPERATION_ID) -> dict:
        return self.journal.begin(
            operation_id=operation_id,
            pending_operation_id=None,
            source_commit=COMMIT_A,
            source_environment=FINGERPRINT,
            target_commit=COMMIT_B,
            target_environment="d" * 64,
            release_fingerprint=FINGERPRINT,
            expected_from="4.7.8",
            expected_to="4.8.0",
            checkpoint_id="e" * 32,
            plan_id=PLAN_ID,
            created_at="2026-11-27T12:00:00Z",
        )

    def test_begin_persists_fixed_identity_without_paths(self) -> None:
        state = self.begin()
        self.assertEqual(state["operation_id"], OPERATION_ID)
        self.assertEqual(state["phase"]["active"], None)
        self.assertEqual(self.journal.read(), state)
        serialized = (self.root / "operation-journal.json").read_text()
        self.assertNotIn(str(self.root), serialized)
        self.assertEqual((self.root / "operation-journal.json").stat().st_mode & 0o777, 0o600)

    def test_phase_before_and_after_are_durable_and_ordered(self) -> None:
        self.begin()
        before = self.journal.phase_before("checkpoint")
        self.assertEqual(before["phase"], {"active": "checkpoint", "last_completed": None, "stopped_at": None})
        after = self.journal.phase_after("checkpoint")
        self.assertEqual(after["phase"]["last_completed"], "checkpoint")
        with self.assertRaises(operator_journal.JournalError):
            self.journal.phase_after("coolify_upgrade")
        with self.assertRaises(operator_journal.JournalError):
            self.journal.phase_before("complete")

    def test_completion_requires_report_publication(self) -> None:
        self.begin()
        self.journal.phase_before("report_publication")
        with self.assertRaises(operator_journal.JournalError):
            self.journal.phase_after("report_publication")
        self.journal.mark_report_published(OPERATION_ID)
        self.journal.phase_after("report_publication")
        self.journal.phase_before("complete")
        state = self.journal.phase_after("complete")
        self.assertEqual(state["phase"]["last_completed"], "complete")
        self.assertTrue(state["report_published"])

    def test_interrupted_phase_requires_positive_stopped_confirmation(self) -> None:
        self.begin()
        self.journal.phase_before("coolify_upgrade")
        with self.assertRaises(operator_journal.JournalError):
            self.journal.reconcile_interruption(executor_stopped=False)
        recovered = self.journal.reconcile_interruption(executor_stopped=True)
        self.assertIsNone(recovered["phase"]["active"])
        self.assertEqual(recovered["phase"]["stopped_at"], "coolify_upgrade")
        self.assertEqual(self.journal.phase_before("coolify_upgrade")["phase"]["active"], "coolify_upgrade")

    def test_one_pending_operation_and_idempotent_same_id_retry(self) -> None:
        self.begin()
        retry = self.journal.begin(
            operation_id=OPERATION_ID, pending_operation_id=OPERATION_ID,
            source_commit=COMMIT_A, source_environment=FINGERPRINT,
            target_commit=COMMIT_B, target_environment="d" * 64,
            release_fingerprint=FINGERPRINT, expected_from="4.7.8", expected_to="4.8.0",
            checkpoint_id="e" * 32, plan_id=PLAN_ID,
            created_at="2026-11-28T00:00:00Z",
        )
        self.assertEqual(retry["operation_id"], OPERATION_ID)
        with self.assertRaises(operator_journal.JournalError):
            self.journal.begin(
                operation_id="f" * 32, pending_operation_id=OPERATION_ID,
                source_commit=COMMIT_A, source_environment=FINGERPRINT,
                target_commit=COMMIT_B, target_environment="d" * 64,
                release_fingerprint=FINGERPRINT, expected_from="4.7.8", expected_to="4.8.0",
                checkpoint_id="e" * 32, plan_id=PLAN_ID,
            )

    def test_pending_installation_id_must_match_journal_operation(self) -> None:
        with self.assertRaises(operator_journal.JournalError):
            self.journal.begin(
                operation_id=OPERATION_ID, pending_operation_id="f" * 32,
                source_commit=COMMIT_A, source_environment=FINGERPRINT,
                target_commit=COMMIT_B, target_environment="d" * 64,
                release_fingerprint=FINGERPRINT, expected_from="4.7.8", expected_to="4.8.0",
                checkpoint_id="e" * 32, plan_id=PLAN_ID,
            )

    def test_source_switch_before_after_never_treats_intent_as_activation(self) -> None:
        self.begin()
        self.journal.phase_before("source_activation")
        self.assertEqual(self.journal.read()["source"]["active_commit"], COMMIT_A)
        self.assertEqual(self.journal.read()["source"]["switch_state"], "PENDING_RECONCILIATION")
        active = self.journal.phase_after("source_activation", observed_active_commit=COMMIT_B)
        self.assertEqual(active["source"]["active_commit"], COMMIT_B)
        self.assertEqual(active["source"]["switch_state"], "ACTIVATED")

    def test_report_reference_is_operation_id_and_publication_is_idempotent(self) -> None:
        self.begin()
        with self.assertRaises(operator_journal.JournalError):
            self.journal.mark_report_published(OPERATION_ID)
        self.journal.phase_before("report_publication")
        self.assertEqual(self.journal.mark_report_published(OPERATION_ID)["report_id"], OPERATION_ID)
        self.assertEqual(self.journal.mark_report_published(OPERATION_ID)["report_published"], True)

    def test_target_reservation_and_transaction_ids_are_fixed_on_retry(self) -> None:
        self.begin()
        state = self.journal.set_target_reservation("f" * 32, "1" * 32)
        self.assertEqual(state["target_reservation_id"], "f" * 32)
        self.assertEqual(state["target_transaction_id"], "1" * 32)
        with self.assertRaises(operator_journal.JournalError):
            self.journal.set_target_reservation("2" * 32, "1" * 32)

    def test_read_only_absent_state_does_not_create_paths(self) -> None:
        absent = operator_journal.OperationJournal(self.root / "absent", self.installation_id)
        self.assertIsNone(absent.read())
        self.assertFalse((self.root / "absent").exists())

    def test_read_only_does_not_repair_state_permissions(self) -> None:
        self.begin()
        self.root.chmod(0o750)
        with self.assertRaises(operator_journal.JournalError):
            self.journal.read()
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o750)
        self.root.chmod(0o700)

    def test_unknown_future_schema_is_read_only_and_preserved(self) -> None:
        self.begin()
        path = self.root / "operation-journal.json"
        future = {"schema_version": 99, "operation_id": OPERATION_ID, "diagnostic": "preserve"}
        path.write_text(json.dumps(future))
        path.chmod(0o600)
        before = path.read_bytes()
        with self.assertRaises(operator_journal.UnsupportedJournalSchema) as caught:
            self.journal.read()
        self.assertEqual(caught.exception.schema_version, 99)
        with self.assertRaises(operator_journal.UnsupportedJournalSchema):
            self.journal.phase_before("audit")
        self.assertEqual(path.read_bytes(), before)

    def test_malformed_json_field_types_raise_sanitized_journal_error(self) -> None:
        self.begin()
        path = self.root / "operation-journal.json"
        malformed = self.journal.read()
        malformed["consent"]["plan_id"] = ["private-diagnostic-material"]
        path.write_text(json.dumps(malformed))
        path.chmod(0o600)
        with self.assertRaises(operator_journal.JournalError) as caught:
            self.journal.read()
        self.assertNotIn("private-diagnostic-material", str(caught.exception))

    def test_corrupt_state_and_symlink_are_refused_without_overwrite(self) -> None:
        self.begin()
        path = self.root / "operation-journal.json"
        path.write_text("{bad json")
        path.chmod(0o600)
        with self.assertRaises(operator_journal.JournalError):
            self.journal.phase_before("audit")
        path.unlink()
        foreign = Path(self.temp.name) / "foreign"
        foreign.write_text("do not touch")
        path.symlink_to(foreign)
        with self.assertRaises(operator_journal.JournalError):
            self.journal.read()
        self.assertEqual(foreign.read_text(), "do not touch")

    def test_atomic_replace_failure_preserves_previous_stage(self) -> None:
        self.begin()
        previous = self.journal.read()
        with patch.object(operator_journal.os, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(operator_journal.JournalError):
                self.journal.phase_before("checkpoint")
        self.assertEqual(self.journal.read(), previous)

    def test_failure_after_atomic_replace_keeps_new_stage_readable(self) -> None:
        self.begin()
        original_fsync = operator_journal.os.fsync
        calls = 0

        def fail_directory_sync(fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("directory sync failure after replace")
            return original_fsync(fd)

        with patch.object(operator_journal.os, "fsync", side_effect=fail_directory_sync):
            with self.assertRaises(operator_journal.JournalError):
                self.journal.phase_before("checkpoint")
        self.assertEqual(self.journal.read()["phase"]["active"], "checkpoint")

    def test_invalid_identity_and_untrusted_path_fields_are_rejected(self) -> None:
        with self.assertRaises(operator_journal.JournalError):
            self.journal.begin(
                operation_id=OPERATION_ID, pending_operation_id=None,
                source_commit="/tmp/attacker", source_environment=FINGERPRINT,
                target_commit=COMMIT_B, target_environment="d" * 64,
                release_fingerprint=FINGERPRINT, expected_from="4.7.8", expected_to="4.8.0",
                checkpoint_id="e" * 32, plan_id=PLAN_ID,
            )

    def test_serialized_concurrent_phase_writes(self) -> None:
        self.begin()
        phases = ("preflight", "checkpoint")

        def transition(index):
            try:
                self.journal.phase_before(phases[index])
                return phases[index]
            except operator_journal.JournalError:
                return "blocked"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(transition, range(2)))
        active = self.journal.read()["phase"]["active"]
        self.assertIn(active, phases)
        self.assertEqual(outcomes.count(active), 1)
        self.journal.phase_after(active)
        self.assertEqual(self.journal.read()["phase"]["last_completed"], active)


if __name__ == "__main__":
    unittest.main()
