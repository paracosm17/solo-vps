"""Exercise the durable reservation and detached proxy executor without a live host."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

from tests.test_operator_executor import BOOT, INVOCATION, FakeSystemd, probe, stopped_snapshot


UTILS = Path(__file__).resolve().parents[1] / "ansible" / "module_utils"


def load_util(name):
    qualified = "ansible.module_utils." + name
    spec = importlib.util.spec_from_file_location(qualified, UTILS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_util("solo_vps_guard")
with patch.dict(sys.modules, {
    "ansible.module_utils.solo_vps_probe": probe,
    "ansible.module_utils.solo_vps_guard": guard,
}):
    lifecycle = load_util("solo_vps_proxy_operation")


INSTALLATION = "installation-fixture"
OPERATION = "operation-fixture"
NEXT = "next-operation-fixture"
CHECKPOINT = "/var/lib/solo-vps/checkpoints/proxy-fixture"
REQUEST = {
    "mode": "upgrade", "admin_user": "operator", "checkpoint": None, "interrupt": False,
    "manifest_sha256": "sha256:" + "0" * 64,
}


class FakeProxySystemd(FakeSystemd):
    def start(self, unit, worker_path, generation, worker_sha256):
        self.unit = unit
        self.worker_path = worker_path
        self.worker_sha256 = worker_sha256
        return super().start(unit, worker_path, generation)


class ProxyOperationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "solo-vps"
        self.reservation = self.root / "operation-guard" / "reservation.json"
        self.system = FakeProxySystemd()
        self.executor = lifecycle.ProxyOperation(self.root, self.system, owner_uid=os.geteuid())

    def action(self, action, *, installation=INSTALLATION, operation=OPERATION, generation=1, request=None,
               predecessor=None, worker=b"test bundle"):
        worker = worker if action in {"submit", "handoff"} else None
        if action == "submit" and request is None:
            request = REQUEST
        if predecessor is None:
            return self.executor.handle(action, installation, operation, generation, request=request, worker_source=worker)
        return self.executor.handle(action, installation, operation, generation, request=request, worker_source=worker,
                                    predecessor=predecessor)

    def handoff(self, *, request=None, predecessor=None, **kwargs):
        kwargs = {"operation": NEXT, "generation": 2, **kwargs}
        if request is None:
            request = {**REQUEST, "mode": "resume", "checkpoint": CHECKPOINT}
        if predecessor is None:
            predecessor = {"installation_id": INSTALLATION, "operation_id": OPERATION, "generation": 1,
                           "request": REQUEST}
        return self.action("handoff", request=request, predecessor=predecessor, **kwargs)

    def read_reservation(self):
        return json.loads(self.reservation.read_text(encoding="ascii"))

    def complete_worker(self):
        def complete(context):
            return lifecycle.completion_receipt(context, "complete", {
                "changed": False, "version": "3.5.0", "checkpoint": None,
            })

        self.assertTrue(self.executor.run_worker(1, complete))
        self.system.snapshot = stopped_snapshot(self.system.unit)

    def interrupt_worker(self):
        self.assertEqual(self.action("submit")["state"], "pending")
        self.assertTrue(self.executor.run_worker(1, lambda context: lifecycle.completion_receipt(
            context, "checkpoint-interrupted", {"checkpoint": CHECKPOINT},
        )))
        self.system.snapshot = stopped_snapshot(self.system.unit)

    def replace_record(self, record):
        self.reservation.write_bytes(guard.encode_json(record))

    def submit_v1(self):
        reserve = lifecycle._reservation

        def v1(*args, **kwargs):
            return reserve(*args, **{**kwargs, "schema_version": 1})

        with patch.object(lifecycle, "_reservation", side_effect=v1):
            self.assertEqual(self.action("submit")["state"], "pending")

    def v1_record(self):
        return {k: v for k, v in self.read_reservation().items() if k in {
            "schema_version", "state", "installation_id", "operation_id", "scope_id", "generation",
        }} | {"schema_version": 1}

    def test_new_proxy_reservation_uses_typed_v2_and_bound_release(self):
        self.assertEqual(self.action("submit")["state"], "pending")
        record = self.read_reservation()
        self.assertEqual(record["schema_version"], 2)
        self.assertEqual(record["operation_kind"], "proxy")
        self.assertEqual(record["request_sha256"], lifecycle.sha256(guard.encode_json(REQUEST)))
        self.assertNotIn("release_proof_sha256", record)
        self.complete_worker()
        self.assertEqual(self.action("release")["state"], "released")
        released = self.read_reservation()
        token = json.loads(self.system.worker_path.with_name(lifecycle.TOKEN).read_text())
        self.assertEqual(released, {**record, "state": "released",
                                    "release_proof_sha256": lifecycle.sha256(guard.encode_json(token))})
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "released")
        with guard.preflight_reservation(self.reservation, os.geteuid()):
            self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "active")
        before = self.snapshot()
        self.assertEqual(self.action("release")["state"], "released")
        self.assertEqual(self.snapshot(), before)

    def test_unrecognized_released_v1_cannot_admit_or_stage(self):
        self.action("submit")
        self.complete_worker()
        self.action("release")
        record = {**self.v1_record(), "scope_id": "unknown-platform-fixture"}
        self.replace_record(record)
        before = self.snapshot()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
        with self.assertRaises(guard.GuardError):
            with guard.preflight_reservation(self.reservation, os.geteuid()):
                self.fail("unverified predecessor admitted")
        self.assertEqual(self.snapshot(), before)

    def test_only_verified_released_v1_can_advance_to_v2(self):
        self.submit_v1()
        self.complete_worker()
        self.action("release")
        previous = self.system.worker_path.with_name(lifecycle.TOKEN)
        proof = previous.read_bytes()
        before = self.snapshot()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "released")
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["next_generation"], 2)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "pending")
        self.assertEqual(self.read_reservation()["schema_version"], 2)
        self.assertEqual(self.read_reservation()["generation"], 2)
        self.assertEqual(previous.read_bytes(), proof)

    def test_v1_active_exact_reattach_and_release_does_not_rewrite_schema(self):
        self.submit_v1()
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "blocked")
        self.complete_worker()
        self.assertEqual(self.action("release")["state"], "released")
        self.assertEqual(self.read_reservation()["schema_version"], 1)
        self.assertNotIn("release_proof_sha256", self.read_reservation())
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "pending")
        self.assertEqual(self.read_reservation()["schema_version"], 2)

    def test_v2_released_digest_and_token_must_match_on_every_reader(self):
        self.action("submit")
        self.complete_worker()
        self.action("release")
        record = self.read_reservation()
        path = self.system.worker_path.with_name(lifecycle.TOKEN)
        valid = path.read_bytes()
        for malformed in (
            {**record, "release_proof_sha256": "sha256:" + "b" * 64},
            {**record, "request_sha256": "sha256:" + "c" * 64},
            {**record, "operation_kind": "unreviewed"},
            {**record, "operation_kind": "platform", "scope_id": "solo-vps-platform-" + "a" * 64 + ".service"},
            {k: v for k, v in record.items() if k != "release_proof_sha256"},
        ):
            with self.subTest(record=malformed):
                self.replace_record(malformed)
                before = self.snapshot()
                self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
                self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "unknown")
                self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
                self.assertEqual(self.snapshot(), before)
        self.replace_record(record)
        path.unlink()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        self.assertEqual(self.action("observe")["state"], "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
        path.write_bytes(valid)
        path.chmod(0o600)
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "released")

    def test_typed_platform_active_blocks_proxy_and_cannot_be_released(self):
        self.action("submit")
        record = {**self.read_reservation(), "schema_version": 2, "operation_kind": "platform",
                  "scope_id": "solo-vps-platform-" + "a" * 64 + ".service",
                  "request_sha256": "sha256:" + "b" * 64}
        self.replace_record(record)
        before = self.snapshot()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "active")
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "blocked")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "blocked")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertFalse(self.executor.run_worker(1, lambda _: self.fail("platform scope entered proxy worker")))
        self.assertEqual(self.snapshot(), before)

    def test_v2_token_cannot_be_downgraded_to_a_released_v1(self):
        self.action("submit")
        self.complete_worker()
        self.action("release")
        self.replace_record(self.v1_record())
        before = self.snapshot()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
        self.assertEqual(self.snapshot(), before)

    def test_successor_binds_exact_released_predecessor(self):
        self.action("submit")
        self.complete_worker()
        self.action("release")
        old_record = self.read_reservation()
        old_token = json.loads(self.system.worker_path.with_name(lifecycle.TOKEN).read_text())
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "pending")
        successor = self.read_reservation()
        token = json.loads(self.system.worker_path.with_name(lifecycle.TOKEN).read_text())
        expected = lifecycle.sha256(guard.encode_json({"reservation": old_record, "token": old_token}))
        self.assertEqual(successor["predecessor_sha256"], expected)
        self.assertEqual(token["predecessor_sha256"], expected)
        self.assertEqual(token["reservation_schema"], 2)
        self.assertNotEqual(successor["scope_id"], old_record["scope_id"])
        self.replace_record({**successor, "predecessor_sha256": "sha256:" + "a" * 64})
        before = self.snapshot()
        self.assertEqual(self.action("observe", operation=NEXT, generation=2)["state"], "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "blocked")
        self.assertFalse(self.executor.run_worker(2, lambda _: self.fail("unbound predecessor ran")))
        self.assertEqual(self.snapshot(), before)

    def test_known_v1_checkpoint_handoff_retains_schema_until_release(self):
        self.submit_v1()
        self.assertTrue(self.executor.run_worker(1, lambda ctx: lifecycle.completion_receipt(
            ctx, "checkpoint-interrupted", {"checkpoint": CHECKPOINT},
        )))
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.handoff()["state"], "pending")
        self.assertEqual(self.read_reservation()["schema_version"], 1)
        self.assertTrue(self.executor.run_worker(2, lambda ctx: lifecycle.completion_receipt(
            ctx, "complete", {"changed": True, "version": "3.5.0", "checkpoint": CHECKPOINT},
        )))
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.action("release", operation=NEXT, generation=2)["state"], "released")
        self.assertEqual(self.read_reservation()["schema_version"], 1)
        self.assertEqual(self.action("submit", operation="third-fixture", generation=3)["state"], "pending")
        self.assertEqual(self.read_reservation()["schema_version"], 2)

    def test_released_certificate_cannot_cover_checkpoint_interruption(self):
        self.interrupt_worker()
        path = self.system.worker_path.with_name(lifecycle.TOKEN)
        token = json.loads(path.read_text())
        token["phase"] = "release-verified"
        path.write_bytes(guard.encode_json(token))
        self.replace_record({
            **self.read_reservation(), "state": "released",
            "release_proof_sha256": lifecycle.sha256(guard.encode_json(token)),
        })
        before = self.snapshot()
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
        self.assertEqual(self.snapshot(), before)

    def test_released_proof_missing_directory_or_unsafe_token_fails_closed(self):
        self.submit_v1()
        self.complete_worker()
        self.action("release")
        token = self.system.worker_path.with_name(lifecycle.TOKEN)
        valid = token.read_bytes()
        token.chmod(0o644)
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        token.chmod(0o600)
        token.unlink()
        token.symlink_to("missing-token")
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        token.unlink()
        token.write_bytes(valid)
        token.chmod(0o600)
        scope = token.parent
        scope.rename(scope.with_name("absent-scope-fixture"))
        self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "unknown")
        with self.assertRaises(guard.GuardError):
            with guard.preflight_reservation(self.reservation, os.geteuid()):
                self.fail("missing scope admitted")
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)["state"], "unknown")

    def test_status_and_validation_perform_no_first_use_writes(self):
        self.assertEqual(self.action("observe")["state"], "empty")
        self.assertEqual(self.action("release")["state"], "blocked")
        for request in (
            {**REQUEST, "mode": "preflight"},
            {**REQUEST, "admin_user": "../path"},
            {**REQUEST, "checkpoint": "/tmp/proxy-checkpoint"},
            {**REQUEST, "interrupt": "false"},
            {**REQUEST, "command": "unexpected"},
        ):
            with self.subTest(request=request):
                self.assertEqual(self.action("submit", request=request)["state"], "blocked")
        self.assertEqual(self.action("submit", generation=True)["state"], "blocked")
        self.assertFalse(self.root.exists())

    def test_reserves_through_the_actual_shared_guard_before_staging(self):
        held = Event()
        done = Event()
        start = self.system.start

        def verify_reserved(unit, worker, generation, digest):
            self.assertTrue(worker.is_file())
            self.assertEqual(lifecycle.sha256(worker.read_bytes()), digest)
            self.assertEqual(self.read_reservation(), {
                "schema_version": 2, "state": "active", "installation_id": INSTALLATION,
                "operation_id": OPERATION, "scope_id": unit, "generation": generation,
                "operation_kind": "proxy", "request_sha256": lifecycle.sha256(guard.encode_json(REQUEST)),
                "predecessor_sha256": None,
            })
            self.assertEqual(guard.read_state(self.reservation, os.geteuid()), "active")
            with self.assertRaises(guard.GuardBusy):
                with guard.preflight_reservation(self.reservation, os.geteuid()):
                    self.fail("preflight entered the running proxy reservation")
            held.set()
            self.assertTrue(done.wait(5))
            return start(unit, worker, generation, digest)

        with guard.preflight_reservation(self.reservation, os.geteuid()):
            self.assertEqual(self.action("submit")["state"], "blocked")
        self.assertFalse(self.reservation.exists())
        with patch.object(self.system, "start", side_effect=verify_reserved), ThreadPoolExecutor() as pool:
            first = pool.submit(self.action, "submit")
            try:
                self.assertTrue(held.wait(5))
                self.assertEqual(self.action("submit", operation=NEXT), {
                    "state": "unadmitted", "execution_state": "stopped", "changed": False, "generation": 1,
                })
                self.assertEqual(self.action("submit", installation="different")["state"], "blocked")
            finally:
                done.set()
            self.assertEqual(first.result(timeout=5)["state"], "pending")
        self.assertEqual(self.system.starts, 1)

    def test_lost_dispatch_ack_requires_exact_reattach_and_never_redispatches(self):
        self.system.accepted = False
        self.assertEqual(self.action("submit")["state"], "unknown")
        before = self.snapshot()
        self.assertEqual(self.action("submit")["state"], "unknown")
        self.assertEqual(self.action("submit", request={**REQUEST, "mode": "resume"})["state"], "blocked")
        self.assertEqual(self.action("submit", generation=2)["state"], "blocked")
        self.assertEqual(self.action("observe", operation=NEXT)["state"], "blocked")
        self.assertEqual(self.action("observe", request={**REQUEST, "admin_user": "other"})["state"], "blocked")
        self.assertEqual(self.action("release", request={**REQUEST, "mode": "resume"})["state"], "blocked")
        self.assertEqual(self.action("observe")["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.system.starts, 1)
        self.assertEqual(self.read_reservation()["state"], "active")

    def test_only_exact_submit_can_finish_staging_after_interruption(self):
        with patch.object(self.executor, "_stage", side_effect=OSError):
            result = self.action("submit")
        self.assertEqual(result["state"], "unknown")
        self.assertTrue(result["changed"])
        self.assertEqual(self.read_reservation()["state"], "active")
        before = self.snapshot()
        self.assertEqual(self.action("observe")["state"], "unknown")
        self.assertEqual(self.action("submit", request={**REQUEST, "admin_user": "other"})["state"], "blocked")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.action("submit")["state"], "pending")
        self.assertEqual(self.system.starts, 1)

    def test_crash_after_persisting_dispatch_intent_never_causes_second_start(self):
        with patch.object(self.system, "start", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.action("submit")
        before = self.snapshot()
        self.assertEqual(self.action("submit")["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.system.starts, 0)
        self.assertEqual(self.snapshot(), before)

    def test_release_requires_exact_terminal_and_positive_invocation_evidence(self):
        self.action("submit")
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.action("release")["state"], "blocked")
        self.complete_worker()
        self.assertFalse(self.executor.run_worker(1, lambda _: self.fail("replayed worker")))
        self.system.populated = True
        self.assertEqual(self.action("observe")["execution_state"], "running")
        self.assertEqual(self.action("release")["state"], "blocked")
        for snapshot in (
            None,
            {**stopped_snapshot(self.system.unit), "InvocationID": "f" * 32},
            {**stopped_snapshot(self.system.unit), "Job": "42"},
            {**stopped_snapshot(self.system.unit), "Result": "exit-code"},
        ):
            self.system.populated = False
            self.system.snapshot = snapshot
            self.assertEqual(self.action("release")["state"], "blocked")
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.system.boot = "fedcba98-fedc-ba98-fedc-ba9876543210"
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.boot = BOOT
        self.assertEqual(self.action("release", generation=2)["state"], "blocked")
        self.assertEqual(self.action("release", operation=NEXT)["state"], "blocked")
        self.assertEqual(self.action("release")["state"], "released")
        self.assertEqual(self.read_reservation()["state"], "released")
        self.system.snapshot = None
        self.assertEqual(self.action("observe")["state"], "released")
        self.assertFalse(self.action("release")["changed"])
        self.assertEqual(self.system.stops, 1)

    def test_worker_must_prove_scope_membership_before_calling_adapter(self):
        self.action("submit")
        previous_group = self.system.worker_group
        self.system.worker_group = "/system.slice/stranger.service"
        self.assertFalse(self.executor.run_worker(1, lambda _: self.fail("unowned worker")))
        self.system.worker_group = previous_group
        self.system.worker_invocation = "0" * 32
        self.assertFalse(self.executor.run_worker(1, lambda _: self.fail("invalid invocation")))
        self.system.worker_invocation = INVOCATION
        self.assertFalse(self.executor.run_worker(2, lambda _: self.fail("wrong generation")))
        self.complete_worker()

    def test_worker_errors_and_unbound_completion_never_release_the_reservation(self):
        self.action("submit")
        self.assertFalse(self.executor.run_worker(1, lambda _: {"state": "verified", "changed": False}))
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.read_reservation()["state"], "active")

    def test_failed_before_dispatch_releases_only_after_stopping(self):
        self.action("submit")
        self.assertTrue(self.executor.run_worker(1, lambda context: lifecycle.completion_receipt(
            context, "failed-before-dispatch", {"reason": "pre-mutation-check-failed"},
        )))
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.snapshot = stopped_snapshot(self.system.unit)
        result = self.action("release")
        self.assertEqual(result["state"], "released")
        self.assertEqual(result["outcome"], "failed-before-dispatch")

    def test_stopped_checkpoint_remains_reserved_for_reconciliation(self):
        self.interrupt_worker()
        self.assertEqual(self.action("observe")["state"], "checkpoint-interrupted")
        self.assertEqual(self.action("release")["state"], "checkpoint-interrupted")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "blocked")
        self.assertEqual(self.read_reservation()["state"], "active")
        self.assertEqual(self.system.stops, 0)

    def test_only_exact_stopped_checkpoint_authorizes_successor(self):
        self.interrupt_worker()
        old = self.read_reservation()
        before = self.snapshot()
        previous = {"installation_id": INSTALLATION, "operation_id": OPERATION, "generation": 1, "request": REQUEST}
        request = {**REQUEST, "mode": "resume", "checkpoint": CHECKPOINT}
        for options in (
            {"installation": "different"}, {"operation": OPERATION}, {"generation": 3},
            {"generation": None}, {"predecessor": {**previous, "generation": True}},
            {"predecessor": {**previous, "operation_id": "different"}},
            {"predecessor": {**previous, "request": {**REQUEST, "mode": "resume"}}},
            {"request": {**request, "checkpoint": "/var/lib/solo-vps/checkpoints/proxy-stranger"}},
            {"request": {**request, "mode": "upgrade", "checkpoint": None}},
            {"request": {**request, "admin_user": "different"}},
            {"request": {**request, "manifest_sha256": "sha256:" + "a" * 64}},
            {"request": {**request, "checkpoint": None}},
        ):
            with self.subTest(options=options):
                self.assertEqual(self.handoff(**options)["state"], "blocked")
                self.assertEqual(self.snapshot(), before)
        stopped = self.system.snapshot
        for snapshot, populated in ((None, False), (stopped, True), ({**stopped, "InvocationID": "f" * 32}, False)):
            with self.subTest(snapshot=snapshot, populated=populated):
                self.system.snapshot, self.system.populated = snapshot, populated
                self.assertEqual(self.handoff()["state"], "blocked")
                self.assertEqual(self.snapshot(), before)
        self.system.snapshot, self.system.populated = stopped, False
        start = self.system.start

        prior_token = json.loads(self.system.worker_path.with_name(lifecycle.TOKEN).read_text())

        def confirm_reservation(unit, worker, generation, digest):
            self.assertEqual(self.read_reservation(), {
                **old, "operation_id": NEXT, "generation": 2, "scope_id": unit,
                "predecessor_sha256": lifecycle.sha256(guard.encode_json(prior_token)),
                "request_sha256": lifecycle.sha256(guard.encode_json(request)),
            })
            self.assertNotEqual(unit, old["scope_id"])
            with self.assertRaises(guard.GuardBusy):
                with guard.preflight_reservation(self.reservation, os.geteuid()):
                    self.fail("handoff dropped the shared reservation")
            return start(unit, worker, generation, digest)

        with patch.object(self.system, "start", side_effect=confirm_reservation):
            self.assertEqual(self.handoff()["state"], "pending")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.handoff()["state"], "unknown")
        self.assertEqual(self.handoff(operation="different")["state"], "blocked")
        self.assertEqual(self.handoff(worker=b"different")["state"], "blocked")
        self.assertEqual(self.system.starts, 2)
        self.assertEqual(self.system.stops, 0)
        self.assertTrue(self.executor.run_worker(2, lambda context: lifecycle.completion_receipt(
            context, "complete", {"changed": True, "version": "3.5.0", "checkpoint": CHECKPOINT},
        )))
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.action("release", operation=NEXT, generation=2)["state"], "released")

    def test_unpublished_handoff_stays_reserved_for_its_one_successor(self):
        self.interrupt_worker()
        old = self.read_reservation()
        original = self.executor._write_json

        def write_json(directory, name, record):
            if name == lifecycle.RECORD:
                raise OSError("interrupted before successor publication")
            return original(directory, name, record)

        with patch.object(self.executor, "_write_json", side_effect=write_json):
            self.assertEqual(self.handoff()["state"], "unknown")
        self.assertEqual(self.read_reservation(), old)
        self.assertEqual(self.action("release")["state"], "checkpoint-interrupted")
        before = self.snapshot()
        self.assertEqual(self.handoff(operation="different")["state"], "blocked")
        self.assertEqual(self.handoff(worker=b"different")["state"], "blocked")
        self.system.populated = True
        self.assertEqual(self.handoff()["state"], "blocked")
        self.assertEqual(self.snapshot(), before)
        self.system.populated = False
        self.assertEqual(self.handoff()["state"], "pending")
        self.assertEqual(self.system.starts, 2)

    def test_published_handoff_requires_exact_handoff_to_finish_staging(self):
        self.interrupt_worker()
        rollback = {**REQUEST, "mode": "rollback", "checkpoint": CHECKPOINT}
        original = self.executor._write_json

        def write_json(directory, name, record):
            original(directory, name, record)
            if name == lifecycle.RECORD:
                raise OSError("uncertain successor publication")

        with patch.object(self.executor, "_write_json", side_effect=write_json):
            self.assertEqual(self.handoff(request=rollback)["state"], "unknown")
        self.assertEqual(self.read_reservation()["operation_id"], NEXT)
        self.system.snapshot = None
        before = self.snapshot()
        self.assertEqual(self.action("submit", operation=NEXT, generation=2, request=rollback)["state"], "blocked")
        self.assertEqual(self.action("release", operation=NEXT, generation=2)["state"], "blocked")
        self.assertEqual(self.handoff()["state"], "blocked")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.handoff(request=rollback)["state"], "pending")
        self.assertEqual(self.system.starts, 2)

    def test_missing_successor_token_holds_the_shared_reservation(self):
        self.interrupt_worker()
        request = {**REQUEST, "mode": "resume", "checkpoint": CHECKPOINT}
        with patch.object(self.executor, "_stage", side_effect=OSError):
            self.assertEqual(self.handoff(request=request)["state"], "unknown")
        scope = lifecycle._scope_directory(INSTALLATION, NEXT)
        (self.reservation.parent / scope / lifecycle.TOKEN).unlink()
        self.assertEqual(self.action("submit", operation=NEXT, generation=2, request=request)["state"], "blocked")
        self.assertEqual(self.handoff(request=request)["state"], "unknown")
        self.assertEqual(self.read_reservation()["state"], "active")
        self.assertEqual(self.system.starts, 1)

    def test_successor_pre_mutation_failure_cannot_release_the_unresolved_checkpoint(self):
        self.interrupt_worker()
        self.assertEqual(self.handoff()["state"], "pending")
        self.assertFalse(self.executor.run_worker(2, lambda context: lifecycle.completion_receipt(
            context, "failed-before-dispatch", {"reason": "pre-mutation-check-failed"},
        )))
        self.system.snapshot = stopped_snapshot(self.system.unit)
        self.assertEqual(self.action("release", operation=NEXT, generation=2)["state"], "blocked")
        self.assertEqual(self.read_reservation()["state"], "active")

    def test_interrupted_handoff_dispatch_never_starts_again(self):
        self.interrupt_worker()
        with patch.object(self.system, "start", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.handoff()
        self.assertEqual(self.read_reservation()["operation_id"], NEXT)
        before = self.snapshot()
        self.assertEqual(self.handoff()["state"], "unknown")
        self.assertEqual(self.action("release", operation=NEXT, generation=2)["state"], "blocked")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.system.starts, 1)

    def test_next_generation_must_be_same_installation_and_new_operation(self):
        first = self.action("submit", generation=None)
        self.assertEqual(first["generation"], 1)
        self.complete_worker()
        self.action("release")
        self.assertEqual(self.action("submit", operation=NEXT, installation="other", generation=None)["state"], "blocked")
        self.assertEqual(self.action("submit", operation=NEXT, generation=3)["state"], "blocked")
        self.assertEqual(self.action("submit", operation=NEXT, generation=None)["generation"], 2)
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.read_reservation()["operation_id"], NEXT)

    def test_common_record_alone_cannot_claim_release_of_a_proxy_scope(self):
        self.action("submit")
        self.reservation.write_bytes(guard.encode_json({**self.read_reservation(), "state": "released"}))
        self.assertEqual(self.action("observe")["state"], "unknown")
        self.assertEqual(self.action("submit", operation=NEXT, generation=2)["state"], "unknown")
        self.assertEqual(self.system.starts, 1)

    def test_uncertain_release_write_does_not_drop_the_guard_or_stop_the_unit(self):
        self.action("submit")
        self.complete_worker()
        original = self.executor._write_json

        def write_json(directory, name, record):
            if name == lifecycle.RECORD:
                raise OSError("interrupted reservation publication")
            return original(directory, name, record)

        with patch.object(self.executor, "_write_json", side_effect=write_json):
            result = self.action("release")
        self.assertEqual(result["state"], "unknown")
        self.assertTrue(result["changed"])
        self.assertEqual(self.system.stops, 0)
        self.assertEqual(self.read_reservation()["state"], "active")
        self.system.populated = True
        self.assertFalse(self.action("release")["changed"])
        self.system.populated = False
        self.assertEqual(self.action("release")["state"], "released")

    def test_unsafe_bookkeeping_and_changed_scope_never_authorize_mutation(self):
        self.action("submit")
        self.system.worker_path.write_bytes(b"wrong archive")
        self.assertFalse(self.executor.run_worker(1, lambda _: self.fail("archive mismatch")))
        token = self.system.worker_path.with_name(lifecycle.TOKEN)
        token.chmod(0o644)
        self.assertEqual(self.action("observe")["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "unknown")
        self.assertEqual(self.read_reservation()["state"], "active")

    def test_zipapp_has_fixed_entry_and_deterministic_payload(self):
        fixture = b"def run(context):\n    return None\n"
        manifest = b"fixture manifest"
        archive = lifecycle.worker_archive(adapter=fixture, resources={"manifest": manifest})
        self.assertEqual(archive, lifecycle.worker_archive(adapter=fixture, resources={"manifest": manifest}))
        with self.assertRaises(lifecycle.ProxyError):
            lifecycle.worker_archive(adapter=fixture, resources={"../../unexpected": b"value"})
        self.action("submit")
        self.system.worker_path.write_bytes(archive)
        with zipfile.ZipFile(self.system.worker_path) as package:
            self.assertIn("__main__.py", package.namelist())
            self.assertEqual(package.read(lifecycle.ADAPTER_NAME), fixture)
        context = {"worker_path": self.system.worker_path, "request": REQUEST}
        with self.assertRaises(lifecycle.ProxyError):
            lifecycle.worker_resource(context, "manifest")
        context["request"] = {**REQUEST, "manifest_sha256": lifecycle.sha256(manifest)}
        with self.assertRaises(lifecycle.ProxyError):
            lifecycle.worker_resource(context, "manifest")
        fd = os.memfd_create('proxy-test-archive', os.MFD_ALLOW_SEALING)
        try:
            os.write(fd, archive)
            seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
            self.system.worker_path.write_bytes(b'changed after bootstrap')
            with patch.object(lifecycle, '__loader__', SimpleNamespace(archive=f'/proc/self/fd/{fd}')):
                self.assertEqual(lifecycle.worker_resource(context, 'manifest'), manifest)
        finally:
            os.close(fd)

    def test_preparation_is_read_only_and_requires_released_exact_owner(self):
        self.assertEqual(self.executor.prepare(INSTALLATION, OPERATION)['next_generation'], 1)
        self.assertFalse(self.root.exists())
        self.action('submit')
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)['state'], 'blocked')
        self.complete_worker()
        self.action('release')
        original = self.snapshot()
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)['next_generation'], 2)
        self.assertEqual(self.executor.prepare('foreign', NEXT)['state'], 'blocked')
        self.assertEqual(self.executor.prepare(INSTALLATION, OPERATION)['state'], 'blocked')
        self.assertEqual(self.snapshot(), original)

    def test_only_never_started_ticket_can_be_marked_unadmitted_after_generation_race(self):
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)['next_generation'], 1)
        self.action('submit')
        self.complete_worker()
        self.action('release')
        original = self.snapshot()
        self.assertEqual(self.action('submit', operation=NEXT), {
            'state': 'unadmitted', 'execution_state': 'stopped', 'changed': False, 'generation': 1,
        })
        self.assertEqual(self.action('submit', operation=NEXT, installation='foreign')['state'], 'blocked')
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.executor.prepare(INSTALLATION, NEXT)['next_generation'], 2)
        self.assertEqual(self.action('submit', operation=NEXT, generation=2)['state'], 'pending')
        self.assertEqual(self.action('submit', operation=OPERATION)['state'], 'blocked')
        self.assertEqual(self.system.starts, 2)

    def test_fixed_bootstrap_hashes_archive_before_running_any_zip_code(self):
        self.root.mkdir()
        marker = self.root / "executed"
        worker = self.root / lifecycle.WORKER
        with zipfile.ZipFile(worker, "w") as archive:
            archive.writestr("__main__.py", f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
        worker.chmod(0o600)
        command = [sys.executable, "-I", "-B", "-c", lifecycle.BOOTSTRAP, str(worker)]
        rejected = subprocess.run([*command, REQUEST["manifest_sha256"], "1"], capture_output=True, timeout=5)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse(marker.exists())
        accepted = subprocess.run([*command, lifecycle.sha256(worker.read_bytes()), "1"], capture_output=True, timeout=5)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertTrue(marker.is_file())

    def snapshot(self):
        return {
            path: (path.stat().st_ino, path.read_bytes())
            for path in self.root.rglob("*") if path.is_file()
        }


if __name__ == "__main__":
    unittest.main()
