"""Evaluate the release checks used by setup and the independently callable roles."""
from contextlib import nullcontext
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from jinja2 import Environment, StrictUndefined


ROOT = Path(__file__).resolve().parents[1]
RELEASES = (
    ("Ubuntu", "26.04", "resolute", True),
    ("Ubuntu", "24.04", "noble", True),
    ("Ubuntu", "26.04", "noble", False),
    ("Ubuntu", "24.04", "resolute", False),
    ("Ubuntu", "26.04", "", False),
    ("Ubuntu", "26.10", "stonking", False),
    ("Debian", "26.04", "resolute", False),
    ("Ubuntu", "", "", False),
)


class UbuntuTargetsTests(unittest.TestCase):
    def test_guided_panel_support_does_not_expand_noble_only_operations(self):
        from scripts import maintenance_host as maintenance, rebuild_journal as rebuild
        from scripts.existing_common import Stop

        session = {"admin": "ops"}
        history = dict(completed="platform", pending=None, verification={"reason_code": "OK"}, session=session)
        names = ["setup.json", "setup.log", ".reservation.json.lock"]
        guard = maintenance.guard
        with patch.object(os, "geteuid", return_value=0), patch.object(os, "listdir", return_value=names), \
                patch.object(guard, "_reservation_directory", return_value=nullcontext((None, 42))), \
                patch.object(guard, "_reservation_lock", return_value=nullcontext()), \
                patch.object(guard, "read_reservation", return_value=None), \
                patch.object(rebuild.setup, "_history", return_value=history), \
                patch.object(maintenance, "receipt", return_value=None), \
                patch.object(maintenance.host, "check_identity", side_effect=Stop("LIVE_CHECK")) as check:
            for profile in (maintenance, rebuild):
                for write in (False, True):
                    for identity in ({"ubuntu": "26.04"}, {}, {"ubuntu": "24.04"}):
                        with self.subTest(module=profile.__name__, write=write, identity=identity):
                            session["identity"] = identity
                            check.reset_mock()
                            noble = identity == {"ubuntu": "24.04"}
                            with self.assertRaisesRegex(Stop, "LIVE_CHECK" if noble else "HOST_MISMATCH"):
                                with profile.locked(write):
                                    self.fail("unexpected lease")
                            if noble:
                                check.assert_called_once_with(session)
                            else:
                                check.assert_not_called()

    def test_documented_docker_releases_match_host_gate(self):
        policy = yaml.safe_load((ROOT / "docs/contracts/platform-lifecycle-policy.yml").read_text())
        host_vars = yaml.safe_load((ROOT / "ansible/playbooks/group_vars/all/ubuntu.yml").read_text())
        self.assertEqual(
            policy["docker"]["supported_distribution_versions"],
            list(host_vars["solo_vps_ubuntu_releases"]),
        )

    def test_host_roles_accept_only_supported_release_pairs(self):
        rules_file = ROOT / "ansible/playbooks/group_vars/all/ubuntu.yml"
        shared = yaml.safe_load(rules_file.read_text())
        jinja = Environment(undefined=StrictUndefined)
        for role, tasks in (
            ("preflight", "main.yml"),
            ("docker", "assert-config.yml"),
            ("backup", "assert-config.yml"),
        ):
            directory = ROOT / "ansible/roles" / role
            defaults = yaml.safe_load((directory / "defaults/main.yml").read_text())
            assertions = [
                jinja.compile_expression(expr)
                for task in yaml.safe_load((directory / "tasks" / tasks).read_text())
                for expr in task.get("ansible.builtin.assert", {}).get("that", [])
                if "distribution" in expr
            ]
            self.assertTrue(assertions, role)
            for distro, version, codename, expected in RELEASES:
                with self.subTest(role=role, distro=distro, version=version, codename=codename):
                    facts = {
                        "distribution": distro,
                        "distribution_version": version,
                        "distribution_release": codename,
                    }
                    allowed = all(rule(**defaults, **shared, ansible_facts=facts) for rule in assertions)
                    self.assertEqual(allowed, expected)

    def test_controller_setup_checks_release_before_installing(self):
        script = (ROOT / "scripts/controller_setup.sh").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Exercise the actual script against a fixture. Stub the package and key tools.
            fixture = work / "os-release"
            (work / "setup").write_text(script.replace("/etc/os-release", str(fixture)))
            stubs = {
                "dpkg-query": "echo 'install ok installed'",
                "python3": "exit 0",
                "apt-get": "exit 99",
                "sudo": "exit 99",
            }
            for command, body in stubs.items():
                stub = work / command
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{work}:{os.defpath}"}
            for distro, version, codename, expected in RELEASES:
                with self.subTest(distro=distro, version=version, codename=codename):
                    fixture.write_text(f"ID={distro.lower()}\nVERSION_ID={version}\nVERSION_CODENAME={codename}\n")
                    result = subprocess.run(
                        ["bash", str(work / "setup")], env=env, capture_output=True, text=True
                    )
                    self.assertEqual(result.returncode, 0 if expected else 2, result.stderr)
