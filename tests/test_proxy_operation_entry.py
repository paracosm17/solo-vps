"""Exercise the private Ansible route without touching platform state."""

import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from tests.test_operator_executor import ANSIBLE, REPOSITORY, probe
from tests.test_proxy_operation import lifecycle, load_util

ANSIBLE_DIR = REPOSITORY / "ansible"
MANIFEST_PATH = REPOSITORY / "config/coolify-release.yml"
MANIFEST_RAW = MANIFEST_PATH.read_bytes()
MANIFEST = base64.b64encode(MANIFEST_RAW).decode("ascii")
TICKET = {"installation_id": "private-installation", "operation_id": "private-operation", "generation": 1}
BINDING = {
    "mode": "upgrade",
    "admin_user": "private-admin",
    "checkpoint": None,
    "manifest_sha256": "sha256:" + hashlib.sha256(MANIFEST_RAW).hexdigest(),
}
CHECKPOINT = "/var/lib/solo-vps/checkpoints/proxy-private-fixture"
MODULE_PATH = ANSIBLE_DIR / "library/solo_vps_proxy_operation.py"


def load_entry():
    basic = ModuleType("ansible.module_utils.basic")
    basic.AnsibleModule = object
    with patch.dict(sys.modules, {lifecycle.__name__: lifecycle, lifecycle.guard.__name__: lifecycle.guard}):
        completion = load_util("solo_vps_proxy_completion")
    spec = importlib.util.spec_from_file_location("proxy_operation_entry", MODULE_PATH)
    entry = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {
        basic.__name__: basic,
        completion.__name__: completion,
        lifecycle.__name__: lifecycle,
        "ansible.module_utils.solo_vps_probe": probe,
    }):
        spec.loader.exec_module(entry)
    return entry


entry = load_entry()


class ProxyOperationEntryTests(unittest.TestCase):
    def test_native_writer_is_blocked_before_reservation_or_worker_staging(self):
        with patch.object(lifecycle, "ProxyOperation") as operation, patch.object(lifecycle, "worker_archive") as archive:
            for mode, checkpoint in (("upgrade", None), ("resume", CHECKPOINT), ("rollback", CHECKPOINT)):
                with self.subTest(mode=mode):
                    result = entry.dispatch("submit", TICKET, {**BINDING, "mode": mode, "checkpoint": checkpoint}, MANIFEST)
                    self.assertEqual(result["state"], "blocked")
                    self.assertEqual(result["reason"], "adapter-unavailable")
                    self.assertFalse(result["changed"])
        operation.assert_not_called()
        archive.assert_not_called()

    def test_exact_ticket_and_binding_are_required_before_opening_reservation(self):
        with patch.object(lifecycle, "ProxyOperation") as operation:
            for ticket in ({**TICKET, "generation": True}, {**TICKET, "generation": "1"}, {**TICKET, "extra": 0}):
                with self.subTest(ticket=ticket), self.assertRaises(ValueError):
                    entry.dispatch("observe", ticket, BINDING)
            for binding in (
                {**BINDING, "interrupt": True},
                {**BINDING, "manifest_sha256": "other"},
                {**BINDING, "mode": "preflight"},
                {**BINDING, "mode": "rollback", "checkpoint": "/tmp/proxy-private-fixture"},
            ):
                with self.subTest(binding=binding), self.assertRaises((ValueError, lifecycle.ProxyError)):
                    entry.dispatch("release", TICKET, binding)
            with self.assertRaises(ValueError):
                entry.dispatch("submit", TICKET, BINDING, base64.b64encode(b"different manifest").decode("ascii"))
        operation.assert_not_called()

    def test_status_and_release_forward_exact_binding_check_mode_only_observes(self):
        for action, check, expected in (
            ("observe", False, "observe"), ("release", False, "release"),
            ("submit", True, "observe"), ("release", True, "observe"),
        ):
            with self.subTest(action=action, check=check), patch.object(lifecycle, "ProxyOperation") as operation:
                entry.dispatch(action, TICKET, BINDING, check_mode=check)
                operation.return_value.handle.assert_called_once_with(
                    expected, TICKET["installation_id"], TICKET["operation_id"], TICKET["generation"],
                    request=lifecycle.canonical_request(BINDING),
                )

    def test_qualified_source_can_only_package_the_fixed_adapter_and_bound_manifest(self):
        with (
            patch.object(entry.completion, "SUPPORTED", True),
            patch.object(lifecycle, "ProxyOperation") as operation,
            patch.object(lifecycle, "worker_archive") as archive,
        ):
            bundle = {name: base64.b64encode(name.encode()).decode() for name in entry.RESOURCE_NAMES}
            entry.dispatch("submit", TICKET, BINDING, MANIFEST, bundle)
        archive.assert_called_once_with(
            adapter=Path(entry.completion.__file__).read_bytes(),
            resources={"manifest": MANIFEST_RAW, **{name: name.encode() for name in entry.RESOURCE_NAMES}},
        )
        operation.return_value.handle.assert_called_once_with(
            "submit", TICKET["installation_id"], TICKET["operation_id"], TICKET["generation"],
            request=lifecycle.canonical_request(BINDING), worker_source=archive.return_value,
        )


