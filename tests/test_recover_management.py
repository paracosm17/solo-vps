"""Real private files, guard, controller pins and Stable lease. No real infrastructure."""
import base64
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import fcntl
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import operator_recovery as recovery, solo_vps_cli as cli
from scripts.stable_release import Blocked

guard, stable, host = recovery.guard, recovery.stable, recovery.host
op = recovery.operator_stable
install = recovery.operator_installation


def save(path, value):
    path.write_bytes(guard.encode_json(value))
    path.chmod(0o600)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.stack = stack = ExitStack()
        self.addCleanup(stack.close)
        self.uid = os.geteuid()
        self.root = root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.evidence = root / "archive"
        self.evidence.mkdir(mode=0o700)
        self.path = root / "state/operation-guard/reservation.json"
        self.record = self.path.with_name(stable.RECOVERED)
        self.machine = root / "machine"
        self.machine.write_text("5" * 32 + "\n")
        self.ssh = root / "ssh.pub"
        key = base64.b64encode(install.ED25519_WIRE_HEADER + bytes(range(32))).decode()
        self.ssh.write_text("ssh-ed25519 " + key + "\n")
        self.mock(stable, "MACHINE", self.machine)
        self.mock(stable, "HOST_KEY", self.ssh)
        self.os_info = self.mock(stable.platform, "freedesktop_os_release",
                                 return_value=dict(ID="ubuntu", VERSION_ID="24.04", VERSION_CODENAME="noble"))
        self.mock(stable.platform, "machine", return_value="x86_64")
        self.native = self.mock(stable.setup, "debian_amd64", return_value=True)
        base = host.load_release(host.MANIFEST)
        manifest = host.setup_host.digest(host.MANIFEST.read_bytes())
        self.history = {
            "schema_version": 1, "completed": "platform", "pending": None,
            "verification": {"reason_code": "OK", "checked_at": "2026-12-15T01:01:01Z"},
            "session": {"installation_id": "8"*32, "admin": "operator", "domain": "panel.example.com",
                        "fingerprint": "old-private-information", "host": "192.0.2.1",
                        "identity": {"machine": "a"*64, "ubuntu": "24.04", "manifest": manifest,
                                     "coolify": base["version"], "source": "a"*64, "commit": None}},
        }
        self.receipt = dict(stable.ORIGIN, installation="8"*32, schema=1, plan_id="9"*64,
                            image_id=stable.ORIGIN["digest"], artifacts=base["artifacts"],
                            checkpoint="coolify-oldproof")
        save(self.evidence / "setup.json", self.history)
        save(self.evidence / "stable.json", self.receipt)
        (self.evidence / recovery.LOCK).touch(mode=0o600)
        self.home = root / "operator"
        self.data = self.home / host.setup_host.DATA
        self.mock(host.setup_host, "HOMES", root)
        self.admin = SimpleNamespace(pw_uid=self.uid, pw_gid=os.getegid(), pw_name="operator", pw_dir=str(self.home))
        self.mock(recovery.pwd, "getpwnam", return_value=self.admin)
        self.release = dict(repository=recovery.operator_release.REPOSITORY, commit="d"*40, tag="v0.5.0",
                            fingerprint="sha256:" + "2"*64, manifest_sha256=manifest, coolify_version="4.7.10")
        for name, identity in (("state", "1"), ("state-recovered", "2")):
            folder = self.data / name / "cli"
            folder.mkdir(mode=0o700, parents=True)
            for parent in folder.parents:
                if parent == root:
                    break
                parent.chmod(0o700)
            self.controller = dict(
                schema_version=1, installation_id=identity*32, registration_operation_id="f"*32,
                registration_reported=True, pending_operation_id=None, target_binding="5"*64, release=self.release,
                ssh_host_pin=dict(host="127.0.0.1", port=22, key=key, fingerprint=install._ed25519_fingerprint(key)),
                source=str(self.home / "checkout"), config="/cfg", inventory="/hosts", playbook="/pb", collections="/c",
            )
            if name == "state":
                self.controller.pop("ssh_host_pin")
            save(folder / "installation.json", self.controller)
        self.cli = folder
        self.mock(recovery.operator_release, "verify_checkout")
        self.mock(host.setup_host, "source_digest", return_value="e"*64)
        self.mock(recovery, "idle")
        self.controller_status = self.mock(recovery, "controller_status")
        if not self.uid:  # Unit runs as root have no synthetic non-root home.
            from contextlib import nullcontext
            self.mock(recovery, "controllers", side_effect=lambda _: nullcontext(lambda: "7"*64))
        self.observed = dict(version="4.7.11", container_id="4"*64, image_id=self.receipt["image_id"],
                             commit=self.receipt["commit"], components={"proxy": "3.8.3", "sentinel": "1.1.10"})
        self.inspect = self.mock(host, "inspect", return_value=self.observed)
        self.image = self.mock(host, "inspect_image", return_value=self.receipt["image_id"])
        self.mock(host, "validate_compose")
        self.mock(host, "check_migrations")
        self.labels = {"com.docker.compose.project.working_dir": str(host.SOURCE),
                       "com.docker.compose.project.config_files": ",".join(str(host.SOURCE / name) for name in (
                           "docker-compose.yml", "docker-compose.prod.yml", host.OVERRIDE))}
        self.mock(host, "panel", return_value={"Id": "4"*64, "Image": self.receipt["image_id"],
                                               "Config": {"Labels": self.labels}})
        for name in ("pull", "atomic", "promote", "prepare_checkpoint"):
            self.mock(host, name, side_effect=AssertionError("platform mutation"))

    def mock(self, obj, attr, *args, **kwargs):
        return self.stack.enter_context(patch.object(obj, attr, *args, **kwargs))

    def run_action(self, approve=None, rollback=None, **changes):
        options = dict(host="192.0.2.2", edge="direct", connector=None, evidence=self.evidence,
                       plan=approve is None and rollback is None, approve_plan=approve, rollback=rollback)
        return recovery.recover(SimpleNamespace(**{**options, **changes}), path=self.path, owner=self.uid)

    def register(self):
        key = self.run_action()["plan_id"]
        self.assertEqual(self.run_action(key)["reason_code"], "RECOVERED")
        return key

    def test_typed_recovery_requires_matching_guest_and_rechecks_at_replay(self):
        for system, release in (
                ({"system": stable.setup.DEBIAN}, ("debian", "13", "trixie")),
                ({"ubuntu": "26.04"}, ("ubuntu", "26.04", "resolute"))):
            with self.subTest(release=release):
                source = self.history["session"]["identity"]
                for field in ("system", "ubuntu"):
                    source.pop(field, None)
                source.update(system)
                save(self.evidence / "setup.json", self.history)
                self.os_info.return_value = dict(ID="ubuntu", VERSION_ID="24.04", VERSION_CODENAME="noble")
                with self.assertRaisesRegex(Blocked, "SOURCE_MISMATCH"):
                    self.run_action()
                self.assertFalse(self.record.exists())
                current = dict(zip(("ID", "VERSION_ID", "VERSION_CODENAME"), release))
                self.os_info.return_value = current
                key = self.register()
                record = json.loads(self.record.read_bytes())
                self.assertEqual(record["schema"], 2)
                self.assertEqual(stable.setup.recorded_system(stable.recovery_session(record)[0]["identity"]), system)
                with self.assertRaises(guard.GuardError):
                    stable.recovery_evidence(dict(record, schema=1))
                self.os_info.return_value = dict(current, VERSION_CODENAME="unknown")
                # Offline custody reads need no host, a live registration does.
                self.assertEqual(stable.recovery_evidence(record)[0]["recovery"], key)
                with self.assertRaises(guard.GuardError):
                    stable.recovery_session(record)
                self.os_info.return_value = current
                if release[0] == "debian":
                    self.native.return_value = False
                    with self.assertRaisesRegex(Blocked, "SOURCE_MISMATCH"):
                        self.run_action(key)
                    self.native.return_value = True
                rollback = self.run_action()["rollback_id"]
                self.assertEqual(self.run_action(rollback=rollback)["reason_code"], "ROLLED_BACK")

    def test_no_hybrid_or_unknown_source_system(self):
        for change in (dict(system=stable.setup.DEBIAN), dict(ubuntu="22.04"), dict(debian="13")):
            identity = dict(self.history["session"]["identity"], **change)
            session = dict(self.history["session"], identity=identity)
            save(self.evidence / "setup.json", dict(self.history, session=session))
            with self.assertRaisesRegex(Blocked, "SOURCE_MISMATCH"):
                self.run_action()
            self.assertFalse(self.path.parent.exists())
        self.inspect.assert_not_called()

    def test_read_only_commit_replay_and_metadata_rollback(self):
        plan = self.run_action()
        self.assertFalse(self.path.parent.parent.exists())
        self.assertEqual(plan, self.run_action())
        self.assertNotIn("example.com", json.dumps(plan))
        key = self.register()
        original = self.record.read_bytes()
        for secret in (b"8"*32, b"9"*64, b"192.0.2.1", b"old-private-information", b"oldproof"):
            self.assertNotIn(secret, original)
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_action(key)["reason_code"], "REGISTERED")
        self.assertEqual(self.run_action()["reason_code"], "REGISTERED")
        self.assertEqual(self.record.read_bytes(), original)
        self.assertFalse(self.path.with_name("setup.json").exists())
        self.assertFalse(self.path.with_name("stable.json").exists())
        with self.assertRaises(guard.GuardError):
            stable.setup.FirstInstall(self.path, self.uid).inspect()
        with self.assertRaisesRegex(Blocked, "PLAN_CHANGED"):
            self.run_action(rollback="1"*64)
        rollback = self.run_action()["rollback_id"]
        self.assertEqual(self.run_action(rollback=rollback)["reason_code"], "ROLLED_BACK")
        self.assertEqual(os.listdir(self.path.parent), [recovery.LOCK])
        self.assertEqual(self.run_action(), plan)
        self.register()
        with self.assertRaisesRegex(Blocked, "PLAN_CHANGED"):
            self.run_action(rollback=rollback)

    def test_real_stable_plan_and_next_receipt(self):
        key = self.register()
        self.mock(op, "candidate", return_value=dict(version="4.7.13", migrations=0,
                                                     digest="sha256:" + "c"*64, commit="a"*40))
        with stable.lease(path=self.path, owner=self.uid, write=True) as lock:
            self.assertNotIn("plan_id", lock.active)
            self.assertEqual(lock.active["recovery"], key)
            plan = op.plan(lock)
            self.assertEqual(plan["origin"]["version"], "4.7.11")
            self.assertEqual(plan["target"]["version"], "4.7.13")
            new = dict(self.receipt, installation=lock.session["installation_id"], version="4.7.13")
            lock.write(stable.ACTIVE, new)
        with stable.lease(path=self.path, owner=self.uid) as lock:
            self.assertEqual(lock.active, new)
            stable.active_release(new, lock.session, "4.7.10", new["artifacts"])
            with self.assertRaises(guard.GuardError):
                stable.active_release(dict(new, version="4.7.11"), lock.session, "4.7.10", new["artifacts"])
        with self.assertRaisesRegex(Blocked, "TARGET_CONFLICT"):
            self.run_action(rollback=key)

    def test_plan_changed_at_commit_and_reject_foreign_replay(self):
        key = self.run_action()["plan_id"]
        with self.assertRaisesRegex(Blocked, "PLAN_CHANGED"):
            self.run_action(key, host="192.0.2.3")
        self.assertFalse(self.path.parent.exists())
        self.inspect.side_effect = [self.observed, dict(self.observed, environment="drift")]
        with self.assertRaisesRegex(Blocked, "PLAN_CHANGED"):
            self.run_action(key)
        self.assertFalse(self.record.exists())
        self.inspect.side_effect = None
        self.register()
        self.machine.write_text("6"*32)
        with self.assertRaises(guard.GuardError), stable.lease(path=self.path, owner=self.uid):
            self.fail("reused a foreign registration")

    def test_conflicting_writers_and_incomplete_files(self):
        key = self.register()
        with stable.lease(path=self.path, owner=self.uid, write=True), self.assertRaises(guard.GuardBusy):
            self.run_action(rollback=key)
        for name in (stable.JOB, "reservation.json", stable.ACTIVE, "setup.json", "other"):
            entry = self.record.with_name(name)
            save(entry, {})
            with self.assertRaisesRegex(Blocked, "TARGET_CONFLICT"):
                self.run_action(rollback=key)
            entry.unlink()
        (self.record.parent / recovery.LOCK).unlink()
        with self.assertRaisesRegex(Blocked, "TARGET_CONFLICT"):
            self.run_action(key)
        self.assertTrue(self.record.exists())

    def test_evidence_files_and_historical_identity(self):
        file = self.evidence / "stable.json"
        for change in (dict(installation="1"*32), dict(commit="a"*40), dict(version="4.7.12"),
                       dict(artifacts={}), dict(image_id="sha256:"+"a"*64), dict(schema=True), dict(recovery=True)):
            save(file, dict(self.receipt, **change))
            with self.subTest(change=change), self.assertRaises(Blocked):
                self.run_action()
        save(file, self.receipt)
        for change in (dict(verification=None), dict(pending={}), dict(completed="secure"),
                       dict(session=dict(self.history["session"], identity=dict(
                           self.history["session"]["identity"], **stable.local_binding())))):
            save(self.evidence / "setup.json", dict(self.history, **change))
            with self.assertRaises(Blocked):
                self.run_action()
        save(self.evidence / "setup.json", self.history)
        file.chmod(0o644)
        with self.assertRaises(Blocked):
            self.run_action()
        file.unlink()
        file.symlink_to(self.evidence / "setup.json")
        with self.assertRaises(Blocked):
            self.run_action()
        self.assertFalse(self.path.parent.parent.exists())

    @unittest.skipIf(os.geteuid() == 0, "synthetic admin requires a non-root test process")
    def test_conflicting_controller_and_pin(self):
        old = self.data / "state/cli/installation.json"
        original = json.loads(old.read_bytes())
        save(old, dict(original, ssh_host_pin=self.controller["ssh_host_pin"]))
        with self.assertRaisesRegex(Blocked, "HOST_KEY_REUSED"):
            self.run_action()
        save(old, original)
        for folder in (self.cli, self.data / "state/cli"):
            for name in ("operation-journal.json", "proxy-operation.json"):
                save(folder / name, {})
                with self.assertRaisesRegex(Blocked, "CONTROLLER_PENDING"):
                    self.run_action()
                (folder / name).unlink()
            fd = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    self.run_action()
            finally:
                os.close(fd)
        save(self.cli / "installation.json", dict(self.controller, pending_operation_id="e"*32))
        with self.assertRaisesRegex(Blocked, "CONTROLLER_PENDING"):
            self.run_action()
        save(self.cli / "installation.json", self.controller)
        self.ssh.write_text("ssh-ed25519 different")
        with self.assertRaisesRegex(Blocked, "CONTROLLER_MISMATCH"):
            self.run_action()

    def test_compose_and_local_image_identity(self):
        with patch.dict(self.labels, {"com.docker.compose.project.config_files": "extra.yml"}):
            with self.assertRaisesRegex(Blocked, "COMPOSE_DRIFT"):
                self.run_action()
        self.image.return_value = "sha256:" + "3"*64
        with self.assertRaisesRegex(Blocked, "IMAGE_DRIFT"):
            self.run_action()


