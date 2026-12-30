"""Tests for the privacy-limited, read-only target observation interface."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.operator_observation import ObservationError, observe, parse_observation


class OperatorObservationTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "schema_version": 1,
            "observed_at": "2026-11-27T12:00:00Z",
            "managed": True,
            "managed_version": "4.7.3",
            "target_operation": {"state": "empty"},
            "pending": ["coolify_upgrade"],
            "coolify": {
                "version": "4.7.8",
                "state": "running",
                "health": "healthy",
                "image_id": "sha256:" + "a" * 64,
            },
            "traefik": {
                "version": "3.7.16",
                "state": "running",
                "health": "healthy",
                "digest": "b" * 64,
                "image_id": "sha256:" + "c" * 64,
            },
            "checks": {
                "passed": ["managed_marker", "coolify_container", "traefik_container", "target_operation_guard"],
                "failed": [],
                "skipped": ["audit"],
            },
            "warnings": ["The managed marker version and running Coolify image version differ."],
        }

    def _mock_paths(self, root):
        source = root / "source"
        callback_dir = source / "ansible/callback_plugins"
        playbook_dir = source / "ansible/playbooks"
        callback_dir.mkdir(parents=True)
        playbook_dir.mkdir()
        (callback_dir / "solo_vps_result.py").write_text("fixture")
        (source / "ansible/ansible.cfg").write_text("[defaults]\n")
        (playbook_dir / "operator-status.yml").write_text("fixture")
        config = root / "config.yml"
        config.touch()
        inventory = root / "hosts.yml"
        inventory.touch()
        (root / "toolchain").mkdir(mode=0o700)
        collections = root / "toolchain/ansible-collections"
        collections.mkdir(mode=0o700)
        executable = root / "toolchain/qa/bin/ansible-playbook"
        (root / "toolchain/qa").mkdir(mode=0o700)
        executable.parent.mkdir(mode=0o700)
        executable.touch()
        executable.chmod(0o700)
        return source, config, inventory, executable, collections

    def test_invalid_reservation_type_and_unreadable_output_are_observation_errors(self):
        with self.assertRaises(ObservationError):
            parse_observation(dict(self.payload, sentinel=dict(self.payload["coolify"], registry="docker.io"),
                                   architecture="x86_64", reboot_required=False, stable={"receipt": "private"}))
        with self.assertRaises(ObservationError):
            parse_observation({**self.payload, "target_operation": {"state": []}})
        with tempfile.TemporaryDirectory() as directory:
            paths = self._mock_paths(Path(directory))
            with patch("subprocess.run", side_effect=UnicodeError("private data")):
                with self.assertRaisesRegex(ObservationError, "^invalid target observation encoding$"):
                    observe(*paths)

    def test_parses_sanitized_observation_and_preserves_marker_runtime_drift(self):
        result = parse_observation(self.payload)
        self.assertEqual(result["runtime"]["observation"], "OBSERVED")
        self.assertEqual(result["runtime"]["expected_coolify"], "4.7.3")
        self.assertEqual(result["runtime"]["observed_coolify"], "4.7.8")
        self.assertEqual(result["pending"], ["coolify_upgrade"])
        self.assertIn("audit", result["checks"]["skipped"])

    def test_active_or_unknown_target_reservation_requires_reconciliation(self):
        for state in ("active", "unknown"):
            with self.subTest(state=state):
                payload = {
                    **self.payload,
                    "target_operation": {"state": state},
                    "checks": {
                        **self.payload["checks"],
                        "passed": ["managed_marker", "coolify_container", "traefik_container"],
                        "failed": ["target_operation_guard"],
                    },
                }
                result = parse_observation(payload)
                self.assertEqual(result["target_operation"], {"state": state})
                self.assertIn("coolify_operation_guard", result["pending"])
                self.assertIn("target_operation_guard", result["checks"]["failed"])

    def test_unknown_runtime_does_not_infer_success_from_markers(self):
        payload = {
            **self.payload,
            "coolify": {
                "version": None,
                "state": "unknown",
                "health": "unknown",
                "image_id": None,
            },
            "checks": {
                "passed": ["managed_marker", "traefik_container"],
                "failed": [],
                "skipped": ["coolify_container", "audit"],
            },
            "warnings": [
                "The managed marker version and running Coolify image version differ.",
                "The Coolify container could not be observed as running with an allowlisted image.",
            ],
        }
        result = parse_observation(payload)
        self.assertEqual(result["runtime"]["observation"], "UNKNOWN")
        self.assertIsNone(result["runtime"]["observed_coolify"])
        self.assertEqual(result["runtime"]["traefik"]["observed_version"], "3.7.16")

    def test_rejects_unexpected_fields_warning_and_timestamp(self):
        with self.assertRaises(ObservationError):
            parse_observation({**self.payload, "stdout": "token=private"})
        with self.assertRaises(ObservationError):
            parse_observation({**self.payload, "warnings": ["token=private"]})
        with self.assertRaises(ObservationError):
            parse_observation({**self.payload, "observed_at": "malicious-token"})

    def test_uses_only_callback_json_and_shipped_playbook(self):
        stdout = "PLAY RECAP secret=hidden\nSOLO_VPS_OBSERVATION_JSON=" + json.dumps(self.payload)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = self._mock_paths(root)
            source, config, inventory, executable, collections = paths
            completed = subprocess.CompletedProcess(["ansible-playbook"], 0, stdout, "private stderr")
            agent_path = root / "ssh-agent.sock"
            with socket.socket(socket.AF_UNIX) as agent:
                agent.bind(str(agent_path))
                with patch.dict(os.environ, {"SSH_AUTH_SOCK": str(agent_path), "AWS_SECRET_ACCESS_KEY": "private"}):
                    with patch("scripts.operator_observation.subprocess.run", return_value=completed) as run:
                        result = observe(source, config, inventory, executable, collections)
        self.assertEqual(result["runtime"]["observation"], "OBSERVED")
        self.assertEqual(result["runtime"]["observed_coolify"], "4.7.8")
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(run.call_args.args[0][0], str(executable))
        self.assertEqual(run.call_args.args[0][-1], str(source / "ansible/playbooks/operator-status.yml"))
        self.assertNotIn("--extra-vars", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["env"]["ANSIBLE_STDOUT_CALLBACK"], "solo_vps_result")
        self.assertEqual(run.call_args.kwargs["env"]["SSH_AUTH_SOCK"], str(agent_path))
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", run.call_args.kwargs["env"])

    def test_refuses_symlinked_runtime_and_world_writable_parent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, config, inventory, executable, collections = self._mock_paths(root)
            alias = root / "ansible-playbook"
            alias.symlink_to(executable)
            with self.assertRaises(ObservationError):
                observe(source, config, inventory, alias, collections)

            unsafe = root / "unsafe"
            unsafe.mkdir(mode=0o700)
            executable = unsafe / "ansible-playbook"
            executable.touch()
            executable.chmod(0o700)
            unsafe.chmod(0o777)
            with self.assertRaises(ObservationError):
                observe(source, config, inventory, executable, collections)

    def test_traefik_digest_uses_canonical_sha256_prefix(self):
        result = parse_observation(self.payload)
        self.assertEqual(result["runtime"]["traefik"]["digest"], "sha256:" + "b" * 64)

    def test_version_probe_rejects_unexpected_registry_or_reboot_values(self):
        agent = {**self.payload["coolify"], "registry": "docker.io", "version": "1.1.5"}
        payload = dict(self.payload, sentinel=agent, reboot_required=None, architecture="x86_64")
        self.assertIsNone(parse_observation(payload)["reboot_required"])
        for invalid in (dict(payload, reboot_required=1), dict(payload, architecture="PRIVATE"),
                        dict(payload, sentinel=dict(agent, registry="PRIVATE")),
                        dict(payload, sentinel=dict(agent, extra="PRIVATE")), dict(self.payload, sentinel=agent)):
            with self.assertRaises(ObservationError):
                parse_observation(invalid)

    def test_nonzero_exit_preserves_observation_and_adds_generic_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = self._mock_paths(root)
            source, config, inventory, executable, collections = paths
            completed = subprocess.CompletedProcess(
                ["ansible-playbook"], 2,
                "SOLO_VPS_OBSERVATION_JSON=" + json.dumps(self.payload) + "\n",
                "private error details",
            )
            with patch("scripts.operator_observation.subprocess.run", return_value=completed):
                result = observe(source, config, inventory, executable, collections)
        self.assertEqual(result["runtime"]["observation"], "OBSERVED")
        self.assertTrue(result["checks"]["failed"])
        self.assertEqual(result["warnings"][-1], "Target observation ended before all read-only checks completed.")
        self.assertNotIn("private error details", json.dumps(result))

    def test_timeout_returns_unknown_without_exposing_command_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = self._mock_paths(root)
            source, config, inventory, executable, collections = paths

            def timeout(*args, **kwargs):
                raise subprocess.TimeoutExpired(args[0], timeout=3, output=b"secret-token")

            with patch("scripts.operator_observation.subprocess.run", side_effect=timeout):
                result = observe(source, config, inventory, executable, collections, timeout=3)
        self.assertEqual(result["runtime"]["observation"], "UNKNOWN")
        self.assertNotIn("secret-token", json.dumps(result))

    def test_pinned_ansible_e2e_reads_marker_and_running_container(self):
        source_root = Path(__file__).resolve().parents[1]
        runtime = Path(
            os.environ.get(
                "SOLO_VPS_ANSIBLE_PLAYBOOK",
                str(Path(sys.executable).with_name("ansible-playbook")),
            )
        )
        if not runtime.is_file():
            self.skipTest("requires the pinned Ansible runtime")
        collections = Path(os.environ.get("ANSIBLE_COLLECTIONS_PATH", ""))
        if not collections.is_dir():
            self.skipTest("requires the pinned Ansible collection directory")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, config, inventory, _, _ = self._mock_paths(root)
            library = source / "ansible/library"
            library.mkdir(mode=0o700)
            module_text = (
                source_root / "ansible/library/solo_vps_operation_guard.py"
            ).read_text()
            module_text = module_text.replace(
                'DEFAULT_PATH = "/var/lib/solo-vps/operation-guard/reservation.json"',
                f'DEFAULT_PATH = "{root / "operation-guard/reservation.json"}"',
            )
            module_text = module_text.replace("owner_uid: int = 0", f"owner_uid: int = {os.geteuid()}")
            module_text = module_text.replace('Path("/etc/machine-id").read_bytes()', 'b"5"*32')
            self.assertEqual(module_text.count("platform.freedesktop_os_release()"), 1)

            module_utils = source / "ansible/module_utils"
            module_utils.mkdir(mode=0o700)
            for name in ("guard", "setup", "stable"):
                shutil.copy(source_root / f"ansible/module_utils/solo_vps_{name}.py", module_utils)
            target = module_utils / "solo_vps_stable.py"
            stable_text = target.read_text().replace("/etc/machine-id", str(root / "machine")).replace(
                "/etc/ssh/ssh_host_ed25519_key.pub", str(root / "host.pub"))
            self.assertEqual(stable_text.count("platform.freedesktop_os_release()"), 1)

            def guest_release(version, codename, distro="ubuntu", *, recovery_release=None):
                # Both the observer and the recovered lease inspect the guest.
                # Neither should see the OS running the test controller.
                release = dict(ID=distro, VERSION_ID=version, VERSION_CODENAME=codename)
                (library / "solo_vps_operation_guard.py").write_text(
                    module_text.replace("platform.freedesktop_os_release()", repr(release)))
                target.write_text(stable_text.replace("platform.freedesktop_os_release()",
                                                       repr(recovery_release or release)))

            guest_release("24.04", "noble")
            (root / "machine").write_bytes(b"5"*32)
            (root / "host.pub").write_bytes(b"ssh-ed25519 fixture")
            (source / "ansible/ansible.cfg").write_text("[defaults]\nlibrary = library\nmodule_utils = module_utils\n")
            shutil.copy(
                source_root / "ansible/callback_plugins/solo_vps_result.py",
                source / "ansible/callback_plugins/solo_vps_result.py",
            )
            playbook_text = (source_root / "ansible/playbooks/operator-status.yml").read_text()
            playbook_text = playbook_text.replace("  become: true", "  become: false")
            playbook_text = playbook_text.replace("info.st_uid != 0", "info.st_uid != os.geteuid()")
            playbook_text = playbook_text.replace(
                "/data/coolify/.solo-vps-managed", str(root / "managed-marker")
            ).replace(
                "/data/coolify/.solo-vps-installing", str(root / "install-pending")
            ).replace(
                "/data/coolify/.solo-vps-install-configured", str(root / "install-configured")
            ).replace(
                "/data/coolify/.solo-vps-upgrading", str(root / "upgrade-pending")
            ).replace(
                "/run/reboot-required", str(root / "reboot-required")
            ).replace(
                "/usr/bin/docker", str(root / "docker")
            )
            (source / "ansible/playbooks/operator-status.yml").write_text(playbook_text)
            (root / "managed-marker").write_text(
                "managed_by=solo-vps\ncoolify_version=4.7.8\n"
            )
            (root / "managed-marker").chmod(0o600)
            (root / "reboot-required").touch()
            docker = root / "docker"
            docker.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = image ]; then\n"
                "  printf '%s\\n' '[{\"Config\":{\"Labels\":{\"org.opencontainers.image.version\":\"v3.7.16\"}},\"RepoDigests\":[\"docker.io/library/traefik@sha256:" + "b" * 64 + "\"]}]'\n"
                "  exit 0\n"
                "fi\n"
                "case \"$5\" in\n"
                "  coolify) printf '%s\\n' 'docker.io/coollabsio/coolify:4.7.8|running|healthy|sha256:" + "a" * 64 + "' ;;\n"
                "  coolify-sentinel) printf '%s\\n' 'coollabsio/sentinel:1.1.5|running|healthy|sha256:" + "e" * 64 + "' ;;\n"
                "  coolify-proxy) printf '%s\\n' 'traefik:v3.7.16@sha256:" + "b" * 64 + "|running|healthy|sha256:" + "c" * 64 + "' ;;\n"
                "esac\n"
            )
            docker.chmod(0o700)
            inventory.write_text(
                "all:\n  hosts:\n    local:\n      ansible_connection: local\n"
            )

            result = observe(source, config, inventory, runtime, collections)
            self.assertEqual(result["runtime"]["observation"], "OBSERVED")
            self.assertEqual(result["managed_version"], "4.7.8")
            self.assertEqual(result["runtime"]["observed_coolify"], "4.7.8")
            self.assertEqual(result["runtime"]["state"], "running")
            self.assertEqual(result["runtime"]["health"], "healthy")
            self.assertEqual(result["runtime"]["traefik"]["observed_version"], "3.7.16")
            self.assertEqual(result["runtime"]["traefik"]["digest"], "sha256:" + "b" * 64)
            self.assertEqual(result["runtime"]["image_id"], "sha256:" + "a" * 64)
            self.assertEqual(result["sentinel"]["registry"], "docker.io")
            self.assertEqual(result["sentinel"]["version"], "1.1.5")
            self.assertEqual(result["sentinel"]["image_id"], "sha256:" + "e" * 64)
            self.assertTrue(result["reboot_required"])
            self.assertIn(result["architecture"], ("x86_64", "aarch64", "other"))
            (root / "reboot-required").unlink()

            base = {"version": "4.7.10", "artifacts": {"compose": "sha256:" + "f" * 64},
                    "manifest_sha256": "c" * 64}

            def probe():
                return observe(source, config, inventory, runtime, collections, stable_base=base)

            self.assertNotIn("stable", probe())
            guard = root / "operation-guard"
            guard.mkdir(mode=0o700)
            (guard / ".reservation.json.lock").touch(mode=0o600)
            session = {"installation_id": "d" * 32, "identity": {
                "coolify": base["version"], "manifest": base["manifest_sha256"], "ubuntu": "24.04",
                "machine": hashlib.sha256(b"5"*32).hexdigest()}}
            history = {"schema_version": 1, "session": session, "completed": "platform", "pending": None,
                       "verification": {"reason_code": "OK", "checked_at": "2026-12-17T00:00:00Z"}}
            receipt = {"schema": 1, "version": "4.7.11", "digest": "sha256:" + "9" * 64,
                       "image_id": "sha256:" + "a" * 64, "commit": "3" * 40, "plan_id": "4" * 64,
                       "installation": session["installation_id"], "artifacts": base["artifacts"],
                       "checkpoint": "private-checkpoint"}

            def private(name, value):
                (guard / name).write_text(json.dumps(value))
                (guard / name).chmod(0o600)

            private("setup.json", history)
            private("stable.json", receipt)
            docker.write_text(docker.read_text().replace("4.7.8", "4.7.11@" + receipt["digest"]))
            (root / "managed-marker").write_text("managed_by=solo-vps\ncoolify_version=4.7.11\n")
            before = {p: p.read_bytes() for p in guard.iterdir()}
            verified = probe()
            self.assertEqual(verified["stable"], "verified")
            self.assertEqual(before, {p: p.read_bytes() for p in guard.iterdir()})
            guest_release("26.04", "resolute")
            self.assertEqual(probe()["stable"], "invalid")
            session["identity"]["ubuntu"] = "26.04"
            private("setup.json", history)
            self.assertEqual(probe()["stable"], "verified")
            guest_release("26.04", "noble")
            self.assertEqual(probe()["stable"], "invalid")
            guest_release("13", "trixie", "debian")
            session["identity"]["system"] = dict(schema="solo-vps.system.v1", distribution="debian",
                                                 version="13", codename="trixie", architecture="amd64")
            private("setup.json", history)
            self.assertEqual(probe()["stable"], "invalid")
            del session["identity"]["ubuntu"]
            private("setup.json", history)
            self.assertEqual(probe()["stable"], "verified")
            guest_release("13", "bookworm", "debian")
            self.assertEqual(probe()["stable"], "invalid")
            del session["identity"]["system"]
            guest_release("24.04", "noble")
            session["identity"]["ubuntu"] = "24.04"
            private("setup.json", history)
            for field in ("installation", "checkpoint", "plan_id", "digest"):
                self.assertNotIn(receipt[field], json.dumps(verified))
            for key, bad in (("digest", "sha256:" + "8" * 64), ("image_id", "sha256:" + "7" * 64),
                             ("installation", "a" * 32), ("artifacts", {}), ("schema", True)):
                with self.subTest(field=key):
                    private("stable.json", dict(receipt, **{key: bad}))
                    self.assertEqual(probe()["stable"], "invalid")
            private("stable.json", receipt)
            private("setup.json", dict(history, session=dict(session, identity=dict(session["identity"], machine="0" * 64))))
            self.assertEqual(probe()["stable"], "invalid")
            private("setup.json", history)
            private("stable-job.json", {"phase": "reserved", "id": "4" * 64, "predecessor": None})
            interrupted = probe()
            self.assertEqual(interrupted["target_operation"], {"state": "empty"})
            self.assertEqual(interrupted["pending"], ["coolify_upgrade"])
            self.assertNotIn("stable", interrupted)
            self.assertNotIn("stable", observe(source, config, inventory, runtime, collections))

            from scripts import operator_recovery as recovery
            for name in ("setup.json", "stable.json", "stable-job.json"):
                (guard / name).unlink()
            origin = recovery.stable.ORIGIN
            plan = dict(identity=dict(session["identity"], host_key=hashlib.sha256(b"fixture").hexdigest()),
                        origin=dict(origin, image_id=origin["digest"], artifacts=base["artifacts"]),
                        admin="operator", domain="panel.example.com", host="192.0.2.2", edge="direct", connector=None,
                        archive="7"*64, runtime="4"*64, source="a"*64, controller="e"*64)
            private("recovered.json", dict(schema=1, installation_id="b"*32, plan=plan, plan_id=recovery.proof(plan)))
            docker.write_text(docker.read_text().replace(receipt["digest"], origin["digest"]).replace(
                receipt["image_id"], origin["digest"]))
            self.assertEqual(probe()["stable"], "verified")
            guest_release("24.04", "noble", recovery_release=dict(
                ID="ubuntu", VERSION_ID="26.04", VERSION_CODENAME="resolute"))
            self.assertEqual(probe()["stable"], "invalid")
            guest_release("26.04", "resolute")
            self.assertEqual(probe()["stable"], "invalid")
            plan["identity"]["ubuntu"] = "26.04"
            private("recovered.json", dict(schema=2, installation_id="b"*32, plan=plan, plan_id=recovery.proof(plan)))
            self.assertEqual(probe()["stable"], "verified")
            guest_release("13", "trixie", "debian")
            self.assertEqual(probe()["stable"], "invalid")
            del plan["identity"]["ubuntu"]
            plan["identity"]["system"] = dict(schema="solo-vps.system.v1", distribution="debian",
                                              version="13", codename="trixie", architecture="amd64")
            private("recovered.json", dict(schema=2, installation_id="b"*32, plan=plan, plan_id=recovery.proof(plan)))
            self.assertEqual(probe()["stable"], "verified")
            (root / "host.pub").write_bytes(b"ssh-ed25519 changed")
            self.assertEqual(probe()["stable"], "invalid")

            docker.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = image ]; then\n"
                "  printf '%s\\n' '[{\"Config\":{\"Labels\":{\"org.opencontainers.image.version\":\"v3.7.20\"}},\"RepoDigests\":[\"docker.io/library/traefik@sha256:" + "d" * 64 + "\"]}]'\n"
                "  exit 0\n"
                "fi\n"
                "case \"$5\" in\n"
                "  coolify) printf '%s\\n' 'attacker.invalid/coolify:4.7.8|running|healthy|sha256:" + "a" * 64 + "' ;;\n"
                "  coolify-proxy) printf '%s\\n' 'traefik:v3.7|running|healthy|sha256:" + "c" * 64 + "' ;;\n"
                "esac\n"
            )
            result = observe(source, config, inventory, runtime, collections)
            self.assertEqual(result["runtime"]["traefik"]["observed_version"], "3.7.20")
            self.assertIsNone(result["sentinel"]["version"])
            self.assertFalse(result["reboot_required"])
            self.assertEqual(result["runtime"]["traefik"]["digest"], "sha256:" + "d" * 64)
            self.assertEqual(result["runtime"]["observation"], "UNKNOWN")
            self.assertIsNone(result["runtime"]["observed_coolify"])
            self.assertIn(
                "The Coolify container could not be observed as running with an allowlisted image.",
                result["warnings"],
            )



if __name__ == "__main__":
    unittest.main()
