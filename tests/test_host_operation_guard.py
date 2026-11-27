"""Tests for fail-closed target operation fencing."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import importlib.util
import json
import multiprocessing
import sys
import types
import yaml
from unittest.mock import patch

from scripts.host_operation_guard import GuardError, HostOperationGuard

_SPEC = importlib.util.spec_from_file_location(
    "solo_vps_operation_guard",
    Path(__file__).resolve().parents[1] / "ansible/library/solo_vps_operation_guard.py",
)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
_CALLBACK_SPEC = importlib.util.spec_from_file_location(
    "solo_vps_result_callback",
    Path(__file__).resolve().parents[1] / "ansible/callback_plugins/solo_vps_result.py",
)
_CALLBACK_BASE = type("CallbackBase", (), {"__init__": lambda self: None})
_CALLBACK_PACKAGE = types.ModuleType("ansible.plugins.callback")
_CALLBACK_PACKAGE.CallbackBase = _CALLBACK_BASE
with patch.dict(
    sys.modules,
    {
        "ansible": types.ModuleType("ansible"),
        "ansible.plugins": types.ModuleType("ansible.plugins"),
        "ansible.plugins.callback": _CALLBACK_PACKAGE,
    },
):
    _CALLBACK = importlib.util.module_from_spec(_CALLBACK_SPEC)
    _CALLBACK_SPEC.loader.exec_module(_CALLBACK)
ROOT = Path(__file__).resolve().parents[1]


def acquire_once(path, operation, barrier, results):
    barrier.wait(timeout=10)
    try:
        HostOperationGuard(path).acquire("install-1", operation, "scope-" + operation)
    except GuardError:
        results.put(None)
    else:
        results.put(operation)


class HostOperationGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o700)
        self.directory = Path(self.temp.name) / "state"
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / "active.json"
        self.guard = HostOperationGuard(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_acquire_creates_private_durable_generation(self):
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        self.assertEqual(token["generation"], 1)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.stat().st_uid, os.getuid())
        self.assertEqual(self.guard.read()["state"], "active")

    def test_two_processes_get_one_owner_and_process_exit_does_not_release_it(self):
        context = multiprocessing.get_context("spawn")
        barrier, results = context.Barrier(2), context.Queue()
        workers = [
            context.Process(target=acquire_once, args=(self.path, name, barrier, results))
            for name in ("first", "second")
        ]
        for worker in workers:
            worker.start()
        try:
            for worker in workers:
                worker.join(timeout=15)
                self.assertEqual(worker.exitcode, 0)
            winners = [results.get(timeout=2) for _ in workers]
            self.assertEqual(winners.count(None), 1)
            self.assertIn(self.guard.read()["operation_id"], winners)
            self.assertEqual(self.guard.read()["state"], "active")
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.terminate()
                worker.join()
            results.close()

    def test_released_record_still_belongs_to_the_registered_installation(self):
        token = self.guard.acquire("install-1", "old", "scope-1")
        with self.assertRaises(GuardError):
            self.guard.release("install-1", "old", True, lambda _: True)
        self.guard.release("install-1", "old", token["generation"], lambda _: True)
        with self.assertRaises(GuardError):
            self.guard.acquire("another-installation", "new", "scope-2")
        self.assertEqual(self.guard.acquire("install-1", "new", "scope-2")["generation"], 2)

    def test_competitor_and_time_based_expiry_never_take_over_active_generation(self):
        self.guard.acquire("install-1", "operation-1", "scope-1")
        with self.assertRaises(GuardError):
            self.guard.acquire("install-1", "operation-2", "scope-2")

    def test_reconcile_requires_exact_identity_and_positive_scope_empty_evidence(self):
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        with self.assertRaises(GuardError):
            self.guard.reconcile("install-1", "operation-2", token["generation"], lambda _: True)
        with self.assertRaises(GuardError):
            self.guard.reconcile("install-1", "operation-1", token["generation"], lambda _: False)
        resumed = self.guard.reconcile("install-1", "operation-1", token["generation"], lambda _: True)
        self.assertEqual(resumed["generation"], 2)

    def test_release_is_fenced_by_generation_and_scope(self):
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        with self.assertRaises(GuardError):
            self.guard.release("install-1", "operation-1", token["generation"] + 1, lambda _: True)
        with self.assertRaises(GuardError):
            self.guard.release("install-1", "operation-1", token["generation"], lambda _: False)
        self.guard.release("install-1", "operation-1", token["generation"], lambda _: True)
        self.assertEqual(self.guard.read()["state"], "released")

    def test_symlink_and_unsafe_directory_are_rejected(self):
        self.path.symlink_to("elsewhere")
        with self.assertRaises(GuardError):
            self.guard.acquire("install-1", "operation-1", "scope-1")

    def test_nonregular_reservation_is_opened_without_waiting_for_a_writer(self):
        os.mkfifo(self.path, 0o600)
        original = os.open

        def bounded_open(path, flags, *args):
            if Path(path) == self.path:
                self.assertTrue(flags & os.O_NONBLOCK, "unsafe reservation open could hang on a FIFO")
            return original(path, flags, *args)

        with patch.object(os, "open", side_effect=bounded_open):
            self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})
            with self.assertRaises(GuardError):
                self.guard.read()

    def test_boolean_version_or_generation_cannot_release_the_interlock(self):
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        for field in ("generation", "schema_version", "state"):
            invalid = {**token, "state": "released", field: [] if field == "state" else True}
            self.path.write_text(json.dumps(invalid))
            with self.subTest(field=field):
                self.assertEqual(
                    _MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"}
                )
                with self.assertRaises(GuardError):
                    self.guard.read()

    def test_ansible_interlock_allows_empty_state_but_blocks_self_asserted_reentry(self):
        self.assertEqual(_MODULE.inspect(str(self.path), owner_uid=os.getuid())["state"], "empty")
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        with self.assertRaises(ValueError):
            _MODULE.inspect(str(self.path), owner_uid=os.getuid())

    def test_ansible_interlock_fails_closed_on_unknown_record(self):
        self.path.write_text(json.dumps({"schema_version": 77}), encoding="utf-8")
        self.path.chmod(0o600)
        with self.assertRaises(ValueError):
            _MODULE.inspect(str(self.path), owner_uid=os.getuid())

    def test_ansible_interlock_is_read_only_and_rejects_symlinks(self):
        self.guard.acquire("install-1", "operation-1", "scope-1")
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            _MODULE.inspect(str(self.path), owner_uid=os.getuid())
        self.assertEqual(self.path.read_bytes(), before)
        self.path.unlink()
        self.path.symlink_to("missing")
        with self.assertRaises(ValueError):
            _MODULE.inspect(str(self.path), owner_uid=os.getuid())

    def test_read_observation_distinguishes_empty_released_active_and_unknown_without_ids(self):
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "empty"})
        token = self.guard.acquire("install-secret", "operation-secret", "scope-secret")
        active = _MODULE.read_state(str(self.path), owner_uid=os.getuid())
        self.assertEqual(active, {"state": "active"})
        self.assertNotIn("secret", json.dumps(active))
        self.guard.release("install-secret", "operation-secret", token["generation"], lambda _: True)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "released"})
        self.path.write_text("not-json", encoding="utf-8")
        self.path.chmod(0o600)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_read_observation_marks_unsafe_directory_unknown(self):
        self.directory.chmod(0o777)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_callback_accepts_sanitized_active_state_as_failed_check(self):
        payload = {
            "schema_version": 1,
            "managed": True,
            "managed_version": "4.7.3",
            "pending": [],
            "target_operation": {"state": "active"},
            "coolify": {
                "version": "4.7.3",
                "state": "running",
                "health": "healthy",
                "image_id": "sha256:" + "a" * 64,
            },
            "traefik": {
                "version": "3.7.0",
                "state": "running",
                "health": "healthy",
                "image_id": "sha256:" + "b" * 64,
                "digest": "c" * 64,
            },
            "checks": {
                "passed": ["managed_marker"],
                "failed": ["target_operation_guard"],
                "skipped": ["audit"],
            },
            "warnings": ["A target operation is active or its reservation could not be verified."],
        }
        projected = _CALLBACK.CallbackModule._project(payload)
        self.assertEqual(projected["target_operation"], {"state": "active"})
        self.assertIn("target_operation_guard", projected["checks"]["failed"])
        self.assertNotIn("operation-secret", json.dumps(projected))

    def test_callback_defaults_missing_guard_observation_to_unknown(self):
        payload = {
            "schema_version": 1,
            "managed": True,
            "managed_version": "4.7.3",
            "pending": [],
            "coolify": {
                "version": "4.7.3",
                "state": "running",
                "health": "healthy",
                "image_id": "sha256:" + "a" * 64,
            },
            "traefik": {
                "version": "3.7.0",
                "state": "running",
                "health": "healthy",
                "image_id": "sha256:" + "b" * 64,
                "digest": "c" * 64,
            },
            "checks": {"passed": ["managed_marker"], "failed": [], "skipped": ["audit"]},
            "warnings": [],
        }
        host = type("Host", (), {"get_name": lambda self: "vps"})()
        task = type(
            "Task", (), {"name": "Read and sanitize managed markers and running platform containers"}
        )()
        result = type(
            "Result", (), {"_task": task, "_host": host, "_result": {"stdout": json.dumps(payload)}}
        )()
        callback = _CALLBACK.CallbackModule()
        callback.v2_runner_on_ok(result)
        observed = callback.observations["vps"]
        self.assertEqual(observed["target_operation"], {"state": "unknown"})
        self.assertIn("target_operation_guard", observed["checks"]["failed"])

    def test_supported_coolify_mutation_entrypoints_run_interlock_before_roles(self):
        for name in (
            "coolify.yml",
            "coolify-upgrade.yml",
            "coolify-upgrade-resume.yml",
            "proxy-upgrade.yml",
            "recover-coolify.yml",
        ):
            with self.subTest(playbook=name):
                documents = list(yaml.safe_load_all((ROOT / "ansible/playbooks" / name).read_text()))
                plays = [
                    item
                    for document in documents
                    for item in (document if isinstance(document, list) else [document])
                ]
                target_plays = [play for play in plays if isinstance(play, dict) and play.get("hosts")]
                self.assertTrue(target_plays)
                for play in target_plays:
                    pre_tasks = play.get("pre_tasks", [])
                    guard = [
                        task
                        for task in pre_tasks
                        if task.get("ansible.builtin.import_role", {}).get("name") == "operation_guard"
                    ]
                    self.assertTrue(guard)

    def test_operator_status_uses_observation_mode_for_target_operation_guard(self):
        documents = list(yaml.safe_load_all((ROOT / "ansible/playbooks/operator-status.yml").read_text()))
        tasks = [
            task
            for document in documents
            for task in (document if isinstance(document, list) else [document])[0].get("tasks", [])
        ]
        task = next(
            task for task in tasks if task.get("name") == "Read sanitized target operation reservation"
        )
        self.assertEqual(task["solo_vps_operation_guard"]["mode"], "observe")
