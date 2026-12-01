from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
import importlib.util
import json
import os
from pathlib import Path
import shutil
from socketserver import UnixStreamServer
import subprocess
import tempfile
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

REPOSITORY = Path(__file__).resolve().parents[1]
PROBE_PATH = REPOSITORY / "ansible" / "module_utils" / "solo_vps_probe.py"
SPEC = importlib.util.spec_from_file_location("solo_vps_probe", PROBE_PATH)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


INSTALLATION = "installation-fixture"
OPERATION = "operation-fixture"
NEXT_OPERATION = "next-operation-fixture"
BOOT = "aabbccdd-aabb-ccdd-aabb-ccddaabbccdd"
INVOCATION = "1234567890abcdef1234567890abcdef"


def stopped_snapshot(unit):
    return {
        "Id": unit,
        "LoadState": "loaded",
        "ActiveState": "active",
        "SubState": "exited",
        "InvocationID": INVOCATION,
        "ControlGroup": "",
        "MainPID": "0",
        "ControlPID": "0",
        "Result": "success",
        "Job": "",
        "Transient": "yes",
        "Type": "exec",
        "ExitType": "cgroup",
        "RemainAfterExit": "yes",
        "Restart": "no",
        "Slice": "system.slice",
    }


class FakeSystemd:
    boot = BOOT
    worker_invocation = INVOCATION
    worker_group = ""
    starts = 0
    stops = 0
    accepted = True
    populated = False
    snapshot = None

    def boot_id(self):
        return self.boot

    def start(self, unit, worker_path, generation, *, docker=False):
        self.starts += 1
        self.worker_group = probe.group_for(unit)
        return self.accepted

    def worker_identity(self):
        return self.worker_invocation, self.worker_group

    def inspect(self, unit):
        return self.snapshot

    def cgroup_populated(self, unit):
        return self.populated

    def stop(self, unit):
        self.stops += 1


class ProbeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "solo-vps" / "operation-probe"
        self.system = FakeSystemd()
        self.executor = probe.Probe(self.root, self.system, owner_uid=os.geteuid())

    def action(self, action, operation=OPERATION, generation=1, installation=INSTALLATION):
        return self.executor.handle(action, installation, operation, generation, probe.packaged_worker)

    def receipt_path(self, generation=1):
        return self.root / f"{generation:019d}.json"

    def receipt(self, generation=1):
        return json.loads(self.receipt_path(generation).read_text())

    def stopped_snapshot(self):
        return stopped_snapshot(self.receipt()["unit"])

    def complete_worker(self):
        with patch.object(probe, "start_detached_child") as child:
            child.side_effect = lambda: self.assertEqual(self.receipt()["phase"], "running")
            self.assertTrue(self.executor.run_worker(1))
            self.assertFalse(self.executor.run_worker(1))
        child.assert_called_once()
        self.assertEqual(self.receipt()["phase"], "terminal")

    def test_observe_fresh_state_and_reject_invalid_identity_without_writes(self):
        self.assertEqual(self.action("observe")["state"], "empty")
        self.assertEqual(self.action("submit", operation="../worker.py")["state"], "blocked")
        self.assertEqual(self.action("submit", generation=True)["state"], "blocked")
        self.assertFalse(self.root.exists())

    def test_uncertain_dispatch_leaves_one_pending_owner(self):
        self.system.accepted = False
        self.assertEqual(self.action("submit"), {"state": "unknown", "execution_state": "unknown", "changed": True})
        self.assertEqual(self.action("observe")["state"], "pending")
        self.assertEqual(self.action("submit"), {"state": "unknown", "execution_state": "unknown", "changed": False})
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2)["state"], "blocked")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.system.starts, 1)
        self.assertEqual(self.receipt()["phase"], "pending")

    def test_interruption_before_dispatch_leaves_submit_indeterminate(self):
        with patch.object(self.system, "start", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.action("submit")
        self.assertEqual(self.receipt()["phase"], "pending")
        self.assertEqual(self.action("observe")["state"], "pending")
        self.assertEqual(self.action("submit"), {"state": "unknown", "execution_state": "unknown", "changed": False})
        self.assertEqual(self.system.starts, 0)

    def test_failed_or_inactive_systemd_unit_leaves_pending_submit_indeterminate(self):
        self.assertEqual(self.action("submit")["state"], "pending")
        for active, sub, result, job in (
            ("failed", "failed", "exit-code", ""),
            ("inactive", "dead", "success", ""),
            ("inactive", "dead", "success", "0"),
            ("active", "exited", "success", ""),
        ):
            with self.subTest(active=active, sub=sub, job=job):
                self.system.snapshot = {
                    **self.stopped_snapshot(),
                    "ActiveState": active, "SubState": sub, "Result": result, "Job": job,
                }
                self.assertEqual(self.action("submit"), {
                    "state": "unknown", "execution_state": "unknown", "changed": False,
                })
        self.assertEqual(self.system.starts, 1)

    def test_repeat_submit_succeeds_when_systemd_and_worker_confirm_dispatch(self):
        self.assertEqual(self.action("submit"), {"state": "pending", "execution_state": "unknown", "changed": True})
        self.system.snapshot = {
            **self.stopped_snapshot(), "ActiveState": "activating", "SubState": "start",
            "InvocationID": INVOCATION, "Job": "42",
        }
        self.system.snapshot["Transient"] = "no"
        self.assertEqual(self.action("submit")["state"], "unknown")
        self.system.snapshot["Transient"] = "yes"
        self.system.boot = "fedcba98-fedc-ba98-fedc-ba9876543210"
        self.assertEqual(self.action("submit")["state"], "unknown")
        self.system.boot = BOOT
        for active, sub, job in (
            ("inactive", "dead", "42"), ("activating", "start", "42"), ("active", "running", ""),
        ):
            with self.subTest(active=active, sub=sub):
                self.system.snapshot.update(ActiveState=active, SubState=sub, Job=job)
                self.assertEqual(self.action("submit"), {
                    "state": "pending", "execution_state": "unknown", "changed": False,
                })
        self.complete_worker()
        self.system.snapshot = self.stopped_snapshot()
        self.assertEqual(self.action("submit"), {"state": "terminal", "execution_state": "stopped", "changed": False})
        self.assertEqual(self.system.starts, 1)

    def test_concurrent_submit_contends_for_one_fixture_owner(self):
        entered = Event()
        resume = Event()
        other_ready = Barrier(2)
        original_start = self.system.start

        def start(*args):
            entered.set()
            self.assertTrue(resume.wait(5))
            return original_start(*args)

        def other_submit():
            other_ready.wait(timeout=5)
            return self.action("submit", NEXT_OPERATION)

        with patch.object(self.system, "start", side_effect=start), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.action, "submit")
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(other_submit)
                other_ready.wait(timeout=5)
            finally:
                resume.set()
            self.assertEqual(first.result(timeout=5)["state"], "pending")
            self.assertEqual(second.result(timeout=5)["state"], "blocked")
        self.assertEqual(self.system.starts, 1)
        self.assertEqual(self.receipt()["operation_id"], OPERATION)

    def test_worker_claim_binds_boot_generation_and_service_identity(self):
        self.action("submit")
        group = self.system.worker_group
        with patch.object(probe, "start_detached_child") as child:
            self.assertFalse(self.executor.run_worker(2))
            self.system.boot = "fedcba98-fedc-ba98-fedc-ba9876543210"
            self.assertFalse(self.executor.run_worker(1))
            self.system.boot = BOOT
            self.system.worker_group = "/system.slice/unrelated.service"
            self.assertFalse(self.executor.run_worker(1))
            self.system.worker_group = group
            self.system.worker_invocation = ""
            self.assertFalse(self.executor.run_worker(1))
        child.assert_not_called()
        self.system.worker_invocation = INVOCATION
        self.complete_worker()

    def test_release_needs_terminal_receipt_and_empty_matching_execution_scope(self):
        self.action("submit")
        self.system.snapshot = self.stopped_snapshot()
        self.assertEqual(self.action("release")["state"], "blocked")
        self.complete_worker()
        self.system.populated = True
        self.assertEqual(self.action("observe"), {"state": "terminal", "execution_state": "running", "changed": False})
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.populated = None
        self.assertEqual(self.action("release")["execution_state"], "unknown")
        self.system.populated = False
        self.system.snapshot["InvocationID"] = "f" * 32
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.snapshot = None
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.snapshot = self.stopped_snapshot()
        self.assertEqual(self.action("observe")["execution_state"], "stopped")
        with patch.object(self.system, "inspect", side_effect=[self.system.snapshot, None]):
            self.assertEqual(self.action("release")["execution_state"], "unknown")
        self.assertEqual(self.action("release"), {"state": "released", "execution_state": "stopped", "changed": True})
        self.assertEqual(self.action("release")["changed"], False)
        self.assertEqual(self.system.stops, 1)

    def test_released_identity_cannot_run_again_or_bind_to_another_generation(self):
        self.action("submit")
        self.complete_worker()
        self.system.snapshot = self.stopped_snapshot()
        self.action("release")
        self.assertEqual(self.action("submit")["state"], "released")
        self.assertEqual(self.action("submit", generation=2)["state"], "blocked")
        self.assertEqual(self.action("submit", NEXT_OPERATION, 3)["state"], "blocked")
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2, "other-installation")["state"], "blocked")
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2)["state"], "pending")
        self.assertFalse(self.executor.run_worker(1))
        self.assertEqual(self.action("release")["state"], "released")
        self.assertEqual(self.action("observe", NEXT_OPERATION, 2)["state"], "pending")
        self.assertEqual(self.system.starts, 2)

    def test_private_modes_and_tampered_receipt_fail_closed(self):
        self.action("submit")
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.receipt_path().stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "worker.py").stat().st_mode & 0o777, 0o700)
        self.receipt_path().chmod(0o644)
        self.assertEqual(self.action("submit")["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "unknown")
        self.assertEqual(self.system.starts, 1)


class SystemdTests(unittest.TestCase):
    def test_cgroup_absence_requires_verified_mount_and_existing_slice(self):
        unit = "solo-vps-probe-test.service"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            system_slice = root / "system.slice"
            system_slice.mkdir()
            events = system_slice / unit / "cgroup.events"
            mountinfo = f"30 21 0:27 / {root} rw,nosuid,nodev,noexec,relatime - cgroup2 cgroup rw\n"
            with patch.object(probe, "CGROUP_ROOT", root), patch.object(Path, "read_text", return_value=mountinfo):
                systemd = probe.Systemd()
                self.assertIs(systemd.cgroup_populated(unit), False)
                events.parent.mkdir()
                with self.assertRaises(FileNotFoundError):
                    systemd.cgroup_populated(unit)
                events.write_text("populated 1\nfrozen 0\n")
                self.assertIs(systemd.cgroup_populated(unit), True)
                events.write_text("populated 0\nfrozen 0\n")
                self.assertIs(systemd.cgroup_populated(unit), False)
                events.write_text("populated unknown\n")
                self.assertIsNone(systemd.cgroup_populated(unit))
            with patch.object(probe, "CGROUP_ROOT", root), patch.object(Path, "read_text", return_value="garbled\n"):
                self.assertIsNone(probe.Systemd().cgroup_populated(unit))


IMAGE_ID = "sha256:" + "a" * 64
CONTAINER_ID = "b" * 64
ENGINE_ID = "fixture-engine"
STARTED_AT = "2026-11-27T01:02:03.123456789Z"
FINISHED_AT = "2026-11-27T01:03:03.123456789Z"


class FakeDocker:
    def __init__(self, read_receipt):
        self.read_receipt = read_receipt
        self.engine_id = ENGINE_ID
        self.container = None
        self.creates = 0
        self.starts = 0
        self.valid_image = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def identify(self):
        return self.engine_id

    def validate_image(self, image_id):
        if not self.valid_image:
            raise probe.ProbeError()

    def create(self, record):
        assert self.read_receipt() == record
        assert record["docker"]["engine_id"] == self.engine_id
        assert record["docker"]["container_id"] is None
        assert record["docker"]["start_attempted"] is False
        self.creates += 1
        config = probe.docker_container_config(record)
        self.container = {
            "Id": CONTAINER_ID, "Image": IMAGE_ID,
            "Config": config, "HostConfig": config["HostConfig"], "Mounts": [], "RestartCount": 0,
            "State": {
                "Status": "created", "Running": False, "Paused": False, "Restarting": False,
                "Dead": False, "Pid": 0, "ExitCode": 0, "Error": "",
                "StartedAt": "0001-01-01T00:00:00Z", "FinishedAt": "0001-01-01T00:00:00Z",
            },
        }
        return CONTAINER_ID

    def inspect(self, container_id):
        if container_id != CONTAINER_ID or self.container is None:
            raise probe.ProbeError()
        return self.container

    def start(self, container_id):
        assert container_id == CONTAINER_ID
        receipt = self.read_receipt()
        assert receipt["docker"]["container_id"] == CONTAINER_ID
        assert receipt["docker"]["start_attempted"] is True
        assert receipt["phase"] == "running"
        self.starts += 1
        self.container["State"].update(Status="running", Running=True, Pid=123, StartedAt=STARTED_AT)

    def finish(self, exit_code=7):
        self.container["State"].update(
            Status="exited", Running=False, Pid=0, ExitCode=exit_code, FinishedAt=FINISHED_AT,
        )


class DockerProbeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "solo-vps" / "operation-probe-docker"
        self.system = FakeSystemd()
        self.docker = FakeDocker(self.receipt)
        self.executor = probe.Probe(
            self.root, self.system, owner_uid=os.geteuid(), docker=True, engine=lambda: self.docker,
        )

    def receipt(self):
        return json.loads((self.root / "0000000000000000001.json").read_text())

    def action(self, action, operation=OPERATION, generation=1, *, image_id=None):
        return self.executor.handle(
            action, INSTALLATION, operation, generation, probe.packaged_worker, image_id=image_id,
        )

    def submit(self):
        self.assertEqual(self.action("submit", image_id=IMAGE_ID)["state"], "pending")
        self.system.snapshot = stopped_snapshot(self.receipt()["unit"])

    def test_docker_can_outlive_worker_but_blocks_release_and_competitors(self):
        self.submit()
        self.assertTrue(self.executor.run_worker(1))
        self.assertFalse(self.executor.run_worker(1))
        result = self.action("observe")
        self.assertEqual((result["state"], result["execution_state"], result["docker_state"]),
                         ("terminal", "stopped", "running"))
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2, image_id=IMAGE_ID)["state"], "blocked")
        self.assertEqual(self.action("release", NEXT_OPERATION)["state"], "blocked")
        self.assertEqual(self.action("submit", image_id=IMAGE_ID)["state"], "terminal")
        self.assertEqual(self.action("submit", image_id="sha256:" + "c" * 64)["state"], "blocked")
        self.docker.finish(exit_code=7)
        self.system.populated = True
        self.assertEqual(self.action("release")["state"], "blocked")
        self.system.populated = False
        result = self.action("release")
        self.assertEqual((result["state"], result["docker_state"], result["docker_exit_code"]),
                         ("released", "exited", 7))
        self.assertEqual(self.action("release")["docker_exit_code"], 7)
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2, image_id=IMAGE_ID)["state"], "pending")
        self.assertEqual((self.system.starts, self.docker.creates, self.docker.starts), (2, 1, 1))

    def test_other_requests_cannot_advance_receipt_during_start(self):
        self.submit()
        self.system.snapshot.update(
            SubState="running", MainPID="123", ControlGroup=self.system.worker_group,
        )
        self.system.populated = True
        starting = Event()
        resume = Event()
        original_start = self.docker.start

        def start(container_id):
            starting.set()
            self.assertTrue(resume.wait(5))
            return original_start(container_id)

        with patch.object(self.docker, "start", side_effect=start), ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(self.executor.run_worker, 1)
            try:
                self.assertTrue(starting.wait(5))
                self.assertEqual(self.action("submit", image_id=IMAGE_ID)["state"], "running")
                self.assertEqual(self.action("submit", NEXT_OPERATION, 2, image_id=IMAGE_ID)["state"], "blocked")
                self.assertEqual(self.action("release")["state"], "blocked")
            finally:
                resume.set()
            self.assertTrue(worker.result(timeout=5))
        self.assertEqual((self.docker.creates, self.docker.starts), (1, 1))

    def assert_uncertain_outcome_retains_owner(self, call):
        self.submit()
        original = getattr(self.docker, call)

        def lose_reply(*args):
            original(*args)
            raise probe.ProbeError()

        with patch.object(self.docker, call, side_effect=lose_reply):
            self.assertRaises(probe.ProbeError, self.executor.run_worker, 1)
            self.assertFalse(self.executor.run_worker(1))
        status = self.receipt()["docker"]
        self.assertEqual(status["engine_id"], ENGINE_ID)
        self.assertEqual(status["start_attempted"], call == "start")
        if call == "start":
            self.docker.finish()
        self.system.snapshot = None
        self.assertEqual(self.action("observe")["state"], "running")
        self.assertEqual(self.action("submit", image_id=IMAGE_ID)["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.assertEqual(self.action("submit", NEXT_OPERATION, 2, image_id=IMAGE_ID)["state"], "blocked")
        self.assertEqual((self.docker.creates, self.docker.starts), (1, int(call == "start")))

    def test_lost_create_reply_never_redispatches_or_releases(self):
        self.assert_uncertain_outcome_retains_owner("create")

    def test_lost_start_reply_never_redispatches_or_releases(self):
        self.assert_uncertain_outcome_retains_owner("start")

    def test_release_requires_same_engine_container_labels_and_finished_process(self):
        self.submit()
        self.assertTrue(self.executor.run_worker(1))
        self.docker.finish()
        self.docker.engine_id = "another-engine"
        self.assertEqual(self.action("submit", image_id=IMAGE_ID)["state"], "unknown")
        self.assertEqual(self.action("release")["state"], "blocked")
        self.docker.engine_id = ENGINE_ID
        container = self.docker.container
        for obj, key, unknown in (
            (container, "Id", "c" * 64),
            (container, "Image", "sha256:" + "d" * 64),
            (container, "RestartCount", 1),
            (container["Config"], "Labels", {}),
            (container["HostConfig"], "AutoRemove", True),
            (container["State"], "StartedAt", "0001-01-01T00:00:00Z"),
            (container["State"], "FinishedAt", "0001-01-01T00:00:00Z"),
            (container["State"], "FinishedAt", "2026-11-26T01:03:03.123456789Z"),
            (container["State"], "Status", "dead"),
            (container["State"], "Paused", True),
            (container["State"], "Pid", 123),
        ):
            with self.subTest(key=key, unknown=unknown), patch.dict(obj, {key: unknown}):
                result = self.action("release")
                self.assertEqual((result["state"], result["docker_state"]), ("blocked", "unknown"))
        self.docker.container = None
        self.assertEqual(self.action("release")["state"], "blocked")
        self.docker.container = container
        self.assertEqual(self.action("release")["state"], "released")

    def test_requires_valid_immutable_fixture_before_creating_container(self):
        for invalid in (None, "busybox:latest", "sha256:abc"):
            self.assertEqual(self.action("submit", image_id=invalid)["state"], "blocked")
        self.assertFalse(self.root.exists())
        self.submit()
        self.docker.valid_image = False
        self.assertRaises(probe.ProbeError, self.executor.run_worker, 1)
        self.assertEqual(self.docker.creates, 0)
        self.assertEqual(self.action("release")["state"], "blocked")

    def test_rejected_local_fixture_leaves_fresh_generation_available(self):
        self.docker.valid_image = False
        self.assertEqual(
            self.action("submit", image_id=IMAGE_ID),
            {"state": "unknown", "execution_state": "unknown", "changed": False},
        )
        self.assertFalse((self.root / "worker.py").exists())
        self.assertEqual(self.action("observe")["state"], "empty")
        self.assertEqual((self.system.starts, self.docker.creates), (0, 0))
        self.docker.valid_image = True
        self.submit()
        self.assertEqual(self.receipt()["docker"]["engine_id"], ENGINE_ID)

    def test_unavailable_engine_leaves_fresh_generation_available(self):
        with patch.object(self.docker, "identify", side_effect=OSError):
            result = self.action("submit", image_id=IMAGE_ID)
        self.assertEqual((result["state"], result["changed"]), ("unknown", False))
        self.assertEqual(self.action("observe")["state"], "empty")
        self.assertEqual(self.system.starts, 0)
        self.submit()

    def test_engine_switch_after_preflight_blocks_before_create(self):
        self.submit()
        self.docker.engine_id = "another-engine"
        self.assertRaises(probe.ProbeError, self.executor.run_worker, 1)
        self.assertFalse(self.executor.run_worker(1))
        self.assertEqual(self.receipt()["docker"]["engine_id"], ENGINE_ID)
        self.assertEqual((self.docker.creates, self.docker.starts), (0, 0))
        self.assertEqual(self.action("release")["state"], "blocked")

    def test_pending_exact_retry_uses_existing_dispatch_without_fixture_preflight(self):
        self.submit()
        self.system.snapshot.update(ActiveState="activating", SubState="start", Job="42")
        with patch.object(self.docker, "identify", side_effect=OSError) as identify:
            result = self.action("submit", image_id=IMAGE_ID)
        self.assertEqual((result["state"], result["changed"]), ("pending", False))
        identify.assert_not_called()
        self.assertEqual(self.system.starts, 1)


class DockerEngineTests(unittest.TestCase):
    def test_pinned_unix_connection_never_reconnects_after_an_engine_reply_closes_it(self):
        with tempfile.TemporaryDirectory() as directory:
            address = str(Path(directory) / "docker.sock")
            paths = []

            class EngineRequest(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def do_GET(self):
                    paths.append(self.path)
                    body = json.dumps({"ID": ENGINE_ID}).encode("ascii")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    self.close_connection = True

                def log_message(self, *_):
                    pass

            with UnixStreamServer(address, EngineRequest) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(probe, "DOCKER_SOCKET", Path(address)), patch.object(
                        Path, "lstat", return_value=os.stat_result((0o140660, 0, 0, 1, 0, 0, 0, 0, 0, 0)),
                    ):
                        with probe.DockerEngine() as engine:
                            self.assertEqual(engine.identify(), ENGINE_ID)
                            self.assertRaises(probe.ProbeError, engine.inspect, CONTAINER_ID)
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
            self.assertEqual(paths, ["/v1.44/info"])

    def test_fixture_config_requires_local_digest_label_linux_and_no_volumes_or_ports(self):
        config = {"Labels": {probe.DOCKER_FIXTURE_LABEL: probe.DOCKER_TASK}}
        catalog = {"Id": IMAGE_ID, "Os": "linux", "Config": config}
        engine = probe.DockerEngine()
        with patch.object(engine, "_request", return_value=catalog) as request:
            engine.validate_image(IMAGE_ID)
            request.assert_called_once_with("GET", f"/images/{IMAGE_ID}/json", 200)
            for obj, override in (
                (catalog, {"Id": "another"}), (catalog, {"Os": "windows"}),
                (config, {"Labels": {}}),
                (config, {"Volumes": {"/data": {}}}),
                (config, {"ExposedPorts": {"80/tcp": {}}}),
            ):
                with self.subTest(override=override), patch.dict(obj, override):
                    self.assertRaises(probe.ProbeError, engine.validate_image, IMAGE_ID)


ANSIBLE = shutil.which(os.environ.get("SOLO_VPS_TEST_ANSIBLE_PLAYBOOK") or "ansible-playbook")


@unittest.skipUnless(ANSIBLE, "Ansible is required to exercise the probe playbook")
class ProbePlaybookTests(unittest.TestCase):
    def test_docker_invalid_submit_fails_and_check_mode_only_observes(self):
        ansible_dir = REPOSITORY / "ansible"
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            state = fixture / "solo-vps" / "operation-probe-docker"
            module_utils = fixture / "module_utils"
            module_utils.mkdir()
            source = PROBE_PATH.read_text()
            for original, replacement in {
                f'DOCKER_ROOT = Path("{probe.DOCKER_ROOT}")': f"DOCKER_ROOT = Path({str(state)!r})",
                f'SYSTEMD_RUN = "{probe.SYSTEMD_RUN}"': 'SYSTEMD_RUN = "/usr/bin/false"',
                "owner_uid=0": "owner_uid=os.geteuid()",
            }.items():
                self.assertEqual(source.count(original), 1)
                source = source.replace(original, replacement)
            (module_utils / PROBE_PATH.name).write_text(source)
            for flags, image_id, expected_rc, expected_state in (
                ([], "private-image-fixture:latest", 2, "blocked"),
                (["--check"], IMAGE_ID, 0, "empty"),
            ):
                with self.subTest(flags=flags):
                    variables = {
                        "ansible_become": False,
                        "solo_vps_probe_action": "submit",
                        "solo_vps_probe_installation_id": INSTALLATION,
                        "solo_vps_probe_operation_id": OPERATION,
                        "solo_vps_probe_generation": 1,
                        "solo_vps_probe_task": "docker-v1",
                        "solo_vps_probe_image_id": image_id,
                    }
                    result = subprocess.run(
                        [ANSIBLE, "-i", "localhost,", "-c", "local", str(ansible_dir / "playbooks/operation-probe.yml"),
                         "-e", json.dumps(variables), *flags],
                        cwd=REPOSITORY, capture_output=True, text=True, timeout=30,
                        env={
                            **os.environ,
                            "ANSIBLE_CONFIG": str(ansible_dir / "ansible.cfg"),
                            "ANSIBLE_MODULE_UTILS": str(module_utils),
                            "ANSIBLE_STDOUT_CALLBACK": "default",
                        },
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(result.returncode, expected_rc, output)
                    self.assertRegex(output, rf'"state":\s*"{expected_state}"')
                    self.assertRegex(output, r'"docker_state":\s*"unknown"')
                    for private in (INSTALLATION, OPERATION, image_id):
                        self.assertNotIn(private, output)
                    self.assertFalse(state.exists())

    def test_mutating_requests_fail_nonzero_and_only_report_sanitized_state(self):
        playbook = REPOSITORY / "ansible" / "playbooks" / "operation-probe.yml"
        ansible_config = REPOSITORY / "ansible" / "ansible.cfg"
        variables = {
            "ansible_become": False,
            "solo_vps_probe_installation_id": INSTALLATION,
            "solo_vps_probe_operation_id": "../invalid-private-fixture",
            "solo_vps_probe_generation": 1,
        }
        for action in ("submit", "observe", "release"):
            with self.subTest(action=action):
                result = subprocess.run(
                    [ANSIBLE, "-i", "localhost,", "-c", "local", str(playbook),
                     "-e", json.dumps({**variables, "solo_vps_probe_action": action})],
                    cwd=REPOSITORY, capture_output=True, text=True, timeout=30,
                    env={**os.environ, "ANSIBLE_CONFIG": str(ansible_config), "ANSIBLE_STDOUT_CALLBACK": "default"},
                )
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode == 0, action == "observe", output)
                self.assertRegex(output, r'"state":\s*"blocked"')
                self.assertRegex(output, r'"execution_state":\s*"unknown"')
                self.assertNotIn(INSTALLATION, output)
                self.assertNotIn("invalid-private-fixture", output)

    def test_unconfirmed_pending_submit_returns_two_on_every_attempt(self):
        ansible_dir = REPOSITORY / "ansible"
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            state = fixture / "solo-vps" / "operation-probe"
            module_utils = fixture / "module_utils"
            module_utils.mkdir()
            source = PROBE_PATH.read_text()
            for original, replacement in {
                f'ROOT = Path("{probe.ROOT}")': f"ROOT = Path({str(state)!r})",
                f'SYSTEMD_RUN = "{probe.SYSTEMD_RUN}"': 'SYSTEMD_RUN = "/usr/bin/false"',
                f'SYSTEMCTL = "{probe.SYSTEMCTL}"': 'SYSTEMCTL = "/usr/bin/false"',
                "owner_uid=0": "owner_uid=os.geteuid()",
            }.items():
                self.assertEqual(source.count(original), 1)
                source = source.replace(original, replacement)
            (module_utils / PROBE_PATH.name).write_text(source)

            for action, expected_rc, expected_state in (
                ("submit", 2, "unknown"), ("observe", 0, "pending"), ("submit", 2, "unknown"),
            ):
                with self.subTest(action=action, state=expected_state):
                    variables = {
                        "ansible_become": False,
                        "solo_vps_probe_action": action,
                        "solo_vps_probe_installation_id": INSTALLATION,
                        "solo_vps_probe_operation_id": OPERATION,
                        "solo_vps_probe_generation": 1,
                    }
                    result = subprocess.run(
                        [ANSIBLE, "-i", "localhost,", "-c", "local", str(ansible_dir / "playbooks/operation-probe.yml"),
                         "-e", json.dumps(variables)],
                        cwd=REPOSITORY, capture_output=True, text=True, timeout=30,
                        env={
                            **os.environ,
                            "ANSIBLE_CONFIG": str(ansible_dir / "ansible.cfg"),
                            "ANSIBLE_MODULE_UTILS": str(module_utils),
                            "ANSIBLE_STDOUT_CALLBACK": "default",
                        },
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(result.returncode, expected_rc, output)
                    self.assertRegex(output, rf'"state":\s*"{expected_state}"')
                    self.assertNotIn(INSTALLATION, output)
                    self.assertNotIn(OPERATION, output)
            self.assertTrue((state / "0000000000000000001.json").is_file())


if __name__ == "__main__":
    unittest.main()
