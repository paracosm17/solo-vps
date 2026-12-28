"""Exercise next against the canonical v1 examples as well as conflicting evidence."""

from copy import deepcopy
from datetime import datetime, timezone
import unittest

from scripts.operator_next import next_response, next_text
from scripts.operator_queries import history_response, response, status_response
from scripts.operator_update import confirmed_plan_result
from tests.test_operator_operation_contract import examples
from tests.test_operator_update import V028_PLAN_MANIFEST, matching_release_fixture


class NextTests(unittest.TestCase):
    def setUp(self):
        self.entries = {item["result"]["outcome"]: item["result"] for item in examples()}
        manifest, self.release, _, observation = matching_release_fixture(V028_PLAN_MANIFEST)
        self.current = status_response(
            self.release, manifest, observation, None, now=datetime(2026, 11, 27, 11, 1, tzinfo=timezone.utc)
        )
        self.assertEqual(self.current["reason_code"], "OK")

    def decide(self, entry):
        current = deepcopy(self.current)
        current["source"]["commit"] = entry["source"]["active_commit"]
        doc = next_response(current, history_response(("PRIVATE-MARKER", entry)))
        self.assertFalse(doc["executable"])
        self.assertEqual(doc["exit_code"], 0 if doc["request_ok"] else 2)
        self.assertNotIn("PRIVATE-MARKER", next_text(doc))
        return doc

    def test_v1_examples_with_a_fresh_matching_host(self):
        for outcome, reason, action in (
            ("SUCCESS", "OK", "NONE"), ("NO_OP", "OK", "NONE"),
            ("FAILED", "AUDIT_FAILED", "RETRY_VERIFICATION"),
            ("BLOCKED", "PREVIOUS_BLOCKED", "REVIEW_PLAN"),
            ("RESUME_REQUIRED", "OPERATION_UNRESOLVED", "REVIEW_OPERATION"),
        ):
            with self.subTest(outcome=outcome):
                doc = self.decide(self.entries[outcome])
                self.assertEqual((doc["reason_code"], doc["next_action"]), (reason, action))
                self.assertEqual(doc["request_ok"], reason == "OK")
                self.assertEqual(doc["previous"]["outcome"], outcome)
                self.assertEqual(doc["current"]["reason_code"], "OK")
                self.assertFalse(doc["current"]["audit_checked"])

    def test_actual_plan_results(self):
        plan = dict(active_commit="a" * 40, target_commit="a" * 40, from_version="4.7.8", to_version="4.7.8")
        for action, expected in (("NO_OP", "OK"), ("UPDATE", "PREVIOUS_BLOCKED")):
            result = confirmed_plan_result(dict(plan, action=action), self.current["observed_at"])
            self.assertEqual(self.decide(result)["reason_code"], expected)

    def test_cannot_retry_an_unclear_failure(self):
        for group, field, value in (
            ("checks", "passed", ["audit", "coolify", "host"]), ("checks", "failed", ["host", "audit"]),
            ("checks", "skipped", ["host"]), ("changes", "host", "NONE"), ("changes", "source", "ACTIVATED"),
            ("runtime", "observed_coolify", "4.7.7"), ("phase", "stopped_at", "checkpoint"),
            ("source", "target_commit", None), ("phase", "last_completed", "coolify_upgrade"),
        ):
            with self.subTest(field=field):
                result = deepcopy(self.entries["FAILED"])
                result[group][field] = value
                self.assertEqual(self.decide(result)["next_action"], "REVIEW_REPORT")
        self.assertEqual(next_response(self.current, history_response(("", self.entries["FAILED"])))["reason_code"],
                         "REPORT_UNCLEAR")

    def test_only_the_exact_initial_registration_can_cross_a_commit_boundary(self):
        from scripts.operation_record import registration_result
        reg = dict(registration_operation_id="e" * 32, registration_reported=True, ssh_host_pin={"key": "pinned"},
                   registered_at="2026-10-12T01:02:03Z", release=self.release)
        initial = registration_result("f" * 40, self.release["coolify_version"],
                                      reg["registration_operation_id"], reg["registered_at"])
        initial["source"]["previous_commit"] = None
        self.assertNotEqual(initial["source"]["active_commit"], self.current["source"]["commit"])

        def reason(report, record=reg, status=self.current):
            return next_response(status, history_response(("test", report)), registration=record)["reason_code"]

        self.assertEqual(reason(initial), "OK")
        self.assertEqual(reason(initial, dict(reg, ssh_host_pin=None)), "REPORT_UNCLEAR")
        self.assertEqual(reason(initial, status=dict(self.current, reason_code="STALE_OBSERVATION")), "STALE_OBSERVATION")
        for group, key, value in (
            ("source", "previous_commit", "a" * 40), ("source", "target_commit", "b" * 40),
            ("runtime", "expected_coolify", "4.0.0"), ("runtime", "observed_coolify", "4.7.8"),
            ("checks", "skipped", []), ("changes", "host", "APPLIED"),
        ):
            with self.subTest(key=key):
                changed = deepcopy(initial)
                changed[group][key] = value
                self.assertEqual(reason(changed), "REPORT_UNCLEAR")
        self.assertEqual(reason(dict(initial, execution_state="RUNNING")), "OPERATION_UNRESOLVED")
        completed = deepcopy(self.entries["SUCCESS"])
        completed["source"].update(active_commit="f" * 40, target_commit="f" * 40)
        self.assertEqual(reason(completed), "REPORT_UNCLEAR")

    def test_unresolved_execution_even_if_result_claims_success(self):
        for override in ({"execution_state": "UNKNOWN"}, {"execution_state": "RUNNING"},
                         {"next_action": "WAIT_FOR_EXECUTOR"}, {"next_action": "RECONCILE_AND_RESUME"}):
            self.assertEqual(self.decide(self.entries["SUCCESS"] | override)["next_action"], "REVIEW_OPERATION")
        for group, key, value in (("changes", "host", "UNKNOWN"), ("phase", "active", "audit")):
            result = deepcopy(self.entries["SUCCESS"])
            result[group][key] = value
            self.assertEqual(self.decide(result)["next_action"], "REVIEW_OPERATION")
        self.entries["SUCCESS"]["checks"]["failed"] = ["audit"]
        self.assertEqual(self.decide(self.entries["SUCCESS"])["next_action"], "REVIEW_REPORT")

    def test_present_blockers_win_over_earlier_reports(self):
        for code in ("OBSERVATION_UNAVAILABLE", "STALE_OBSERVATION", "CHECKS_INCOMPLETE", "RELEASE_UNVERIFIED",
                     "VERSION_DRIFT", "PENDING_OPERATION", "TARGET_ACTIVE", "RESERVATION_UNKNOWN"):
            self.current.update(response("status", code))
            for outcome in ("FAILED", "SUCCESS", "RESUME_REQUIRED"):
                expected = code
                if outcome == "RESUME_REQUIRED" and code not in ("TARGET_ACTIVE", "PENDING_OPERATION", "RESERVATION_UNKNOWN"):
                    expected = "OPERATION_UNRESOLVED"
                self.assertEqual(self.decide(self.entries[outcome])["reason_code"], expected)
            invalid = next_response(self.current, response("logs", "REPORT_INVALID"))
            self.assertEqual(invalid["reason_code"], code)
            self.assertEqual(invalid["previous"]["kind"], "REPORT_INVALID")

    def test_warning_is_visible_even_with_no_history(self):
        self.current["warnings"] = ["private"]
        doc = next_response(self.current, history_response(None))
        self.assertEqual(doc["next_action"], "REVIEW_STATUS")
        self.assertNotIn("private", str(doc))
        self.assertEqual(doc["previous"]["kind"], "NO_REPORT")
