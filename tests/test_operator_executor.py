from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Barrier, Event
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

    def start(self, unit, worker_path, generation):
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
        return {
            "Id": self.receipt()["unit"],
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


ANSIBLE = shutil.which(os.environ.get("SOLO_VPS_TEST_ANSIBLE_PLAYBOOK") or "ansible-playbook")


@unittest.skipUnless(ANSIBLE, "Ansible is required to exercise the probe playbook")
class ProbePlaybookTests(unittest.TestCase):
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
