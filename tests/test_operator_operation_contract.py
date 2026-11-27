"""Check the proposed operator operation contract examples."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs" / "contracts" / "operator-operation-v1.md"
EXAMPLE_BLOCK = re.compile(r"```json examples\n(.*?)\n```", re.DOTALL)
FULL_COMMIT = re.compile(r"^[0-9a-f]{40}$")
PHASES = {
    "registration",
    "plan",
    "source_preparation",
    "controller_reservation",
    "target_reservation",
    "preflight",
    "checkpoint",
    "coolify_upgrade",
    "host_verification",
    "audit",
    "source_activation",
    "report_publication",
    "complete",
}
NEXT_ACTIONS = {
    "NONE",
    "REVIEW_PLAN",
    "RETRY_VERIFICATION",
    "RECONCILE_AND_RESUME",
    "WAIT_FOR_EXECUTOR",
}


def examples() -> list[dict[str, object]]:
    text = CONTRACT.read_text(encoding="utf-8")
    match = EXAMPLE_BLOCK.search(text)
    if not match:
        raise AssertionError("contract must contain the canonical JSON examples block")
    loaded = json.loads(match.group(1))
    if not isinstance(loaded, list):
        raise AssertionError("contract examples must be a JSON array")
    return loaded


class OperatorOperationContractTests(unittest.TestCase):
    def test_examples_cover_each_stable_outcome_and_exit_code(self) -> None:
        by_id = {example["id"]: example["result"] for example in examples()}

        self.assertEqual(
            set(by_id),
            {"success", "no-op", "blocked", "failed-after-change", "resume-required"},
        )
        self.assertEqual(by_id["success"]["outcome"], "SUCCESS")
        self.assertEqual(by_id["success"]["exit_code"], 0)
        self.assertEqual(by_id["no-op"]["outcome"], "NO_OP")
        self.assertEqual(by_id["no-op"]["exit_code"], 0)
        self.assertEqual(by_id["blocked"]["outcome"], "BLOCKED")
        self.assertEqual(by_id["blocked"]["exit_code"], 2)
        self.assertEqual(by_id["failed-after-change"]["outcome"], "FAILED")
        self.assertEqual(by_id["failed-after-change"]["exit_code"], 1)
        self.assertEqual(by_id["resume-required"]["outcome"], "RESUME_REQUIRED")
        self.assertEqual(by_id["resume-required"]["exit_code"], 3)

    def test_change_state_survives_audit_failure_and_unknown_observation(self) -> None:
        by_id = {example["id"]: example["result"] for example in examples()}

        failed = by_id["failed-after-change"]
        self.assertEqual(failed["changes"]["host"], "APPLIED")
        self.assertIn("audit", failed["checks"]["failed"])
        self.assertEqual(failed["next_action"], "RETRY_VERIFICATION")

        interrupted = by_id["resume-required"]
        self.assertEqual(interrupted["changes"]["host"], "UNKNOWN")
        self.assertEqual(interrupted["runtime"]["observation"], "UNKNOWN")
        self.assertEqual(interrupted["next_action"], "RECONCILE_AND_RESUME")

    def test_blocked_scenario_proves_no_change_was_attempted(self) -> None:
        blocked = next(example["result"] for example in examples() if example["id"] == "blocked")

        self.assertEqual(blocked["changes"]["host"], "NOT_STARTED")
        self.assertEqual(blocked["next_action"], "REVIEW_PLAN")

    def test_source_commits_are_full_and_success_activates_exact_target(self) -> None:
        by_id = {example["id"]: example["result"] for example in examples()}

        for result in by_id.values():
            self.assertRegex(result["source"]["active_commit"], FULL_COMMIT)
            self.assertRegex(result["source"]["target_commit"], FULL_COMMIT)

        success = by_id["success"]
        self.assertEqual(success["source"]["active_commit"], success["source"]["target_commit"])
        self.assertNotEqual(success["source"]["previous_commit"], success["source"]["target_commit"])
        self.assertEqual(success["changes"]["source"], "ACTIVATED")

        failed = by_id["failed-after-change"]
        self.assertNotEqual(failed["source"]["active_commit"], failed["source"]["target_commit"])
        self.assertEqual(failed["changes"]["source"], "STAGED")
        self.assertEqual(failed["changes"]["host"], "APPLIED")

    def test_result_has_deterministic_phase_and_timestamp_fields(self) -> None:
        timestamp = re.compile(r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

        for example in examples():
            result = example["result"]
            self.assertIsNone(result["phase"]["active"])
            self.assertIn(result["phase"]["last_completed"], PHASES)
            if result["outcome"] in {"FAILED", "RESUME_REQUIRED", "BLOCKED"}:
                self.assertIn(result["phase"]["stopped_at"], PHASES)
            else:
                self.assertIsNone(result["phase"]["stopped_at"])
            self.assertRegex(result["created_at"], timestamp)
            self.assertRegex(result["updated_at"], timestamp)
            if result["runtime"]["observation"] == "OBSERVED":
                self.assertRegex(result["runtime"]["observed_at"], timestamp)
            else:
                self.assertIsNone(result["runtime"]["observed_at"])

    def test_contract_defines_commands_storage_and_report_limits(self) -> None:
        text = CONTRACT.read_text(encoding="utf-8")

        for command in (
            "solo-vps status",
            "solo-vps logs",
            "solo-vps update --plan",
            "solo-vps update",
            "solo-vps update --resume",
            "--approve-plan <PLAN-ID>",
        ):
            with self.subTest(command=command):
                self.assertIn(command, text)
        for policy in ("0700", "0600", "256 KiB", "20", "90 days", "five minutes"):
            with self.subTest(policy=policy):
                self.assertIn(policy, text)

        results = [example["result"] for example in examples()]
        for result in results:
            self.assertNotIn("change_state", result)
            self.assertNotIn("pending_operation_id", result)
            self.assertNotIn("installation_identity", result)
            self.assertNotIn("reservation_owner", result)
            self.assertIn(result["next_action"], NEXT_ACTIONS)

        self.assertNotIn("expired", text.lower())
        self.assertIn("timestamps are excluded", text.lower())
        self.assertIn("re-observe", text)
        self.assertIn("private recovery journal", text)
        self.assertIn("bounded public result projection", text)
        self.assertIn("under explicitly trusted controller or target state roots", text)

    def test_installation_authority_and_remote_reservation_are_explicit(self) -> None:
        adr = (ROOT / "docs" / "adr" / "0008-installation-identity-serialization-and-resume.md").read_text(
            encoding="utf-8"
        )

        for requirement in (
            "official GitHub repository",
            "published stable tag",
            "full commit ID",
            "root-owned",
            "Ansible",
            "pending_operation_id",
            "fails closed",
            "same operation owner",
            "operation-scoped supervisor, cgroup, or equivalent process-membership mechanism",
            "accounts for every target-side mutation task",
            "scope liveness cannot be established",
            "blocking design and validation condition for CLI-11",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, adr)

        result_adr = (ROOT / "docs" / "adr" / "0009-versioned-operation-result.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("private journal may contain opaque references", result_adr)
        self.assertIn("Do not expose those references", result_adr)


if __name__ == "__main__":
    unittest.main()
