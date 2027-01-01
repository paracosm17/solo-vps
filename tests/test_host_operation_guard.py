"""Tests for fail-closed target operation fencing."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import yaml

from scripts.host_operation_guard import GuardError, HostOperationGuard

ROOT = Path(__file__).resolve().parents[1]
_GUARD_UTIL_NAME = "ansible.module_utils.solo_vps_guard"
_GUARD_UTIL_SPEC = importlib.util.spec_from_file_location(
    _GUARD_UTIL_NAME, ROOT / "ansible/module_utils/solo_vps_guard.py"
)
_GUARD_UTIL = importlib.util.module_from_spec(_GUARD_UTIL_SPEC)
_GUARD_UTIL_SPEC.loader.exec_module(_GUARD_UTIL)
_SPEC = importlib.util.spec_from_file_location(
    "solo_vps_operation_guard",
    ROOT / "ansible/library/solo_vps_operation_guard.py",
)
_MODULE = importlib.util.module_from_spec(_SPEC)
with patch.dict(sys.modules, {_GUARD_UTIL_NAME: _GUARD_UTIL}):
    _SPEC.loader.exec_module(_MODULE)
_PREFLIGHT_SPEC = importlib.util.spec_from_file_location(
    "solo_vps_proxy_preflight", ROOT / "ansible/library/solo_vps_proxy_preflight.py",
)
_PREFLIGHT = importlib.util.module_from_spec(_PREFLIGHT_SPEC)
_ANSIBLE_BASIC = types.ModuleType("ansible.module_utils.basic")
_ANSIBLE_BASIC.AnsibleModule = object
with patch.dict(sys.modules, {_GUARD_UTIL_NAME: _GUARD_UTIL, _ANSIBLE_BASIC.__name__: _ANSIBLE_BASIC}):
    _PREFLIGHT_SPEC.loader.exec_module(_PREFLIGHT)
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

    def test_stable_reader_checks_os_and_version_against_the_guided_session(self):
        from scripts.setup_host import setup_guard

        marker = b"e" * 32 + b"\n"
        identity = dict(ubuntu="26.04", machine=hashlib.sha256(marker).hexdigest(), manifest="ok")
        session = dict(identity=identity)
        lease = types.SimpleNamespace(session=session, active={"schema": 1}, job=None, operation=None)
        utils = types.ModuleType("ansible.module_utils")
        utils.solo_vps_stable = types.SimpleNamespace(
            setup=setup_guard,
            ACTIVE="stable.json", JOB="job", RECOVERED="recovered",
            lease=lambda **kw: contextlib.nullcontext(lease), active_release=lambda *args: "verified")
        (self.directory / "stable.json").touch()
        base = dict(version="4.7.10", artifacts={}, manifest_sha256="ok")

        def read():
            return _MODULE.stable_identity(base, str(self.path), owner_uid=os.getuid())

        with patch.dict(sys.modules, {utils.__name__: utils}), patch.object(Path, "read_bytes", return_value=marker), \
                patch.object(setup_guard, "debian_amd64", return_value=True) as native, \
                patch.object(_MODULE.platform, "machine", return_value="x86_64") as arch, \
                patch.object(_MODULE.platform, "freedesktop_os_release") as distro:
            for version, codename in (("24.04", "noble"), ("26.04", "resolute")):
                identity["ubuntu"] = version
                release = dict(ID="ubuntu", VERSION_ID=version, VERSION_CODENAME=codename)
                distro.return_value = release
                self.assertEqual(read(), "verified")
                native.return_value = False
                self.assertEqual(read(), "invalid")
                native.return_value = True
                for change in [dict(ID="debian"), dict(VERSION_ID="22.04"), dict(VERSION_CODENAME="wrong")]:
                    distro.return_value = release | change
                    self.assertEqual(read(), "invalid")
            distro.return_value = release
            arch.return_value = "aarch64"
            self.assertEqual(read(), "invalid")
            arch.return_value = "x86_64"
            session["recovery"] = {}
            self.assertEqual(read(), "invalid")
            del session["recovery"]
            identity["ubuntu"] = "24.04"
            self.assertEqual(read(), "invalid")
            distro.return_value = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
            identity["system"] = dict(setup_guard.DEBIAN)
            self.assertEqual(read(), "invalid")
            del identity["ubuntu"]
            self.assertEqual(read(), "verified")
            native.return_value = False
            self.assertEqual(read(), "invalid")

    def test_recover_only_interrupted_child_not_its_guided_parent(self):
        guard = _GUARD_UTIL
        parent = dict(schema_version=2, state="active", generation=1, installation_id="install",
                      operation_id="op", scope_id="solo-vps-setup-" + "a"*64 + ".service",
                      operation_kind="setup", request_sha256=guard.sha256(b"request"),
                      predecessor_sha256=None)
        claim = self.directory / guard.PLAY_WRITER
        raw = guard.encode_json(parent)
        self.path.write_bytes(raw)
        self.path.chmod(0o600)
        lock = self.directory / ("." + self.path.name + ".lock")
        lock.touch(mode=0o600)
        claim.write_bytes(guard.encode_json(dict(boot="00000000-0000-0000-0000-000000000001",
                                                 owner=guard.sha256(b"owner"), reservation=guard.sha256(raw))))
        claim.chmod(0o600)
        receipt = guard.sha256(claim.read_bytes())
        history = dict(completed="apply", pending=None)
        helper = types.SimpleNamespace(_history=lambda fd, uid: history)
        module = types.ModuleType("ansible.module_utils")
        module.solo_vps_setup, module.solo_vps_guard = helper, guard
        with patch.dict(sys.modules, {"ansible.module_utils": module}):
            with self.assertRaises(guard.GuardBusy):
                _MODULE.baseline(self.path, owner_uid=os.getuid(), recover=receipt)
            self.assertTrue(claim.exists())
            history["pending"] = parent
            _MODULE.baseline(self.path, owner_uid=os.getuid(), recover=receipt)
        self.assertFalse(claim.exists())
        self.assertEqual(self.path.read_bytes(), raw)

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

        def bounded_open(path, flags, *args, **kwargs):
            if Path(path) == self.path or path == self.path.name:
                self.assertTrue(flags & os.O_NONBLOCK, "unsafe reservation open could hang on a FIFO")
            return original(path, flags, *args, **kwargs)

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

    def test_duplicate_reservation_state_is_rejected_by_readers_and_writers(self):
        token = self.guard.acquire("install-1", "operation-1", "scope-1")
        data = json.dumps(token).replace('"state": "active"', '"state": "active", "state": "released"')
        self.path.write_text(data, encoding="ascii")
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})
        with self.assertRaises(GuardError):
            self.guard.acquire("install-1", "other", "scope-2")
        with self.assertRaises(GuardError):
            self.guard.release("install-1", "operation-1", token["generation"], lambda _: True)
        self.assertEqual(self.path.read_text(encoding="ascii"), data)

    def test_ansible_interlock_allows_empty_state_but_blocks_self_asserted_reentry(self):
        self.assertEqual(_MODULE.inspect(str(self.path), owner_uid=os.getuid())["state"], "empty")
        self.guard.acquire("install-1", "operation-1", "scope-1")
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

    def test_read_observation_rejects_unproved_legacy_release_without_ids(self):
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "empty"})
        token = self.guard.acquire("install-secret", "operation-secret", "scope-secret")
        active = _MODULE.read_state(str(self.path), owner_uid=os.getuid())
        self.assertEqual(active, {"state": "active"})
        self.assertNotIn("secret", json.dumps(active))
        self.guard.release("install-secret", "operation-secret", token["generation"], lambda _: True)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})
        self.path.write_text("not-json", encoding="utf-8")
        self.path.chmod(0o600)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_read_observation_marks_unsafe_directory_unknown(self):
        self.directory.chmod(0o777)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_live_lock_is_visible_without_a_durable_record_and_observation_is_read_only(self):
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "empty"})
        self.assertEqual(list(self.directory.iterdir()), [])
        fd = os.open(self.guard.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "active"})
            with self.assertRaisesRegex(ValueError, "active or cannot be verified"):
                _MODULE.inspect(str(self.path), owner_uid=os.getuid())
            self.assertFalse(self.path.exists())
        finally:
            os.close(fd)
        self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "empty"})

    def test_live_lock_prevents_durable_acquisition_without_waiting(self):
        fd = os.open(self.guard.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            context = multiprocessing.get_context("spawn")
            barrier, results = context.Barrier(1), context.Queue()
            process = context.Process(target=acquire_once, args=(self.path, "blocked", barrier, results))
            process.start()
            try:
                process.join(5)
                self.assertEqual(process.exitcode, 0, "durable acquire waited for the live lease")
                self.assertIsNone(results.get(timeout=1))
                self.assertFalse(self.path.exists())
            finally:
                if process.is_alive():
                    process.kill()
                    process.join(5)
        finally:
            os.close(fd)
        self.assertEqual(self.guard.acquire("install-1", "retry", "scope-retry")["generation"], 1)

    def test_read_observation_rejects_unsafe_locks_even_with_no_record(self):
        lock = self.guard.lock_path
        lock.symlink_to(self.directory / "missing")
        with self.subTest(lock="symlink"):
            self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})
        lock.unlink()
        os.mkfifo(lock, 0o600)
        with self.subTest(lock="fifo"):
            self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})
        lock.unlink()
        lock.touch(mode=0o600)
        os.link(lock, self.directory / "second-link")
        with self.subTest(lock="hard link"):
            self.assertEqual(_MODULE.read_state(str(self.path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_temporary_reservation_refuses_active_and_malformed_durable_state(self):
        path = Path(self.temp.name) / "root" / "operation-guard" / "reservation.json"
        with _GUARD_UTIL.preflight_reservation(path, os.getuid()):
            self.assertFalse(path.exists())
            self.assertEqual(_MODULE.read_state(str(path), owner_uid=os.getuid()), {"state": "active"})
        guard = HostOperationGuard(path)
        record = guard.acquire("existing", "operation", "scope")
        with self.assertRaises(_GUARD_UTIL.GuardBusy):
            with _GUARD_UTIL.preflight_reservation(path, os.getuid()):
                self.fail("preflight entered an active durable reservation")
        guard.release("existing", "operation", record["generation"], lambda _: True)
        before = (path.read_bytes(), path.stat().st_ino)
        with self.assertRaises(_GUARD_UTIL.GuardError):
            with _GUARD_UTIL.preflight_reservation(path, os.getuid()):
                self.fail("preflight entered an unproved historical release")
        self.assertEqual((path.read_bytes(), path.stat().st_ino), before)
        self.assertEqual(_MODULE.read_state(str(path), owner_uid=os.getuid()), {"state": "unknown"})
        path.write_text("[" * 2000 + "]" * 2000, encoding="utf-8")
        with self.assertRaises(_GUARD_UTIL.GuardError):
            with _GUARD_UTIL.preflight_reservation(path, os.getuid()):
                self.fail("preflight entered an invalid durable reservation")
        with self.assertRaisesRegex(GuardError, "operation reservation"):
            guard.read()
        self.assertEqual(_MODULE.read_state(str(path), owner_uid=os.getuid()), {"state": "unknown"})

    def test_missing_lock_for_released_record_stays_unknown_without_regenerating_lock(self):
        path = Path(self.temp.name) / "root" / "operation-guard" / "reservation.json"
        path.parent.parent.mkdir(mode=0o700)
        path.parent.mkdir(mode=0o700)
        guard = HostOperationGuard(path)
        record = guard.acquire("existing", "operation", "scope")
        guard.release("existing", "operation", record["generation"], lambda _: True)
        guard.lock_path.unlink()

        with self.assertRaisesRegex(_GUARD_UTIL.GuardError, "exists without a lock"):
            with _GUARD_UTIL.preflight_reservation(path, os.getuid()):
                self.fail("preflight entered an inconsistent reservation")
        with self.assertRaisesRegex(GuardError, "exists without a lock"):
            guard.acquire("existing", "next", "next-scope")
        self.assertEqual(_MODULE.read_state(str(path), owner_uid=os.getuid()), {"state": "unknown"})
        self.assertFalse(guard.lock_path.exists())

    def test_live_native_proxy_lock_blocks_preflight_before_helper_staging(self):
        root = Path(self.temp.name) / "root"
        root.mkdir(mode=0o700)
        state = root / "proxy-upgrade"
        state.mkdir(mode=0o700)
        fd = os.open(state / "lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (
                patch.object(_PREFLIGHT, "STATE_ROOT", root),
                patch.object(_PREFLIGHT, "OWNER_UID", os.getuid()),
                patch.object(_PREFLIGHT, "OWNER_GID", os.getgid()),
                patch.object(_PREFLIGHT, "_read_preflight") as probe,
            ):
                with self.assertRaises(_GUARD_UTIL.GuardBusy):
                    _PREFLIGHT.run_preflight({"release.yml": b"fixture"}, "operator")
                self.assertFalse((state / "helpers").exists())
                self.assertFalse((root / "operation-guard/reservation.json").exists())
                probe.assert_not_called()
        finally:
            os.close(fd)

    def test_helper_staging_failure_reports_any_completed_changes(self):
        root = Path(self.temp.name) / "root"
        root.mkdir(mode=0o700)
        state = root / "proxy-upgrade"
        state.mkdir(mode=0o700)
        helpers = state / "helpers"
        helpers.mkdir(mode=0o700)
        (state / "lock").touch(mode=0o600)
        (helpers / "policy.py").symlink_to("missing")
        with (
            patch.object(_PREFLIGHT, "STATE_ROOT", root),
            patch.object(_PREFLIGHT, "OWNER_UID", os.getuid()),
            patch.object(_PREFLIGHT, "OWNER_GID", os.getgid()),
            patch.object(_PREFLIGHT, "_read_preflight") as probe,
        ):
            for content, changed in (
                ({"policy.py": b"fixture"}, False),
                ({"release.yml": b"fixture", "policy.py": b"fixture"}, True),
            ):
                with self.subTest(changed=changed):
                    with self.assertRaises(ValueError) as failure:
                        _PREFLIGHT.run_preflight(content, "operator")
                    self.assertEqual(failure.exception.changed, changed)
            self.assertEqual((helpers / "release.yml").read_bytes(), b"fixture")
            self.assertTrue((helpers / "policy.py").is_symlink())
            probe.assert_not_called()

    def test_qualified_preflight_failure_does_not_fall_back_to_legacy(self):
        import ansible.module_utils
        candidate = types.ModuleType("ansible.module_utils.solo_vps_proxy_completion")
        candidate.SUPPORTED = True
        for failure in (ValueError("private fixture"), KeyError("private fixture"), TypeError("private fixture")):
            with self.subTest(failure=type(failure).__name__), patch.object(
                candidate, "qualified_preflight", create=True, side_effect=failure,
            ), patch.object(ansible.module_utils, "solo_vps_proxy_completion", candidate, create=True), patch.object(
                _PREFLIGHT.subprocess, "run",
            ) as legacy:
                with self.assertRaises(_PREFLIGHT.PreflightError) as error:
                    _PREFLIGHT._read_preflight("operator", False)
                self.assertNotIn("private fixture", str(error.exception))
                legacy.assert_not_called()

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
            "coolify-evaluate-upgrade.yml",
            "coolify-evaluate-resume.yml",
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
                    if name.startswith("coolify-evaluate-"):
                        self.assertEqual(guard, [pre_tasks[0]])
                        self.assertEqual(guard[0]["ansible.builtin.import_role"]["tasks_from"], "inspect")
                        self.assertNotIn("when", guard[0])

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