class PublicBoundary(unittest.TestCase):
    def test_loopback_observation_as_admin_rejects_an_invalid_controller(self):
        admin = SimpleNamespace(pw_dir="/home/operator", pw_uid=1234, pw_gid=1234, pw_name="operator")
        record = dict(source="/home/operator/controller", release=dict(commit="1"*40, tag="v0.5.0"))
        report = dict(reason_code="VERSION_DRIFT", source=dict(record["release"], verified=True),
                      freshness="FRESH", reservation="empty", pending_phase=None, checks=dict(failed=[]),
                      coolify=dict(managed="4.7.11", observed="4.7.11", health="healthy"), traefik=dict(health="healthy"))
        with patch.object(recovery.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=2, stdout=json.dumps(report))
            recovery.controller_status(admin, record)
            self.assertEqual(run.call_args.kwargs["user"], 1234)
            self.assertEqual(run.call_args.kwargs["extra_groups"], [])
            self.assertNotIn("SSH_AUTH_SOCK", run.call_args.kwargs["env"])
            self.assertEqual(run.call_args.args[0][-2:], ["status", "--json"])
            for updates in (dict(reason_code="INSTALLATION_INVALID"), dict(reservation="unknown"),
                            dict(freshness="STALE"), dict(pending_phase="updating")):
                run.return_value.stdout = json.dumps({**report, **updates})
                with self.assertRaisesRegex(Blocked, "CONTROLLER_UNAVAILABLE"):
                    recovery.controller_status(admin, record)

    def test_missing_management_and_sanitized_invalid_requests(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(recovery.setup, "PATH", Path(folder)/"missing/r"):
            self.assertEqual(op.preview()["reason_code"], "RECOVERY_REQUIRED")
        args = ["recover-management", "--evidence", "/private/path", "--host", "192.0.2.2"]
        with redirect_stdout(io.StringIO()) as output, patch.object(recovery, "recover", side_effect=ValueError("private")):
            self.assertEqual(cli.main(args + ["--plan", "--json"]), 2)
            self.assertEqual(json.loads(output.getvalue())["reason_code"], "RECOVERY_INVALID")
            self.assertNotIn("private", output.getvalue())
        for invalid in ([], ["--approve-plan", "x", "--json"], ["--plan", "--rollback", "x"],
                        ["--plan", "--edge", "cloudflare-tunnel"]):
            with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
                cli.main(args + invalid)
            self.assertNotIn("private", error.getvalue())

    def test_connector_selection_and_independent_tls_checks(self):
        session = dict(domain="panel.example.com", connector="edge", recovery=True)
        digest = "sha256:" + "1"*64
        row = "|".join(["/edge", "running", "host", "cloudflare/cloudflared@" + digest, digest, "a"*64])
        with patch.object(host, "docker", side_effect=[row, digest]) as run:
            self.assertEqual(len(host.tunnel_identity(session)), 64)
            self.assertIn("--format", run.call_args_list[0].args)
        for invalid in (row.replace("running", "exited"), row.replace("|host|", "|bridge|"),
                        row.replace("cloudflare/", "foreign/"), row.replace("/edge", "/other")):
            with patch.object(host, "docker", return_value=invalid), self.assertRaisesRegex(Blocked, "TUNNEL_DRIFT"):
                host.tunnel_identity(session)
        with patch.object(host.socket, "getaddrinfo", side_effect=OSError), self.assertRaisesRegex(Blocked, "DNS_PENDING"):
            host.tunnel_dashboard(session["domain"])
        # No requests leave the fixture. Simulate a globally routable answer.
        with patch.object(host.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("192.0.2.2", 443))]), \
                patch.object(host.IPv4Address, "is_global", True):
            with patch.object(host, "run", side_effect=["200", "200 aaaaaaaaaaaaaaaa-ABC"]) as run:
                host.tunnel_dashboard(session["domain"])
                self.assertIn("panel.example.com:443:127.0.0.1", run.call_args_list[0].args)
                for call in run.call_args_list:
                    self.assertFalse({"-k", "-L", "--insecure"} & set(call.args))
            for responses in (["302"], ["200", "200"], ["200", "403 aaaaaaaaaaaaaaaa-ABC"]):
                with patch.object(host, "run", side_effect=responses), self.assertRaises(Blocked):
                    host.tunnel_dashboard(session["domain"])
