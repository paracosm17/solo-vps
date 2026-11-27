"""Operator commands run outside the source checkout and preserve legacy state."""

from __future__ import annotations

import contextlib
from copy import deepcopy
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts import solo_vps_cli as cli
from tests.test_operator_update import matching_release_fixture

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
RELEASE = dict(
    tag="v0.2.8",
    commit=SHA,
    manifest_sha256="b" * 64,
    fingerprint="sha256:" + "c" * 64,
    coolify_version="4.7.8",
)


class OperatorCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "nonstandard data"
        self.source = self.tmp / "detached checkout"
        self.source.mkdir()
        self.cfg = self.tmp / "config.yml"
        self.inv = self.tmp / "hosts.yml"
        shutil.copyfile(ROOT / "config/config.example.yml", self.cfg)
        self.inv.write_text(
            "all:\n  hosts:\n    target:\n      ansible_host: 203.0.113.10\n      ansible_user: ops\n"
        )
        env = patch.dict(
            os.environ,
            {"SOLO_VPS_DATA_DIR": str(self.data), "CONFIG": str(self.cfg), "INVENTORY": str(self.inv)},
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)
        self.registration = ["register", "--source", str(self.source), "--tag", "v0.2.8"]
        self.file = self.data / "state/cli/installation.json"

    def call(self, args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.main(args)
        return rc, out.getvalue()

    def registered(self):
        with patch.object(cli, "verify_release", return_value=RELEASE):
            rc, msg = self.call(self.registration)
        self.assertEqual(0, rc, msg)
        return json.loads(self.file.read_text())

    def test_registration_retry_preserves_identity_config_and_first_report(self):
        before = self.cfg.read_bytes(), self.inv.read_bytes()
        first = self.registered()
        first_report = self.call(["logs"])
        second = self.registered()
        self.assertEqual(first, second)
        self.assertEqual(first_report, self.call(["logs"]))
        self.assertEqual((self.cfg.read_bytes(), self.inv.read_bytes()), before)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)
        self.assertNotIn("203.0.113.", first_report[1])
        self.assertEqual(first_report[0], 0)

    def test_inconsistent_target_blocks_before_writes(self):
        self.inv.write_text(self.inv.read_text().replace("203.0.113.10", "203.0.113.11"))
        with patch.object(cli, "verify_release", return_value=RELEASE):
            self.assertEqual(self.call(self.registration)[0], 2)
        self.assertFalse(self.data.exists())

    def test_retargeted_inventory_never_contacts_another_host(self):
        self.registered()
        self.inv.write_text(self.inv.read_text().replace("203.0.113.10", "203.0.113.11"))
        with patch.object(cli, "observe") as observation:
            self.assertEqual(self.call(["status"])[0], 2)
        observation.assert_not_called()

    def test_observation_uses_only_its_private_validated_inventory_snapshot(self):
        host_vars = self.tmp / "host_vars"
        host_vars.mkdir()
        (host_vars / "target.yml").write_text("ansible_port: 2223\n")
        self.inv.write_text(self.inv.read_text() + "      ansible_port: 2222\n")
        self.inv.write_text(self.inv.read_text() + "      ansible_ssh_private_key_file: ~/.ssh/operator key\n")
        self.registered()
        _, _, _, observation = matching_release_fixture()
        original = self.inv.read_bytes()
        staged_inventory = None

        def inspect_snapshot(source, config, inventory, playbook, collections):
            nonlocal staged_inventory
            staged_inventory = inventory
            self.inv.write_bytes(original.replace(b"203.0.113.10", b"203.0.113.11"))
            try:
                self.assertNotEqual(inventory, self.inv)
                self.assertNotEqual(inventory.parent, self.inv.parent)
                self.assertEqual(inventory.stat().st_mode & 0o777, 0o600)
                self.assertEqual(inventory.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(yaml.safe_load(inventory.read_text()), {
                    "all": {"hosts": {"solo_vps": {
                        "ansible_host": "203.0.113.10",
                        "ansible_user": "ops",
                        "ansible_connection": "ssh",
                        "ansible_port": 2222,
                        "ansible_ssh_private_key_file": "~/.ssh/operator key",
                    }}},
                })
            finally:
                self.inv.write_bytes(original)
            return observation

        with patch.object(cli, "observe", side_effect=inspect_snapshot):
            self.assertEqual(cli.observe_registered(json.loads(self.file.read_bytes()))[0], observation)
        self.assertFalse(staged_inventory.parent.exists())

    def test_read_only_commands_from_unrelated_directory_create_no_state(self):
        for command in ("status", "logs"):
            result = subprocess.run(
                [str(ROOT / "bin/solo-vps"), command], cwd=self.tmp, capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("register", result.stderr)
        self.assertFalse(self.data.exists())

    def test_installer_uses_pinned_blobs_and_survives_checkout_removal(self):
        from scripts import operator_bootstrap

        home = self.tmp / "home"
        home.mkdir(mode=0o700)
        home_path = patch.dict(os.environ, {"HOME": str(home)})
        with (
            home_path,
            patch.object(operator_bootstrap, "verify_release", return_value=RELEASE),
            patch.object(
                operator_bootstrap,
                "read_blobs",
                side_effect=lambda source, rev, files: {file: (ROOT / file).read_bytes() for file in files},
            ),
        ):
            for _ in range(2):
                self.assertEqual(self.call(["install", "--tag", "v1.0.0", "--commit", SHA])[0], 0)
            binary = home / ".local/bin/solo-vps"
            shutil.rmtree(self.source)
            run = subprocess.run([str(binary), "status"], cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("register", run.stderr)

    def test_installer_preserves_existing_foreign_command(self):
        from scripts import operator_bootstrap

        home = self.tmp / "home"
        bindir = home / ".local/bin"
        bindir.mkdir(parents=True)
        binary = bindir / "solo-vps"
        binary.write_text("existing command")
        with (
            patch.dict(os.environ, {"HOME": str(home)}),
            patch.object(operator_bootstrap, "verify_release", return_value=RELEASE),
        ):
            self.assertEqual(self.call(["install", "--tag", "v1.0.0", "--commit", SHA])[0], 2)
        self.assertEqual(binary.read_text(), "existing command")

    def test_status_marks_drift_offline_without_changing_registration(self):
        self.registered()
        before = self.file.read_bytes()
        drift = {
            "runtime": {"observation": "OBSERVED", "observed_coolify": "4.7.3", "health": "healthy"},
            "observed_at": "2020-01-01T00:00:00Z",
            "managed": True,
            "managed_version": "4.7.8",
            "pending": [],
            "warnings": [],
        }
        with (
            patch.object(cli, "verify_release", side_effect=AssertionError("offline boundary")),
            patch.object(cli, "registered_manifest", return_value=matching_release_fixture()[0]),
            patch.object(cli, "observe", return_value=drift),
        ):
            rc, output = self.call(["status"])
        self.assertEqual(rc, 2)
        for field in ("4.7.8", "4.7.3", "DRIFT", "STALE"):
            self.assertIn(field, output)
        self.assertEqual(before, self.file.read_bytes())

    def test_malformed_record_has_bounded_diagnostic(self):
        self.registered()
        data = json.loads(self.file.read_text())
        del data["pending_operation_id"]
        self.file.write_text(json.dumps(data))
        rc, message = self.call(["status"])
        self.assertEqual(rc, 2)
        self.assertIn("invalid installation record", message)

    def test_status_fails_closed_on_pending_or_incomplete_live_checks(self):
        manifest, _, _, observed = matching_release_fixture()
        record = self.registered()
        observed["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        observed["checks"]["passed"] = ["managed_marker", "coolify_container", "traefik_container"]
        for condition in (
            "healthy",
            "proxy",
            "pending",
            "controller",
            "failed",
            "unidentified",
            "proxy_drift",
        ):
            observation, installation = deepcopy(observed), deepcopy(record)
            if condition == "proxy":
                observation["runtime"]["traefik"]["state"] = "exited"
            if condition == "pending":
                observation["pending"] = ["coolify_upgrade"]
            if condition == "controller":
                installation["pending_operation_id"] = "a" * 32
            if condition == "failed":
                observation["checks"]["failed"] = ["target_connection"]
            if condition == "unidentified":
                observation["runtime"]["traefik"]["digest"] = None
            if condition == "proxy_drift":
                observation["runtime"]["traefik"]["observed_version"] = "3.7.20"
            with (
                self.subTest(condition=condition),
                patch.object(cli, "load", return_value=installation),
                patch.object(cli, "registered_manifest", return_value=manifest),
                patch.object(cli, "observe", return_value=observation),
            ):
                rc, message = self.call(["status"])
                self.assertEqual(rc, 0 if condition == "healthy" else 2, message)
                if condition == "proxy_drift":
                    self.assertIn("DRIFT", message)
                    self.assertIn("3.7.16", message)

    def test_approved_no_op_reobserves_and_reports_without_selecting_new_source(self):
        manifest, target, _, observed = matching_release_fixture()
        self.registered()
        record = json.loads(self.file.read_text())
        record["release"] = target
        self.file.write_text(json.dumps(record))
        before = self.file.read_bytes()
        observed["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with (
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
            patch.object(cli, "observe", return_value=observed) as observer,
        ):
            rc, message = self.call(["update", "--plan"])
            self.assertEqual(rc, 0, message)
            self.assertIn(observed["observed_at"], message)
            self.assertIn(observed["runtime"]["traefik"]["digest"], message)
            plan_id = message.split("Plan ID: ")[1].splitlines()[0]
            previous_report = self.call(["logs"])
            self.assertEqual(self.call(["update", "--approve-plan", "0" * 64])[0], 2)
            self.assertEqual(previous_report, self.call(["logs"]))
            observer.reset_mock()
            self.assertEqual(self.call(["update", "--approve-plan", plan_id])[0], 0)
            observer.assert_called_once()
            self.assertIn("NO_OP", self.call(["logs"])[1])
        self.assertEqual(before, self.file.read_bytes())

    def test_newer_schema_preserved(self):
        self.registered()
        before = '{"schema_version":2,"future":true}'
        self.file.write_text(before)
        for args in (self.registration, ["status"], ["logs"]):
            self.assertEqual(self.call(args)[0], 2)
            self.assertEqual(before, self.file.read_text())

    def test_unknown_journal_preserved_without_planning_or_writing_a_report(self):
        self.registered()
        previous_report = self.call(["logs"])
        journal = self.file.with_name("operation-journal.json")
        journal.write_text('{"schema_version": 17}')
        journal.chmod(0o600)
        with patch.object(cli, "observe") as observer:
            rc, message = self.call(["update", "--plan"])
        self.assertEqual(rc, 2)
        self.assertIn("schema 17", message)
        observer.assert_not_called()
        self.assertEqual(previous_report, self.call(["logs"]))
        self.assertEqual('{"schema_version": 17}', journal.read_text())

    def test_source_change_after_fresh_consent_records_a_block_before_switching(self):
        manifest, target, _, obs = matching_release_fixture()
        self.registered()
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        target = {**target, "tag": "v0.2.9"}
        previous_report = self.call(["logs"])
        previous_record = self.file.read_bytes()
        with (
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
            patch.object(cli, "observe", return_value=obs),
        ):
            rc, output = self.call(["update", "--plan"])
            self.assertEqual(rc, 0, output)
            self.assertIn("SOURCE_ONLY", output)
            approval = output.split("Plan ID: ")[1].strip()
            rc, output = self.call(["update", "--approve-plan", approval])
        self.assertEqual(rc, 2)
        self.assertIn("guarded target executor", output)
        self.assertEqual(self.file.read_bytes(), previous_record)
        report = self.call(["logs"])[1]
        self.assertNotEqual(report, previous_report[1])
        self.assertIn("BLOCKED", report)
        self.assertIn("target_reservation", report)
        self.assertIn("Host change: NOT_STARTED", report)

    def test_inventory_retargeted_during_observation_invalidates_plan(self):
        manifest, target, _, obs = matching_release_fixture()
        self.registered()
        record = json.loads(self.file.read_bytes())
        record["release"] = target
        self.file.write_text(json.dumps(record))
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def retarget(*args):
            self.inv.write_text(self.inv.read_text().replace("203.0.113.10", "203.0.113.11"))
            return obs

        with (
            patch.object(cli, "observe", side_effect=retarget),
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
        ):
            rc, message = self.call(["update", "--plan"])
        self.assertEqual(rc, 2)
        self.assertNotIn("Plan ID:", message)

    def test_symlinked_config_rejected(self):
        link = self.tmp / "alias"
        link.symlink_to(self.cfg)
        with (
            patch.dict(os.environ, {"CONFIG": str(link)}),
            patch.object(cli, "verify_release", return_value=RELEASE),
        ):
            self.assertEqual(self.call(self.registration)[0], 2)
        self.assertFalse(self.data.exists())
