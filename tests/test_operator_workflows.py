"""Offline owner journeys and interruption gates. Never execute host commands."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts import operator_backup as backup, solo_vps_cli as cli

ROOT = Path(__file__).resolve().parents[1]


def invoke(*args):
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        code = cli.main(list(args))
    return code, output.getvalue()


class BackupTests(unittest.TestCase):
    def test_preview_existing_does_not_initialize_or_enable(self):
        with patch.object(backup.subprocess, "run") as run:
            code, text = invoke("backup", "--repository", "existing", "--schedule", "manual", "--json")
            self.assertEqual(code, 0)
            doc = json.loads(text)
            self.assertIn("backup-repository-adopt", doc["steps"])
            self.assertNotIn("backup-repository-init", doc["steps"])
            self.assertEqual(doc["steps"][-1], "backup-restore-test")
            self.assertFalse(doc["recovery_proven"])
            run.assert_not_called()

    def test_daily_follows_integrity_and_restore_without_retention(self):
        doc = backup.plan("new", "daily", True, True)
        self.assertEqual(doc["owner_checks"][-2:], ["postgres", "uploads"])
        self.assertNotIn("make backup-runtime", backup.describe(doc))
        self.assertIn("backup --run", backup.describe(doc))
        with patch("builtins.input", return_value="new daily"), patch.object(backup.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(backup.run(ROOT, doc), 0)
            steps = [c.args[0][-1] for c in run.call_args_list]
            self.assertEqual(steps, doc["steps"])
            self.assertLess(steps.index("backup-wizard-check"), steps.index("backup-tooling"))
            self.assertTrue(all("BACKUP_WIZARD=1" in item.args[0] for item in run.call_args_list))
            self.assertEqual(steps[-4:], ["backup-check", "backup-restore-test", "backup-schedule-enable",
                                          "verify-backup-runtime"])
            self.assertFalse(any("retention" in step for step in steps))

    def test_no_subprocess_without_interactive_confirmation(self):
        with patch.object(backup.subprocess, "run") as run, patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(invoke("backup", "--repository", "new", "--schedule", "daily", "--run")[0], 2)
            self.assertEqual(json.loads(invoke("backup", "--json")[1])["reason_code"], "INPUT_REQUIRED")
            with patch("builtins.input", return_value="new daily"):
                self.assertEqual(backup.run(ROOT, backup.plan("existing", "daily", False, False)), 2)
            run.assert_not_called()

    def test_restore_error_or_lost_result_stops_schedule(self):
        for failure in (1, KeyboardInterrupt()):
            def execute(cmd, **kwargs):
                if cmd[-1] == "backup-restore-test" and isinstance(failure, BaseException):
                    raise failure
                return backup.subprocess.CompletedProcess(cmd, failure if cmd[-1] == "backup-restore-test" else 0)
            with patch("builtins.input", return_value="existing daily"), patch.object(
                    backup.subprocess, "run", side_effect=execute) as run:
                self.assertEqual(backup.run(ROOT, backup.plan("existing", "daily", False, False)), 2)
                self.assertEqual(run.call_args.args[0][-1], "backup-restore-test")

    @unittest.skipUnless(os.environ.get("SOLO_VPS_TEST_ANSIBLE_PLAYBOOK"), "requires pinned ansible-playbook")
    def test_wizard_unit_gate_with_real_ansible_and_synthetic_service_states(self):
        schedule = yaml.safe_load((ROOT / "ansible/playbooks/backup-runtime.yml").read_text())[1]["tasks"][0]
        self.assertIn("backup_wizard_check", schedule["tags"])
        self.assertEqual(schedule["rescue"][0]["ansible.builtin.import_role"],
                         {"name": "operation_guard", "tasks_from": "end"})
        self.assertIn("ansible.builtin.fail", schedule["rescue"][1])
        task, = schedule["block"]
        self.assertEqual(task["register"], "solo_vps_backup_unit")
        self.assertFalse(task["changed_when"])
        self.assertFalse(task["check_mode"])
        self.assertEqual(set(task["loop"]), {"solo-vps-backup" + suffix + "." + kind
                                             for suffix in ("", "-maintenance") for kind in ("timer", "service")})
        def sample(kind, state, active="inactive", load="loaded", blocked=True, rc=0):
            return {"unit": "solo-vps-backup." + kind, "blocked": blocked,
                    "result": {"stdout_lines": ["LoadState=" + load, "ActiveState=" + active,
                                               "UnitFileState=" + state], "rc": rc}}
        samples = [
            sample("timer", "enabled"), sample("timer", "disabled", "active"),
            sample("service", "static", "activating"), sample("timer", "static"),
            sample("service", "static", blocked=False), sample("timer", "disabled", blocked=False),
            sample("timer", "", load="not-found", blocked=False, rc=4),
            sample("service", "", load="error"), sample("timer", "disabled", rc=1),
        ]
        expression = task["failed_when"].replace("item.endswith", "item.unit.endswith")
        assertion = {"name": "Check decisions without touching systemd", "loop": samples,
                     "vars": {"solo_vps_backup_unit": "{{ item.result }}"},
                     "ansible.builtin.assert": {"that": ["(" + expression + ") == item.blocked"]}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gate.yml"
            path.write_text(yaml.safe_dump([{"hosts": "localhost", "gather_facts": False, "tasks": [assertion]}]))
            result = subprocess.run([os.environ["SOLO_VPS_TEST_ANSIBLE_PLAYBOOK"], "-i", "localhost,", "-c",
                                     "local", str(path)], cwd=tmp, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout[-1200:] + result.stderr[-500:])


class DiagnosticTests(unittest.TestCase):
    def test_unregistered_brief_does_not_leak_paths_or_recommend_changes(self):
        with patch.object(cli, "load", side_effect=cli.RegistrationRequired("private-state")):
            code, text = invoke("diagnose", "--brief")
        doc = json.loads(text)
        self.assertEqual((code, doc["reason_code"]), (2, "NOT_REGISTERED"))
        self.assertTrue(doc["requires_owner"])
        self.assertFalse(doc["executable"])
        self.assertIsNone(doc["read_argv"])
        self.assertNotIn("private-state", text)
        self.assertLess(len(text.encode()), 275)

    def test_reserved_checks_controller_only(self):
        with patch.object(cli, "load", return_value={}), patch.object(cli, "journal_phase", return_value="audit"), \
                patch.object(cli, "registered_observation") as probe:
            rc, result = invoke("diagnose", "--json")
        self.assertEqual(rc, 2)
        probe.assert_not_called()
        self.assertEqual(json.loads(result)["evidence"], ["pending/audit"])
        self.assertEqual(json.loads(result)["read_argv"], ["solo-vps", "logs", "--json"])

    def test_component_health_and_drift_are_evidence_without_warning_text(self):
        from scripts.operator_next import diagnosis, agent_brief
        from scripts.operator_queries import response
        current = {"checks": {"failed": ["traefik_container"], "skipped": ["audit"]},
                   "drift": ["traefik"], "warnings": ["private-warning"],
                   "traefik": {"health": "unhealthy"}, "coolify": {"health": "healthy"}}
        doc = diagnosis(response("next", "VERSION_DRIFT"), current)
        self.assertEqual(doc["evidence"], ["drift/traefik", "failed/traefik_container", "traefik/unhealthy"])
        self.assertNotIn("private-warning", json.dumps(doc))
        self.assertEqual(agent_brief(doc)["read_argv"], ["solo-vps", "versions", "--json"])

    def test_pending_on_host_is_distinct_from_a_controller_journal(self):
        from scripts.operator_queries import response
        doc = cli.diagnosis(response("next", "PENDING_OPERATION"), {"pending_host": ["coolify_upgrade"]})
        self.assertEqual(doc["evidence"], ["target/coolify_upgrade"])
        self.assertNotIn("skipped", doc["cause"])

    def test_prepare_rechecks_the_registered_transition_and_architecture(self):
        from tests.test_operator_versions import fixture
        from datetime import datetime, timezone

        _, active, record, obs = fixture(8)
        record["source"] = self.enterContext(tempfile.TemporaryDirectory())
        target, manifest, _, _ = fixture(9)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.object(cli, "journal_phase", return_value=None), \
                patch.object(cli, "registered_manifest", return_value=active), \
                patch("scripts.operator_release.target_release", return_value=(target, manifest)), \
                patch.object(cli, "observe_registered", return_value=(obs, "https://panel.example.org")):
            plan, _ = cli.update_plan(ROOT, record, target["tag"], display=False, for_staging=True)
            self.assertEqual(plan["action"], "COOLIFY_UPGRADE")
            obs["architecture"] = "aarch64"
            with self.assertRaisesRegex(cli.PlanError, "IMAGE_IDS_UNAVAILABLE"):
                cli.update_plan(ROOT, record, target["tag"], display=False, for_staging=True)
            manifest.pop("proxy")
            with self.assertRaisesRegex(cli.PlanError, "proxy"):
                cli.update_plan(ROOT, record, target["tag"], display=False)

    def test_agent_stop_decisions_stay_compact(self):
        from scripts.operator_next import diagnosis, agent_brief, EXPLANATIONS
        from scripts.operator_queries import response
        for reason in EXPLANATIONS:
            doc = agent_brief(diagnosis(response("next", reason, ok=reason == "OK")))
            self.assertEqual(doc["requires_owner"], reason != "OK")
            self.assertFalse(doc["executable"])
            self.assertLess(len(json.dumps(doc, separators=(",", ":")).encode()), 275)
            if doc["read_argv"]:
                self.assertIn(doc["read_argv"][1], ("status", "versions", "logs"))



class StagingTests(unittest.TestCase):
    def setUp(self):
        self.record = {"source": "/unused", "release": {}}
        self.candidate = {"tag": "v0.2.9", "target_commit": "b" * 40, "action": "COOLIFY_UPGRADE",
                          "plan_id": "c" * 64}
        self.args = ["update", "--prepare", "c" * 64, "--tag", "v0.2.9"]
        self.enterContext(patch.object(cli, "installation_lock"))
        self.enterContext(patch.object(cli, "load", return_value=self.record))
        self.phase = self.enterContext(patch.object(cli, "journal_phase", return_value=None))
        self.enterContext(patch.object(cli, "update_plan", return_value=(self.candidate, {})))
        self.stage = self.enterContext(patch("scripts.prepare_source_update.prepare_candidate"))

    def test_exact_plan_stages_only_and_stops_on_concurrent_operation(self):
        with patch.object(cli, "confirmed_update") as apply:
            self.assertEqual(invoke(*self.args)[0], 0)
            self.stage.assert_called_once()
            apply.assert_not_called()
            self.phase.return_value = "audit"
            self.assertEqual(invoke(*self.args)[0], 2)
            self.stage.assert_called_once()

    def test_approval_or_source_change_cannot_select_other_checkout(self):
        self.assertEqual(invoke("update", "--prepare", "e" * 64, "--tag", "v0.2.9")[0], 2)
        self.stage.assert_not_called()
        def prepare(path, tag, release_resolver):
            release_resolver(tag)
        self.stage.side_effect = prepare
        with patch("scripts.operator_release.resolve_release", return_value={"commit": "d" * 40}):
            self.assertEqual(invoke(*self.args)[0], 2)

    def test_interruption_preserves_state_and_has_readonly_followup(self):
        self.stage.side_effect = KeyboardInterrupt()
        self.assertIn("--progress", invoke(*self.args)[1])
        self.phase.return_value = "audit"
        code, text = invoke("update", "--progress", "--tag", "v0.2.9", "--json")
        self.assertEqual((code, json.loads(text)["reason_code"]), (2, "PENDING_OPERATION"))
        self.stage.assert_called_once()


class FetchTests(unittest.TestCase):
    def test_pin_mismatch_blocks_before_clone(self):
        with patch("scripts.operator_bootstrap.resolve_release", return_value={"commit": "a" * 40}), \
                patch("scripts.prepare_source_update.git") as git:
            self.assertEqual(invoke("install", "--fetch", "--tag", "v1.2.3", "--commit", "e" * 40)[0], 2)
            git.assert_not_called()

    def test_fetch_uses_release_commit_and_removes_temporary_checkout(self):
        live = dict(repository="smisla-net/solo-vps", tag="v1.2.3", commit="a"*40)
        with patch("scripts.operator_bootstrap.target_release", return_value=(live, {})), \
                patch("scripts.prepare_source_update.git") as git, patch("scripts.operator_bootstrap.install") as install:
            self.assertEqual(invoke("install", "--fetch")[0], 0)
            self.assertEqual(git.call_args_list[0].args[-2], "https://github.com/smisla-net/solo-vps.git")
            self.assertEqual(git.call_args.args[-1], "a"*40)
            checkout, tag, pin = install.call_args.args
            self.assertEqual((tag, pin), ("v1.2.3", "a"*40))
            self.assertFalse(checkout.parent.exists())

    def test_release_without_compatible_files_preserves_the_installed_launcher(self):
        from scripts import operator_bootstrap
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            binary = home / ".local/bin/solo-vps"
            binary.parent.mkdir(parents=True)
            binary.write_text("previous")
            with patch.object(Path, "home", return_value=home), \
                    patch.object(operator_bootstrap, "verify_release", return_value={"commit": "a" * 40}), \
                    patch.object(operator_bootstrap, "read_blobs", side_effect=cli.ReleaseError("missing")):
                code, text = invoke("install", "--tag", "v0.2.9")
                self.assertEqual(code, 2)
                self.assertIn("compatible CLI bundle", text)
            self.assertEqual(binary.read_text(), "previous")