@unittest.skipUnless(ANSIBLE, "Ansible is required to exercise the private proxy playbook")
class ProxyOperationPlaybookTests(unittest.TestCase):
    def test_submit_refuses_without_state_writes_and_only_reports_bounded_status(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory)
            ansible = snapshot / "ansible"
            for name in ("library", "module_utils"):
                shutil.copytree(ANSIBLE_DIR / name, ansible / name, ignore=shutil.ignore_patterns("__pycache__"))
            (ansible / "playbooks").mkdir()
            playbook = ansible / "playbooks/proxy-operation.yml"
            shutil.copyfile(ANSIBLE_DIR / "playbooks/proxy-operation.yml", playbook)
            shutil.copyfile(ANSIBLE_DIR / "ansible.cfg", ansible / "ansible.cfg")
            (snapshot / "config").mkdir()
            shutil.copyfile(MANIFEST_PATH, snapshot / "config" / MANIFEST_PATH.name)
            shutil.copytree(REPOSITORY / "scripts", snapshot / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            module = ansible / "library" / MODULE_PATH.name
            source = module.read_text(encoding="utf-8")
            self.assertEqual(source.count("os.geteuid() != 0"), 1)
            self.assertEqual(source.count("operation.ProxyOperation()"), 3)
            # Keep even unexpected entry into the reservation layer off host paths.
            fixture_root = snapshot / "target-state"
            module.write_text(
                source.replace("import os", "import os\nfrom pathlib import Path")
                .replace("os.geteuid() != 0", f"os.geteuid() != {os.geteuid()}")
                .replace("operation.ProxyOperation()", f"operation.ProxyOperation(Path({str(fixture_root)!r}), system=object(), owner_uid={os.geteuid()})"),
                encoding="utf-8",
            )
            variables = {
                "ansible_become": False,
                "solo_vps_proxy_operation_ticket": TICKET,
                "solo_vps_proxy_operation_binding": BINDING,
            }
            for action, checks, expected_rc, expected_state in (
                ("submit", [], 2, "blocked"),
                ("prepare", [], 0, "ready"),
                ("observe", [], 0, "empty"),
                ("release", [], 2, "blocked"),
                ("release", ["--check"], 0, "empty"),
            ):
                with self.subTest(action=action, checks=checks):
                    result = subprocess.run(
                        [ANSIBLE, "-i", "localhost,", "-c", "local", str(playbook), *checks,
                         "-e", json.dumps({**variables, "solo_vps_proxy_operation_action": action})],
                        cwd=snapshot, capture_output=True, text=True, timeout=30,
                        env={**os.environ, "ANSIBLE_CONFIG": str(ansible / "ansible.cfg"), "ANSIBLE_STDOUT_CALLBACK": "default"},
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(result.returncode, expected_rc, output)
                    self.assertRegex(output, rf'"state":\s*"{expected_state}"')
                    if action == "submit":
                        self.assertIn("The native proxy writer lacks verified completion.", output)
                    for private in (TICKET["installation_id"], TICKET["operation_id"], BINDING["manifest_sha256"], BINDING["admin_user"]):
                        self.assertNotIn(private, output)
            self.assertFalse(fixture_root.exists())

            # Keep real Ansible return sanitization in this round trip.
            bounded_source = module.read_text(encoding="utf-8").replace(
                "def main():",
                """def dispatch(action, ticket, binding, **kwargs):
    return {
        "changed": False, "state": "terminal", "execution_state": "stopped",
        "generation": ticket["generation"], "outcome": "complete",
        "evidence": {"changed": True, "version": "3.7.16", "checkpoint": binding["checkpoint"]},
    }


def main():""",
            )
            module.write_text(bounded_source, encoding="utf-8")
            result = subprocess.run(
                [ANSIBLE, "-i", "localhost,", "-c", "local", str(playbook), "-e", json.dumps({
                    **variables, "solo_vps_proxy_operation_action": "observe",
                    "solo_vps_proxy_operation_binding": {**BINDING, "mode": "rollback", "checkpoint": CHECKPOINT},
                })],
                cwd=snapshot, capture_output=True, text=True, timeout=30,
                env={**os.environ, "ANSIBLE_CONFIG": str(ansible / "ansible.cfg"), "ANSIBLE_STDOUT_CALLBACK": "default"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(result.stdout, r'"generation":\s*1,')
            self.assertRegex(result.stdout, r'"version":\s*"3\.7\.16"')
            self.assertRegex(result.stdout, rf'"checkpoint":\s*"{CHECKPOINT}"')
            for private in (TICKET["installation_id"], TICKET["operation_id"], BINDING["manifest_sha256"], BINDING["admin_user"]):
                self.assertNotIn(private, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
