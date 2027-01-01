"""Operator commands run outside the source checkout and preserve legacy state."""

from __future__ import annotations

import base64
import contextlib
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts import solo_vps_cli as cli
from scripts.operator_journal import OperationJournal
from tests.test_operator_update import V028_PLAN_MANIFEST, matching_release_fixture

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40
RELEASE = dict(
    tag="v0.2.8",
    commit=SHA,
    manifest_sha256="b" * 64,
    fingerprint="sha256:" + "c" * 64,
    coolify_version="4.7.8",
)
ED25519_WIRE_HEADER = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"


def host_key(byte):
    raw = ED25519_WIRE_HEADER + byte * 32
    key = base64.b64encode(raw).decode("ascii")
    return key, raw_fingerprint(raw)


def raw_fingerprint(raw):
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")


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

    def pin_options(self, byte=b"k", *, host=None, port=None):
        key, fingerprint = host_key(byte)
        key_path = self.tmp / "host key.pub"
        key_path.write_text(f"ssh-ed25519 {key} provider console export\n")
        args = ["--host-public-key", str(key_path), "--confirm-host-key", fingerprint]
        if host is not None:
            args.extend(["--connect-host", host])
        if port is not None:
            args.extend(["--connect-port", str(port)])
        return args

    def test_enrolling_a_host_pin_preserves_registration_and_history(self):
        original = self.registered()
        prior_report = self.call(["logs"])
        args = self.pin_options(host="2001:0DB8:0::10", port=2222)
        with patch.object(cli, "verify_release", return_value=RELEASE), patch.object(cli, "observe") as observe:
            rc, msg = self.call(self.registration + args)
            self.assertEqual(rc, 0, msg)
            key, fingerprint = host_key(b"k")
            result = json.loads(self.file.read_bytes())
            self.assertEqual(result, {
                **original,
                "ssh_host_pin": {"host": "2001:db8::10", "port": 2222, "key": key, "fingerprint": fingerprint},
            })
            saved = self.file.read_bytes()
            self.assertEqual(self.call(self.registration + self.pin_options(host="2001:db8::10", port=2222))[0], 0)
            self.assertEqual(self.call(self.registration)[0], 0)
            for byte, host, port in (
                (b"z", "2001:db8::10", 2222),
                (b"k", "2001:db8::11", 2222),
                (b"k", "2001:db8::10", 2223),
            ):
                changed = self.pin_options(byte, host=host, port=port)
                rc, msg = self.call(self.registration + changed)
                self.assertEqual(rc, 2, msg)
                self.assertIn("pin", msg)
            observe.assert_not_called()
        self.assertEqual(self.file.read_bytes(), saved)
        self.assertEqual(self.call(["logs"]), prior_report)

    def test_host_pin_requires_confirmed_ed25519_key_and_literal_endpoint_before_registration(self):
        args = self.pin_options()
        path = Path(args[1])
        key, fingerprint = host_key(b"k")
        valid_line = f"ssh-ed25519 {key}\n"
        malformed_keys = (
            "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n",
            f"server.example ssh-ed25519 {key}\n",
            f"ssh-ed25519-cert-v01@openssh.com {key}\n",
            f"ssh-ed25519 {key}\n{valid_line}",
            f"ssh-ed25519 {key} hidden\x00content\n",
        )
        invalid = [(valid_line, item) for item in (
            args[:2], args[2:], ["--connect-host", "example.com"], ["--connect-port", "22"],
            [*args[:-1], fingerprint + "="], [*args[:-1], host_key(b"z")[1]],
            *(args + [f"--connect-host={host}"] for host in (
                "user@example.com", "ssh://example.com", "[::1]", "::1%eth0", "host/path",
                "-host", "bad..example", "bad_host", "127.1", "999.999.999.999",
                "host\nlocalhost", "{{remote}}",
            )),
            *(args + ["--connect-port", port] for port in ("0", "65536")),
        )] + [(line, args) for line in malformed_keys]
        for raw in (
            ED25519_WIRE_HEADER + b"x" * 31,
            ED25519_WIRE_HEADER + b"x" * 33,
            ED25519_WIRE_HEADER[:-1] + b"\x1f" + b"x" * 32,
            ED25519_WIRE_HEADER.replace(b"ed25519", b"zzzzzzz") + b"x" * 32,
        ):
            line = f"ssh-ed25519 {base64.b64encode(raw).decode()}\n"
            invalid.append((line, [*args[:-1], raw_fingerprint(raw)]))
        with patch.object(cli, "verify_release", return_value=RELEASE) as verify:
            for content, pin_args in invalid:
                with self.subTest(content=content, args=pin_args):
                    path.write_text(content)
                    rc, msg = self.call(self.registration + pin_args)
                    self.assertEqual(rc, 2, msg)
                    self.assertFalse(self.data.exists())
            verify.assert_not_called()

    def test_pending_operation_blocks_enrolling_a_host_pin(self):
        self.registered()
        record = json.loads(self.file.read_bytes())
        record["pending_operation_id"] = "d" * 32
        self.file.write_text(json.dumps(record))
        before = self.file.read_bytes()
        with patch.object(cli, "verify_release", return_value=RELEASE):
            rc, msg = self.call(self.registration + self.pin_options())
        self.assertEqual(rc, 2, msg)
        self.assertIn("pending", msg)
        self.assertEqual(self.file.read_bytes(), before)

    def test_journal_created_before_pending_pointer_blocks_enrollment(self):
        record = self.registered()
        journal = OperationJournal(self.file.parent, record["installation_id"])
        started = journal.begin(
            operation_id="a" * 32, pending_operation_id=None,
            source_commit=SHA, source_environment="b" * 64,
            target_commit="c" * 40, target_environment="d" * 64,
            release_fingerprint="e" * 64, expected_from="4.7.8", expected_to="4.7.9",
            checkpoint_id="f" * 32, plan_id="0" * 64,
        )
        with patch.object(cli, "verify_release", return_value=RELEASE):
            rc, msg = self.call(self.registration + self.pin_options())
        self.assertEqual(rc, 2, msg)
        self.assertIn("pending", msg)
        self.assertEqual(json.loads(self.file.read_bytes()), record)
        self.assertEqual(journal.read(), started)

    def test_pinned_observation_enforces_pin_with_private_transport_inputs(self):
        self.inv.write_text(self.inv.read_text() + "      ansible_ssh_private_key_file: ~/.ssh/operator key\n")
        args = self.pin_options(host="LOCALHOST", port=2222)
        with patch.object(cli, "verify_release", return_value=RELEASE):
            rc, msg = self.call(self.registration + args)
        self.assertEqual(rc, 0, msg)
        record = json.loads(self.file.read_bytes())
        self.assertEqual(record["ssh_host_pin"]["host"], "localhost")
        executable = Path(record["playbook"])
        for directory in (*reversed(executable.parents[:3]), Path(record["collections"])):
            directory.mkdir(mode=0o700, exist_ok=True)
        executable.touch(mode=0o700)
        observation_dir = None

        def check_transport(command, *, env, **kwargs):
            nonlocal observation_dir
            inventory = Path(command[command.index("--inventory") + 1])
            observation_dir = inventory.parent
            host = yaml.safe_load(inventory.read_bytes())["all"]["hosts"]["solo_vps"]
            self.assertEqual(host["ansible_host"], "localhost")
            self.assertEqual(host["ansible_port"], 2222)
            self.assertEqual(host["ansible_user"], "ops")
            self.assertEqual(host["ansible_ssh_private_key_file"], "~/.ssh/operator key")
            self.assertEqual(env["ANSIBLE_HOST_KEY_CHECKING"], "true")
            self.assertNotIn("ANSIBLE_SSH_COMMON_ARGS", env)
            args = shlex.split(env["ANSIBLE_SSH_ARGS"])
            self.assertIn("-F", args)
            self.assertEqual(args[args.index("-F") + 1], "/dev/null")
            options = dict(arg.split("=", 1) for arg in args if "=" in arg)
            self.assertNotIn("IdentityFile", options)
            for opt, value in {
                "StrictHostKeyChecking": "yes", "HostKeyAlgorithms": "ssh-ed25519",
                "GlobalKnownHostsFile": "none", "VerifyHostKeyDNS": "no",
                "CheckHostIP": "no", "UpdateHostKeys": "no", "KnownHostsCommand": "none",
                "ControlMaster": "no", "ControlPath": "none", "ProxyCommand": "none",
                "ProxyJump": "none",
            }.items():
                self.assertEqual(options[opt], value)
            known_hosts = Path(shlex.split(options["UserKnownHostsFile"])[0])
            self.assertEqual(known_hosts.parent, observation_dir)
            self.assertEqual(known_hosts.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(known_hosts.stat().st_mode & 0o777, 0o600)
            self.assertEqual(known_hosts.read_text(), f"{options['HostKeyAlias']} ssh-ed25519 {host_key(b'k')[0]}\n")
            return subprocess.CompletedProcess(command, 2, "", "private output")

        with (
            patch.dict(os.environ, {
                "ANSIBLE_HOST_KEY_CHECKING": "false",
                "ANSIBLE_SSH_ARGS": "-o StrictHostKeyChecking=no",
                "ANSIBLE_SSH_COMMON_ARGS": "-o UserKnownHostsFile=/tmp/foreign-trust",
            }),
            patch("scripts.operator_observation.subprocess.run", side_effect=check_transport),
        ):
            cli.observe_registered(record)
        self.assertFalse(observation_dir.exists())

    def test_malformed_saved_pin_fails_closed_without_ssh(self):
        with patch.object(cli, "verify_release", return_value=RELEASE):
            rc, msg = self.call(self.registration + self.pin_options())
        self.assertEqual(rc, 0, msg)
        record = json.loads(self.file.read_bytes())
        for value in (None, *(
            {**record["ssh_host_pin"], key: value} for key, value in (
                ("key", "injected"), ("port", True), ("host", "host\x00.example"),
                ("fingerprint", host_key(b"z")[1]),
            )
        )):
            self.file.write_text(json.dumps({**record, "ssh_host_pin": value}))
            with patch.object(cli, "observe") as observe:
                rc, msg = self.call(["status"])
            self.assertEqual(rc, 2, msg)
            self.assertIn("pin", msg)
            observe.assert_not_called()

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

    def read_json(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main([*args, "--json"])
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(rc, code, out.getvalue())
        raw = out.getvalue()
        self.assertEqual(len(raw.splitlines()), 1)
        self.assertLessEqual(len(raw.encode()), 2048)
        for private in (str(self.tmp), "203.0.113.", "PRIVATE-MARKER", "target_binding", "ssh_host_pin"):
            self.assertNotIn(private, raw)
        doc = json.loads(raw)
        self.assertEqual(doc["exit_code"], rc)
        self.assertEqual(doc["schema"], "solo-vps." + ("plan" if args[0] == "update" else args[0]) + ".v1")
        return doc

    def test_only_status_and_next_request_the_verified_stable_base(self):
        manifest, release, _, obs = matching_release_fixture(ROOT / "tests/fixtures/operator-plan-v029.yml")
        with patch.dict(RELEASE, release):
            record = self.registered()
        obs.update(stable="verified", architecture="x86_64", managed_version="4.7.11",
                   observed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   sentinel={"version": "1.1.5", "registry": "docker.io", "state": "running",
                             "health": "healthy", "image_id": manifest["sentinel"]["image_id_x86_64"]})
        obs["runtime"]["observed_coolify"] = "4.7.11"
        expected = {"version": "4.7.10", "artifacts": manifest["artifacts"],
                    "manifest_sha256": release["manifest_sha256"]}
        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", return_value=obs) as probe, \
                patch("scripts.operator_release.target_release", return_value=(release, manifest)):
            self.assertEqual(self.read_json("status")["channel"], "stable")
            self.assertEqual(probe.call_args.kwargs["stable_base"], expected)
            self.assertEqual(self.read_json("next")["current"]["coolify"], "4.7.11")
            self.assertEqual(probe.call_args.kwargs["stable_base"], expected)
            with self.assertRaises(cli.PlanError):
                cli.update_plan(self.file.parent, record, release["tag"], for_staging=True)
            self.assertNotIn("stable_base", probe.call_args.kwargs)
            with patch.object(cli, "registered_manifest", side_effect=cli.ReleaseError("bad source")):
                self.assertEqual(self.read_json("status", code=2)["reason_code"], "RELEASE_UNVERIFIED")
                self.assertNotIn("stable_base", probe.call_args.kwargs)
        self.assertEqual(json.loads(self.file.read_bytes()), record)

    def test_next_one_observation_no_writes_and_no_release_lookup(self):
        with patch.object(cli, "observe_registered") as observe:
            self.assertFalse(self.read_json("next", code=2)["executable"])
            self.assertIn("NOT_REGISTERED", self.call(["next", "--issue"])[1])
            observe.assert_not_called()
        self.registered()
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", return_value=obs) as probe, patch.object(cli, "update_plan") as plan:
            doc = self.read_json("next")
            self.assertEqual(doc["previous"]["outcome"], "SUCCESS")
            self.assertEqual(doc["next_action"], "NONE")
            self.assertLess(len(json.dumps(doc)), 640)
            probe.assert_called_once()
            plan.assert_not_called()
        self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})

    def test_registered_history_survives_pinned_source_selection_and_rollback(self):
        with patch.object(cli, "verify_release", return_value=RELEASE):
            self.assertEqual(self.call(self.registration + self.pin_options())[0], 0)
        raw = self.file.read_bytes()
        original = json.loads(raw)
        initial = self.read_json("logs")
        changed = deepcopy(original)
        changed["source"] = str(self.tmp / "verified sibling")
        changed["release"].update(tag="v2.0.0", commit="b" * 40)
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", return_value=obs):
            self.file.write_text(json.dumps(changed))
            self.assertEqual(self.read_json("next", code=2)["reason_code"], "RELEASE_UNVERIFIED")
            Path(changed["source"]).mkdir()
            for active in (changed, original):
                if active is changed:
                    self.file.write_text(json.dumps(active))
                else:
                    self.file.write_bytes(raw)
                before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
                self.assertEqual(self.read_json("status")["source"]["commit"], active["release"]["commit"])
                self.assertEqual(self.read_json("next")["reason_code"], "OK")
                rc, output = self.call(["diagnose", "--brief"])
                self.assertEqual((rc, json.loads(output)["reason_code"]), (0, "OK"))
                self.assertEqual(self.read_json("logs"), initial)
                self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})
                for field, value in (("registration_operation_id", "0" * 32),
                                     ("registered_at", "2000-01-01T00:00:00Z"),
                                     ("registration_reported", False)):
                    self.file.write_text(json.dumps(dict(active, **{field: value})))
                    self.assertEqual(self.read_json("next", code=2)["reason_code"], "REPORT_UNCLEAR")
                self.file.write_bytes(before[self.file])

    def _assert_inconsistent_report_refused(self, *, operation=False, digest=False):
        self.registered()
        root = self.file.parent
        store = cli.OperationRecordStore(root)
        pointer = json.loads(store.pointer.read_bytes())
        name = pointer["report"]
        metadata = store.metadata / (name + ".json")
        marker = json.loads(metadata.read_bytes())
        # Keep the two outer records identical and the Markdown byte-exact.
        # Only the inner operation ID or the digest in the name will differ.
        if operation:
            pointer["operation_id"] = marker["operation_id"] = "f" * 32
        suffix = "0" * 64 if digest else pointer["sha256"]
        new = f"{pointer['operation_id']}.{suffix}.md"
        pointer["report"] = marker["report"] = new
        (store.reports / name).rename(store.reports / new)
        new_metadata = store.metadata / (new + ".json")
        metadata.rename(new_metadata)
        new_metadata.write_text(json.dumps(marker))
        store.pointer.write_text(json.dumps(pointer))
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", return_value=obs):
            for command in ("logs", "next"):
                self.assertEqual(self.read_json(command, code=2)["reason_code"], "REPORT_INVALID")
            rc, result = self.call(["diagnose", "--brief"])
            self.assertEqual((rc, json.loads(result)["reason_code"]), (2, "REPORT_INVALID"))
        self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})

    def test_report_body_must_belong_to_the_declared_operation(self):
        self._assert_inconsistent_report_refused(operation=True)

    def test_report_filename_must_contain_its_actual_digest(self):
        self._assert_inconsistent_report_refused(digest=True)

    def test_next_registration_and_journal_races(self):
        record = self.registered()
        with patch.object(cli, "observe_registered") as observe, patch.object(cli, "journal_phase", return_value="audit"):
            doc = self.read_json("next", code=2)
            self.assertEqual(doc["pending_phase"], "audit")
            self.assertNotIn("current", doc)
            self.assertIn("Host check skipped", self.call(["next"])[1])
            observe.assert_not_called()
        with patch.object(cli, "registered_observation", return_value=(None, {})) as probe:
            with patch.object(cli, "load", side_effect=[record, dict(record, installation_id="b" * 32)]):
                self.assertEqual(self.read_json("next", code=2)["reason_code"], "REGISTRATION_CHANGED")
            with patch.object(cli, "journal_phase", side_effect=[None, "checkpoint"]):
                self.assertEqual(self.read_json("next", code=2)["next_action"], "REVIEW_OPERATION")
            self.assertEqual(probe.call_count, 2)

    def test_next_staged_upgrade_explains_only_the_expected_version_difference(self):
        from tests.test_operator_operation_contract import examples

        record = self.registered()
        record["release"]["coolify_version"] = "4.7.3"
        self.file.write_text(json.dumps(record))
        failed = next(item["result"] for item in examples() if item["result"]["outcome"] == "FAILED")
        failed["source"]["active_commit"] = SHA
        cli.OperationRecordStore(self.file.parent).publish(failed)
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.object(cli, "registered_manifest", return_value=manifest), patch.object(cli, "observe", return_value=obs):
            doc = self.read_json("next", code=2)
            self.assertEqual(doc["current"]["reason_code"], "VERSION_DRIFT")
            self.assertEqual(doc["current"]["registered"], "4.7.3")
            self.assertEqual(doc["current"]["coolify"], "4.7.8")
            self.assertEqual(doc["next_action"], "RETRY_VERIFICATION")
            self.assertTrue(doc["requires_owner"])
            for group, change, reason in (
                (obs["target_operation"], {"state": "active"}, "TARGET_ACTIVE"),
                (obs["target_operation"], {"state": "unknown"}, "RESERVATION_UNKNOWN"),
                (obs["runtime"]["traefik"], {"health": "unhealthy"}, "VERSION_DRIFT"),
                (obs["runtime"]["traefik"], {"digest": "sha256:" + "7" * 64}, "VERSION_DRIFT"),
                (obs, {"managed_version": "4.7.3"}, "VERSION_DRIFT"),
                (obs, {"warnings": ["warning"]}, "VERSION_DRIFT"),
                (obs["checks"], {"failed": ["coolify_container"]}, "VERSION_DRIFT"),
            ):
                with self.subTest(change=change), patch.dict(group, change):
                    self.assertEqual(self.read_json("next", code=2)["reason_code"], reason)

    def test_next_reloads_the_registration_before_checking_a_new_journal(self):
        record = self.registered()
        journal = OperationJournal(self.file.parent, record["installation_id"])
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)

        def reserve_during_probe(*args):
            journal.begin(
                operation_id="a" * 32, pending_operation_id=None,
                source_commit=SHA, source_environment="b" * 64,
                target_commit="c" * 40, target_environment="d" * 64,
                release_fingerprint="e" * 64, expected_from="4.7.8", expected_to="4.7.9",
                checkpoint_id="f" * 32, plan_id="0" * 64,
            )
            record["pending_operation_id"] = "a" * 32
            self.file.write_text(json.dumps(record))
            return obs

        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", side_effect=reserve_during_probe) as probe:
            self.assertEqual(self.read_json("next", code=2)["reason_code"], "REGISTRATION_CHANGED")
            before = journal.read()
            stopped = self.read_json("next", code=2)
            self.assertEqual(stopped["reason_code"], "PENDING_OPERATION")
            self.assertEqual(stopped["next_action"], "REVIEW_OPERATION")
            self.assertEqual(before, journal.read())
            probe.assert_called_once()

    def test_next_handles_history_and_drafts_without_disclosing_private_data(self):
        from tests.test_operator_operation_contract import examples

        self.registered()
        store = cli.OperationRecordStore(self.file.parent)
        failed = next(item["result"] for item in examples() if item["result"]["outcome"] == "FAILED")
        failed["source"]["active_commit"] = SHA
        store.publish(failed)
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with patch.object(cli, "registered_manifest", return_value=manifest), patch.object(cli, "observe", return_value=obs):
            self.assertIn("Do not reapply", self.call(["next"])[1])
            code, draft = self.call(["next", "--issue"])
            self.assertEqual(code, 2)
            for text in ("AUDIT_FAILED", "FAILED", "audit"):
                self.assertIn(text, draft)
            for value in (SHA, failed["operation_id"], failed["updated_at"], str(self.data)):
                self.assertNotIn(value, draft)
            pointer = json.loads(store.pointer.read_text())
            sidecar = store.metadata / (pointer["report"] + ".json")
            marker = json.loads(sidecar.read_text())
            del marker["result"]
            sidecar.write_text(json.dumps(marker))
            legacy = self.read_json("next", code=2)
            self.assertEqual(legacy["next_action"], "READ_MARKDOWN")
            self.assertNotIn("FAILED", str(legacy))
            sidecar.write_text("PRIVATE-MARKER")
            self.assertEqual(self.read_json("next", code=2)["reason_code"], "REPORT_INVALID")
            obs["target_operation"]["state"] = "active"
            self.assertEqual(self.read_json("next", code=2)["reason_code"], "TARGET_ACTIVE")
            obs["target_operation"]["state"] = "empty"
            store.pointer.unlink()
            self.assertEqual(self.read_json("next")["previous"], {"kind": "NO_REPORT"})

    def test_json_launcher_without_registration_is_offline(self):
        for args in (["status"], ["logs"], ["update", "--plan"]):
            run = subprocess.run(
                [str(ROOT / "bin/solo-vps"), *args, "--json"], cwd=self.tmp, capture_output=True, text=True,
            )
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stderr, "")
            doc = json.loads(run.stdout)
            self.assertEqual(doc["reason_code"], "NOT_REGISTERED")
            self.assertEqual(doc["next_action"], "REVIEW_REGISTRATION")
            self.assertFalse(doc["request_ok"])
        self.assertFalse(self.data.exists())

    def test_json_update_never_prompts_or_confirms(self):
        with patch.object(cli, "confirmed_update", side_effect=AssertionError("mutation")):
            for args in ([], ["--approve-plan", "a" * 64]):
                doc = self.read_json("update", *args, code=2)
                self.assertEqual(doc["reason_code"], "PLAN_REQUIRED")
                self.assertFalse(doc["executable"])
        self.assertFalse(self.data.exists())

    def test_status_current_guard_and_history_are_independent(self):
        record = self.registered()
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        obs["raw_output"] = "PRIVATE-MARKER"
        obs["runtime"]["traefik"]["private"] = "PRIVATE-MARKER"
        before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
        with (
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch.object(cli, "observe", return_value=obs),
        ):
            current = self.read_json("status")
            self.assertTrue(current["request_ok"])
            self.assertEqual(current["next_action"], "NONE")
            self.assertEqual(current["freshness"], "FRESH")
            self.assertIn("audit", current["checks"]["skipped"])
            self.assertIn("Status: OK", self.call(["status"])[1])
            obs["target_operation"]["state"] = "active"
            obs["pending"] = ["coolify_operation_guard"]
            active = self.read_json("status", code=2)
            self.assertEqual(active["reason_code"], "TARGET_ACTIVE")
            self.assertEqual(active["next_action"], "REVIEW_OPERATION")
            obs["target_operation"]["state"] = "unknown"
            unknown = self.read_json("status", code=2)
            self.assertEqual(unknown["reason_code"], "RESERVATION_UNKNOWN")
            self.assertEqual(unknown["next_action"], "REVIEW_OPERATION")
            history = self.read_json("logs")
            self.assertEqual(history["latest_completed"]["operation_id"], record["registration_operation_id"])
            self.assertEqual(history["next_action"], "CHECK_STATUS")
        self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})

    def test_json_status_stale_drift_observation_failure_and_pending_phase(self):
        record = self.registered()
        manifest, _, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = "2020-01-01T00:00:00Z"
        obs["runtime"]["observed_coolify"] = "4.7.3"
        with patch.object(cli, "registered_manifest", return_value=manifest):
            with patch.object(cli, "observe", return_value=obs):
                stale = self.read_json("status", code=2)
                self.assertEqual(stale["freshness"], "STALE")
                self.assertIn("coolify", stale["drift"])
            with patch.object(cli, "observe", side_effect=cli.ObservationError("PRIVATE-MARKER")):
                offline = self.read_json("status", code=2)
                self.assertIsNone(offline["observed_at"])
                self.assertIsNone(offline["pending_host"])
                self.assertEqual(offline["freshness"], "UNKNOWN")
                self.assertEqual(offline["reason_code"], "OBSERVATION_UNAVAILABLE")
                with patch.object(cli, "journal_phase", return_value="checkpoint"):
                    pending = self.read_json("status", code=2)
                    self.assertEqual(pending["pending_phase"], "checkpoint")
                    self.assertEqual(pending["next_action"], "REVIEW_OPERATION")
        self.assertEqual(record, json.loads(self.file.read_bytes()))

    def test_issue_draft_keeps_history_separate_and_private(self):
        from tests.test_operation_record import result

        record = self.registered()
        store = cli.OperationRecordStore(self.file.parent)
        previous = result("private-operation-id", outcome="FAILED")
        previous["phase"]["stopped_at"] = "preflight"
        store.publish(previous)
        before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
        with patch.object(cli, "observe_registered") as observe:
            code, draft = self.call(["logs", "--issue"])
            observe.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("HISTORY", draft)
        self.assertIn("Previous operation `FAILED` (exit 1)", draft)
        for label in ("Дистрибутив, версия и архитектура", "Distribution, release and architecture", "发行版、版本和架构"):
            self.assertIn(label, draft)
        self.assertNotIn("Ubuntu version", draft)
        self.assertIn("`preflight`", draft)
        for value in ("private-operation-id", record["installation_id"], previous["source"]["active_commit"],
                      previous["updated_at"], str(self.data)):
            self.assertNotIn(value, draft)
        self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})

    def test_issue_rejects_write_modes_and_dual_output(self):
        with patch.object(cli, "confirmed_update") as confirm, patch.object(cli, "load") as load:
            for args in (["move", "--init"], ["update"], ["update", "--approve-plan", "id"],
                         ["setup", "--json"], ["status", "--json"], ["versions", "--json"], ["logs", "--json"]):
                with self.subTest(args=args), self.assertRaises(SystemExit) as stopped:
                    self.call([*args, "--issue"])
                self.assertEqual(stopped.exception.code, 2)
            confirm.assert_not_called()
            load.assert_not_called()

    def test_draft_syntax_errors_do_not_echo_unrecognized_values(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped:
            cli.main(["move", "--issue", "--inventory", "partial", "private-name"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertNotIn("private-name", stderr.getvalue())

    def test_limited_update_preview_cannot_be_confirmed(self):
        self.registered()
        with patch.object(cli, "update_plan", side_effect=cli.GitHubRateLimit("2026-12-15T12:20:00+00:00")):
            doc = self.read_json("update", "--plan", code=2)
        self.assertEqual(doc["reason_code"], "GITHUB_RATE_LIMIT")
        self.assertEqual(doc["next_action"], "RETRY_LATER")
        self.assertFalse(doc["executable"])
        self.assertNotIn("plan_id", doc)

    def test_issue_discards_arguments_and_private_error_details(self):
        self.registered()
        with patch.object(cli, "observe_registered", side_effect=cli.ObservationError("PRIVATE-MARKER")) as observe:
            code, draft = self.call(["status", "--issue"])
            observe.assert_called_once()
        self.assertEqual(code, 2)
        self.assertIn("OBSERVATION_UNAVAILABLE", draft)
        self.assertNotIn("PRIVATE-MARKER", draft)
        with patch.object(cli, "update_plan", side_effect=cli.ReleaseError("PRIVATE-MARKER")):
            code, draft = self.call(["update", "--plan", "--issue", "--tag", "v1.0.0 PRIVATE-MARKER"])
        self.assertEqual(code, 2)
        self.assertIn("RELEASE_UNVERIFIED", draft)
        self.assertNotIn("PRIVATE-MARKER", draft)
        self.assertNotIn("plan_id", draft)

    def test_json_history_empty_legacy_failure_and_corruption(self):
        from tests.test_operation_record import result

        self.registered()
        store = cli.OperationRecordStore(self.file.parent)
        store.publish(result("old-failure", outcome="FAILED"))
        doc = self.read_json("logs")
        self.assertEqual(doc["latest_completed"]["exit_code"], 1)
        self.assertTrue(doc["request_ok"])
        pointer = json.loads(store.pointer.read_text())
        sidecar = store.metadata / (pointer["report"] + ".json")
        marker = json.loads(sidecar.read_text())
        del marker["result"]
        sidecar.write_text(json.dumps(marker))
        legacy = self.read_json("logs")
        self.assertEqual(legacy["reason_code"], "MARKDOWN_ONLY")
        draft = self.call(["logs", "--issue"])[1]
        self.assertIn("MARKDOWN_ONLY", draft)
        self.assertNotIn("FAILED", draft)
        self.assertIsNone(legacy["latest_completed"])
        self.assertIn("FAILED", self.call(["logs"])[1])
        sidecar.write_text("PRIVATE-MARKER")
        self.assertEqual(self.read_json("logs", code=2)["reason_code"], "REPORT_INVALID")
        store.pointer.unlink()
        self.assertEqual(self.read_json("logs")["reason_code"], "NO_REPORT")

    def test_plan_distinguishes_offline_and_durable_reservations(self):
        self.registered()
        manifest, target, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        obs["pending"] = ["coolify_operation_guard"]
        with (
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
            patch.object(cli, "observe", return_value=obs) as observe,
        ):
            for state, reason in (("active", "TARGET_ACTIVE"), ("unknown", "RESERVATION_UNKNOWN")):
                obs["target_operation"]["state"] = state
                doc = self.read_json("update", "--plan", code=2)
                self.assertEqual(doc["reason_code"], reason)
                self.assertEqual(doc["next_action"], "REVIEW_OPERATION")
            observe.return_value = cli.unavailable_observation("Target observation timed out.")
            doc = self.read_json("update", "--plan", code=2)
            self.assertEqual(doc["reason_code"], "OBSERVATION_UNAVAILABLE")
            self.assertEqual(doc["next_action"], "CHECK_CONNECTION")

    def test_json_plan_changes_are_only_previews(self):
        self.registered()
        manifest, target, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
        target["tag"] = "v0.2.9"
        obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        previous = self.call(["logs"])
        with (
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
            patch.object(cli, "observe", return_value=obs),
        ):
            doc = self.read_json("update", "--plan")
            self.assertEqual(doc["action"], "SOURCE_ONLY")
            self.assertTrue(doc["request_ok"])
            self.assertFalse(doc["executable"])
            self.assertEqual(doc["reason_code"], "EXECUTOR_UNAVAILABLE")
            rc, text = self.call(["update", "--plan"])
            self.assertEqual(rc, 0)
            self.assertIn("Preview only", text)
            self.assertIn("Plan ID: " + doc["plan_id"], text)
            obs["observed_at"] = "2020-01-01T00:00:00Z"
            failed = self.read_json("update", "--plan", code=2)
            self.assertFalse(failed["executable"])
            self.assertNotIn("plan_id", failed)
            self.assertEqual(failed["reason_code"], "STALE_OBSERVATION")
        self.assertEqual(self.call(["logs"]), previous)
        with patch.object(cli, "registered_manifest", side_effect=cli.ReleaseError("PRIVATE-MARKER")):
            self.assertEqual(self.read_json("update", "--plan", code=2)["reason_code"], "RELEASE_UNVERIFIED")

    def test_v1_launch_after_legacy_installer_fetched_same_release(self):
        from scripts import operator_bootstrap as installer

        home = self.tmp / "legacy"
        home.mkdir(mode=0o700)
        published = dict(RELEASE, tag="v1.0.0")
        with (
            patch.dict(os.environ, HOME=str(home)),
            patch.object(installer, "verify_release", return_value=published),
            patch.object(installer, "read_blobs", side_effect=lambda root, sha, names:
                         {n: (ROOT / n).read_bytes() for n in names}),
        ):
            with patch.object(installer, "MINI_FILES", ()):
                binary = installer.install(ROOT, published["tag"], SHA)
            partial = binary.resolve().parents[1]
            self.assertEqual(partial.name, "v2-" + SHA)
            tests = (["status", "--json"], ["inspect", "--json"],
                     ["mini", "preview", "--profile", str(home / "missing")],
                     ["autopilot", "--profile", str(home / "missing")])
            for iteration in range(3):
                if iteration:
                    self.assertEqual(installer.install(ROOT, published["tag"], SHA), binary)
                    self.assertEqual(binary.resolve().parents[1].name, "v3-" + SHA)
                for args in tests:
                    run = subprocess.run([str(binary), *args], cwd=home, text=True, capture_output=True)
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertIn(run.returncode, (0, 2))
                    reason = json.loads(run.stdout)["reason_code"]
                    self.assertEqual(reason == "INCOMPLETE_CONTROLLER", iteration == 0)
            self.assertFalse((partial / "scripts/agent_guide.py").exists())
            self.assertTrue((partial / "bin/solo-vps").is_file())
            for tag, code in (("v1.1.0", "SIMULATED"), ("v1.0.0", "INCOMPLETE_CONTROLLER"),
                              ("v1.1.0", "SIMULATED"), ("v1.2.0", "SIMULATED"), ("v1.3.0", "SIMULATED"),
                              ("v1.4.0", "SIMULATED"),
                              ("v1.5.0", "SIMULATED"),
                              ("v1.6.0", "SIMULATED"),
                              ("v1.7.0", "SIMULATED"),
                              ("v1.8.0", "SIMULATED"),
                              ("v1.9.0", "SIMULATED"),
                              ("v2.0.0", "SIMULATED")):
                installed = installer.install(ROOT, tag, SHA)
                run = subprocess.run([str(installed), "fleet", "demo"], cwd=home, capture_output=True)
                self.assertEqual(json.loads(run.stdout)["reason_code"], code)
                self.assertNotIn(b"Traceback", run.stderr)
            run = subprocess.run([str(installed), "advisor", "demo"], cwd=home, capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "FULL_SOURCE")
            self.assertNotIn(b"Traceback", run.stderr)

            run = subprocess.run([str(installed), "nodes", "demo"], cwd=home, capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "FULL_SOURCE")

            run = subprocess.run([str(installed), "maintenance", "status"], cwd=home, capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "FULL_SOURCE")

            run = subprocess.run([str(installed), "migrate", "status"], cwd=home, capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "FULL_SOURCE")

            run = subprocess.run([str(installed), "worker", "status"], cwd=home, capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "FULL_SOURCE")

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
            for command, code, reason in [
                (["backup", "--repository", "existing", "--schedule", "daily", "--json"], 0, "PLAN_ONLY"),
                (["diagnose", "--brief"], 2, "NOT_REGISTERED"),
                (["update", "--progress", "--tag", "v1.0.0", "--json"], 2, "CHECK_UNAVAILABLE"),
            ]:
                run = subprocess.run([str(binary), *command], cwd=self.tmp, capture_output=True, text=True)
                self.assertEqual(run.returncode, code, run.stderr)
                self.assertEqual(json.loads(run.stdout)["reason_code"], reason)
            run = subprocess.run([str(binary), "status"], cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("register", run.stderr)
            run = subprocess.run([str(binary), "move", "--json", "--inventory", str(home / "move.toml")],
                                 cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "INVENTORY_MISSING")
            run = subprocess.run([str(binary), "move", "--json", "--inventory", str(ROOT / "move.toml")],
                                 cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "PRIVATE_FILE_REQUIRED")
            run = subprocess.run([str(binary), "versions", "--offline", "--json"],
                                 cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "NOT_REGISTERED")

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
            patch.object(cli, "registered_manifest", return_value=matching_release_fixture(V028_PLAN_MANIFEST)[0]),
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
        manifest, _, _, observed = matching_release_fixture(V028_PLAN_MANIFEST)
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
            doc = self.read_json("update", "--plan")
            self.assertEqual(doc["plan_id"], plan_id)
            self.assertTrue(doc["executable"])
            self.assertEqual(doc["action"], "NO_OP")
            previous_report = self.call(["logs"])
            self.assertEqual(self.call(["update", "--approve-plan", "0" * 64])[0], 2)
            self.assertEqual(previous_report, self.call(["logs"]))
            observer.reset_mock()
            self.assertEqual(self.call(["update", "--approve-plan", plan_id])[0], 0)
            observer.assert_called_once()
            self.assertIn("NO_OP", self.call(["logs"])[1])
        self.assertEqual(before, self.file.read_bytes())

    def test_enrolling_pin_between_preview_and_confirmation_invalidates_approval(self):
        manifest, target, _, observed = matching_release_fixture()
        observed["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        with (
            patch.object(cli, "verify_release", return_value=target),
            patch.object(cli, "registered_manifest", return_value=manifest),
            patch("scripts.operator_release.target_release", return_value=(target, manifest)),
            patch.object(cli, "observe", return_value=observed) as observer,
        ):
            rc, preview = self.call(self.registration)
            self.assertEqual(rc, 0, preview)
            rc, preview = self.call(["update", "--plan"])
            self.assertEqual(rc, 0, preview)
            legacy_id = preview.split("Plan ID: ")[1].splitlines()[0]
            original_report = self.call(["logs"])

            def enroll_then_confirm():
                rc, output = self.call(self.registration + self.pin_options())
                self.assertEqual(rc, 0, output)
                return legacy_id + "\n"

            observer.reset_mock()
            with patch.object(cli.sys, "stdin") as stdin:
                stdin.isatty.return_value = True
                stdin.readline.side_effect = enroll_then_confirm
                rc, output = self.call(["update"])
            self.assertEqual(rc, 2, output)
            self.assertIn("approval does not match the current plan", output)
            self.assertEqual(observer.call_count, 2)
            self.assertNotIn("ssh_args", observer.call_args_list[0].kwargs)
            self.assertIn("ssh_args", observer.call_args_list[1].kwargs)
            self.assertEqual(self.call(["logs"]), original_report)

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
        manifest, target, _, obs = matching_release_fixture(V028_PLAN_MANIFEST)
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
