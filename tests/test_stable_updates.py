"""Offline Stable-channel lifecycle. No Docker engine or live endpoint is used."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import runtime_access
from scripts import operator_bootstrap
from scripts import solo_vps_cli as cli
from scripts import operator_stable as op
from scripts import stable_host as host
from scripts import stable_release as stable

lease = op.reservation
DIGEST = "sha256:" + "a"*64
TARGET = {"version": "4.7.11", "commit": "b"*40, "digest": DIGEST,
          "artifacts": {"docker-compose.yml": DIGEST}, "migrations": 4}
SESSION = {"admin": "admin", "installation_id": "c"*32, "identity": {"coolify": "4.7.10"}}
OBSERVED = {"version": "4.7.10", "commit": stable.BASE_COMMIT, "image_id": stable.BASE_DIGEST,
            "components": {"proxy": "3.8.2", "sentinel": "1.1.10"}}
BASE_ENV = b"# LATEST_IMAGE=4.7.10\nLATEST_IMAGE=4.7.10\nAUTOUPDATE=false\nREGISTRY_URL=docker.io\n"


class Discovery(unittest.TestCase):
    def setUp(self):
        self.provider = "4.7.11"
        self.origin = stable.BASE_COMMIT
        self.status = "ahead"
        self.draft = self.preview = False
        self.old = [{"name": "old.php", "type": "file", "sha": "0"*40}]
        self.new = self.old + [{"name": "patch.php", "type": "file", "sha": "1"*40}]
        self.files = {k: k.encode() for k in ("docker-compose.yml", "docker-compose.prod.yml", ".env.production")}
        self.base = {"version": "4.7.10", "artifacts": {
            k: "sha256:"+hashlib.sha256(v).hexdigest() for k, v in self.files.items()}}
        self.images = [{"os": "linux", "architecture": "amd64", "digest": DIGEST}]
        self.urls = []

    def read(self, server, path):
        self.urls.append((server, path))
        if server == "raw.githubusercontent.com":
            self.assertIn(TARGET["commit"], path)
            return self.files[path.split("/")[-1]]
        if server == "cdn.coollabs.io":
            result = {"stable": {"coolify": {"version": self.provider}},
                      "preview": {"coolify": {"version": "99.0.1"}}}
        elif server == "hub.docker.com":
            result = {"name": self.provider, "images": self.images, "digest": DIGEST}
        elif "/releases/" in path:
            result = {"tag_name": "v"+self.provider, "draft": self.draft, "prerelease": self.preview,
                      "published_at": "2026-12-14", "html_url": "https://github.com/coollabsio/coolify/releases/tag/v"+self.provider}
        elif "/git/ref/" in path:
            result = {"ref": "refs/tags/v"+self.provider, "object": {"type": "commit", "sha": TARGET["commit"]}}
        elif "/compare/" in path:
            result = {"status": self.status, "merge_base_commit": {"sha": self.origin}}
        else:
            self.assertIn("/contents/database/migrations", path)
            result = self.old if path.endswith(self.origin) else self.new
        return json.dumps(result).encode()

    def resolve(self):
        with patch.object(stable, "read", side_effect=self.read):
            return stable.candidate("4.7.10", manifest=self.base)

    def test_patch_identity(self):
        plan = self.resolve()
        self.assertEqual(plan["digest"], DIGEST)
        self.assertEqual(plan["commit"], TARGET["commit"])
        self.assertEqual(plan["migrations"], 1)
        self.assertFalse(any("upgrade.sh" in path for _, path in self.urls))

    def test_skipped_patches_use_the_previous_receipt_without_repinning_solo_vps(self):
        self.provider = "4.7.14"
        self.origin = "e"*40
        with patch.object(stable, "read", side_effect=self.read):
            plan = stable.candidate("4.7.11", self.origin, self.base)
        self.assertEqual(self.base["version"], "4.7.10")
        self.assertEqual(plan["version"], "4.7.14")
        self.assertEqual(plan["required_migrations"], ["patch"])
        self.assertIn(("api.github.com", f"{stable.API}/compare/{self.origin}...{TARGET['commit']}?per_page=1"),
                      self.urls)
        self.assertFalse(any(stable.BASE_COMMIT in path for _, path in self.urls))

    def test_noop_downgrade_and_series(self):
        self.provider = "4.7.10"
        self.assertEqual(self.resolve()["migrations"], 0)
        self.assertEqual(len(self.urls), 1)
        for bad in ("4.7.9", "4.8.0", "5.0.0", "4.7.11-rc", None, "4.7.11/extra"):
            self.provider = bad
            with self.subTest(bad=bad), self.assertRaises(stable.Blocked):
                self.resolve()

    def test_refuse_unpublished_or_preview(self):
        for switch in ("draft", "preview"):
            setattr(self, switch, True)
            with self.assertRaisesRegex(stable.Blocked, "NOT_STABLE"):
                self.resolve()
            setattr(self, switch, False)

    def test_refuse_platform_or_artifact_changes(self):
        self.images = []
        with self.assertRaisesRegex(stable.Blocked, "IMAGE_UNKNOWN"):
            self.resolve()
        self.files[".env.production"] += b"changed"
        with self.assertRaisesRegex(stable.Blocked, "ARTIFACT_REVIEW"):
            self.resolve()

    def test_migration_and_origin_drift(self):
        self.status = "diverged"
        with self.assertRaisesRegex(stable.Blocked, "HISTORY_DIVERGED"):
            self.resolve()
        self.status = "ahead"
        self.new = self.new[1:]
        with self.assertRaisesRegex(stable.Blocked, "MIGRATION_REVIEW"):
            self.resolve()
        with self.assertRaisesRegex(stable.Blocked, "UNSUPPORTED_ORIGIN"):
            stable.candidate("4.7.11")


class Boundaries(unittest.TestCase):
    def test_older_installer_missing_stable_bundle_fails_with_actionable_json(self):
        with tempfile.TemporaryDirectory() as source:
            tree = Path(source)
            for name in operator_bootstrap.BUNDLE:
                path = tree / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((stable.ROOT / name).read_bytes())
            run = subprocess.run(["/usr/bin/python3", "-IB", str(tree / "bin/solo-vps"),
                                  "update", "--channel", "stable", "--plan", "--json"],
                                 cwd=tree, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "INCOMPLETE_CONTROLLER")
            self.assertNotIn("Traceback", run.stderr)
            self.assertTrue(set(op.SOURCE_FILES) <= set(operator_bootstrap.BUNDLE + operator_bootstrap.STABLE_FILES))

    def test_env_preserves_other_settings(self):
        target = "4.7.11@" + DIGEST
        modified = host.environment(BASE_ENV, "4.7.10", target)
        self.assertEqual(host.exact_env(modified, b"LATEST_IMAGE"), target)
        self.assertTrue(modified.startswith(b"# LATEST_IMAGE=4.7.10\n"))
        self.assertEqual(host.environment(modified, target, "4.7.10"), BASE_ENV)
        for unsafe in (BASE_ENV*2, BASE_ENV.replace(b"false", b"true"), BASE_ENV+b"export LATEST_IMAGE=test\n"):
            with self.assertRaises(stable.Blocked):
                host.environment(unsafe, "4.7.10", target)

    def test_only_loopback(self):
        ports = {k: [{"HostIp": "127.0.0.1", "HostPort": v}] for k, v in host.PORTS.items()}
        self.assertTrue(host.published(ports))
        ports["8000/tcp"] = [{"HostIp": "0.0.0.0", "HostPort": "8000"}]
        self.assertFalse(host.published(ports))
        del ports["8000/tcp"]
        ports["8080/tcp"][0]["HostIp"] = "::"
        self.assertFalse(host.published(ports))

    def test_queue_channel_and_sync(self):
        for value, error in (("0|0|1", "CHANNEL_MISMATCH"), ("1|1|1", "DEPLOYMENTS_ACTIVE"),
                             ("1|0|0", "SENTINEL_STALE")):
            with patch.object(host, "docker", return_value=value), self.assertRaisesRegex(stable.Blocked, error):
                host.check_queue()
        with patch.object(host, "docker", return_value="1|0|1") as docker:
            host.check_queue("2026-12-17T00:00:00Z")
            self.assertIn("sentinel_updated_at > '2026-12-17", docker.call_args.args[-1])

    def test_plan_and_json_never_dispatch(self):
        for args in (["update", "--plan", "--json"], ["versions", "--json"]):
            with patch.object(op.os, "geteuid", return_value=0), patch.object(op, "dispatch") as write, \
                    patch.object(op, "preview", return_value=op.result("CURRENT", True)), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main([*args, "--channel", "stable"]), 0)
                self.assertEqual(json.loads(out.getvalue())["reason_code"], "CURRENT")
                write.assert_not_called()
        for args in (["update", "--channel", "stable", "--approve-plan", "x", "--json"],
                     ["update", "--channel", "stable", "--tag", "v0.3.0"],
                     ["update", "--resume", "x"], ["versions", "--channel", "stable", "--watch"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cli.main(args)

    def test_worker_scope_and_sanitization(self):
        with patch.object(op.sys, "argv", ["tool", "apply", "a"*64]), \
                patch.object(op.os, "geteuid", return_value=0), patch.object(lease, "in_scope", return_value=False):
            self.assertEqual(op.safe(op.worker)["reason_code"], "INVALID_SCOPE")
        res = op.safe(lambda: (_ for _ in ()).throw(ValueError("hidden config")))
        self.assertNotIn("hidden", json.dumps(res))
        self.assertEqual(res["exit_code"], 2)

    def test_not_found_requires_positive_proof(self):
        for rc, reply, allowed in ((4, "not-found", True), (0, "loaded", False), (1, "", False)):
            with patch.object(op.subprocess, "run", return_value=subprocess.CompletedProcess([], rc, reply)), \
                    patch.object(Path, "is_dir", return_value=True), patch.object(os.path, "lexists", return_value=False):
                self.assertEqual(op.scope_empty("unit"), allowed)


class Transaction(unittest.TestCase):
    """Real file locks, reservation and journal with simulated host subprocesses."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = self.root / "guard" / "reservation.json"
        self.path.parent.mkdir(mode=0o700)
        self.uid = os.getuid()
        doc = {"schema_version": 1, "session": SESSION, "completed": "platform", "pending": None,
               "verification": {"reason_code": "OK", "checked_at": "2026-12-17T00:00:00Z"}}
        with lease.guard._reservation_directory(self.path, self.uid) as (_, fd):
            with lease.guard._reservation_lock(fd, self.path.name, self.uid, exclusive=True):
                lease.guard.write_private(fd, "setup.json", self.uid, lease.guard.encode_json(doc))
        stack.enter_context(patch.object(host, "DATA", self.root))
        stack.enter_context(patch.object(host, "PENDING", self.root / "pending"))
        stack.enter_context(patch.object(host, "atomic", side_effect=lambda p, d: p.write_bytes(d)))
        stack.enter_context(patch.object(host, "private", side_effect=lambda p, uid: p.read_bytes()))
        stack.enter_context(patch.object(op, "candidate", return_value=TARGET))
        stack.enter_context(patch.object(host, "validate_compose"))
        for name, value in (("inspect", OBSERVED), ("identify", {}), ("components", OBSERVED["components"]),
                            ("pull", DIGEST), ("prepare_checkpoint", "coolify-fixture"), ("verify_checkpoint", None),
                            ("promote", None), ("verify", None)):
            setattr(self, name, stack.enter_context(patch.object(host, name, return_value=value)))
        with self.open() as current:
            self.key = stable.fingerprint(op.plan(current))

    def open(self):
        return lease.lease(write=True, path=self.path, owner=self.uid)

    def test_interrupted_verification_resumes_forward_once(self):
        self.verify.side_effect = stable.Blocked("UNHEALTHY")
        with self.open() as current, self.assertRaisesRegex(stable.Blocked, "UNHEALTHY"):
            op.run_job(current, self.key, False)
        self.assertTrue(host.PENDING.exists())
        with self.open() as current:
            self.assertEqual(current.job["phase"], "verifying")
            with self.assertRaises(stable.Blocked):
                op.run_job(current, "b"*64, True)
            with self.assertRaises(stable.Blocked):
                op.run_job(current, self.key, False)
        self.verify.side_effect = None
        with self.open() as current:
            op.run_job(current, self.key, True)
            with self.assertRaises(lease.guard.GuardBusy):
                current.finish(self.key, lambda _: False)
            current.finish(self.key, lambda _: True)
        self.promote.assert_called_once()
        self.prepare_checkpoint.assert_called_once()
        self.assertFalse(host.PENDING.exists())
        with self.open() as current:
            self.assertIsNone(current.job)
            self.assertIsNone(current.operation)
            self.assertEqual(lease.active_release(current.active, SESSION, "4.7.10", TARGET["artifacts"])["version"], "4.7.11")
            with self.assertRaises(lease.guard.GuardError):
                lease.active_release(current.active, SESSION, "4.7.10", {})

    def test_changed_plan_before_reservation(self):
        self.inspect.return_value = dict(OBSERVED, image_id=DIGEST)
        with self.open() as current, self.assertRaisesRegex(stable.Blocked, "PLAN_CHANGED"):
            op.run_job(current, self.key, False)
        self.pull.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_bad_checkpoint_cannot_promote(self):
        self.verify_checkpoint.side_effect = stable.Blocked("CHECKPOINT_INVALID")
        with self.open() as current, self.assertRaisesRegex(stable.Blocked, "CHECKPOINT_INVALID"):
            op.run_job(current, self.key, False)
        self.promote.assert_not_called()
        with self.open() as current:
            self.assertEqual(current.job["phase"], "checkpoint")
            self.assertEqual(current.operation["state"], "active")

    def test_no_concurrent_writer(self):
        with self.open(), self.assertRaises(lease.guard.GuardBusy), self.open():
            self.fail("second writer entered")

    def test_dropped_reply_only_rechecks(self):
        with self.open() as current:
            op.run_job(current, self.key, False)
        with self.open() as current:
            op.run_job(current, self.key, True)
            current.finish(self.key, lambda _: True)
        self.promote.assert_called_once()
        self.assertEqual(self.verify.call_count, 2)


class RuntimeTools(unittest.TestCase):
    def test_private_layout_writable_group_repaired_only_for_known_paths(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            data = home / ".local/share/solo-vps"
            tools = data / "toolchain"
            venv, collections = tools / "qa", tools / "ansible-collections"
            exe = venv / "bin/ansible-playbook"
            exe.parent.mkdir(parents=True)
            collections.mkdir()
            exe.write_text("fixture")
            for p in (home / ".local", home / ".local/share", data):
                p.chmod(0o700)
            for p in (tools, venv, collections, exe.parent, exe):
                p.chmod(0o775)
            runtime_access.secure_default(venv, collections, home)
            for p in (tools, venv, collections, exe.parent, exe):
                self.assertEqual(p.stat().st_mode & 0o777, 0o755)
            exe.unlink()
            outside = home / "unrelated"
            outside.write_text("unrelated")
            outside.chmod(0o775)
            exe.symlink_to(outside)
            with self.assertRaises(ValueError):
                runtime_access.secure_default(venv, collections, home)
            self.assertEqual(outside.stat().st_mode & 0o777, 0o775)


class ComposeLifecycle(unittest.TestCase):
    def setUp(self):
        self.ref = host.image(TARGET["version"], DIGEST)
        self.model = {"image": self.ref, "ports": [
            {"target": int(key.split("/")[0]), "published": port, "protocol": "tcp", "host_ip": "127.0.0.1"}
            for key, port in host.PORTS.items()]}
        self.current_env = BASE_ENV
        self.starts = 0
        self.live = stable.BASE_DIGEST
        self.plan = {"origin": dict(OBSERVED, tag="4.7.10", environment=host.setup_host.digest(BASE_ENV)),
                     "target": dict(TARGET, required_migrations=["new_file"])}
        ctx = contextlib.ExitStack()
        self.addCleanup(ctx.close)
        self.current_marker = host.marker("admin", "4.7.10")
        ctx.enter_context(patch.object(host, "private", side_effect=self.private))
        ctx.enter_context(patch.object(host, "atomic", side_effect=self.write))
        ctx.enter_context(patch.object(host, "docker", side_effect=self.docker))
        ctx.enter_context(patch.object(host, "inspect_image", return_value=DIGEST))
        ctx.enter_context(patch.object(host, "compose", side_effect=self.compose))
        ctx.enter_context(patch.object(host, "runtime", return_value=DIGEST))
        ctx.enter_context(patch.object(host, "check_queue"))
        ctx.enter_context(patch.object(host, "identify", return_value={}))
        ctx.enter_context(patch.object(host, "components", return_value=OBSERVED["components"]))

    def private(self, path, uid):
        self.assertIn(path, (host.ENV, host.MARKER))
        return self.current_env if path == host.ENV else self.current_marker

    def write(self, path, data, uid=0):
        if path == host.ENV:
            self.current_env = data
        else:
            self.assertEqual(path, host.MARKER)
            self.current_marker = data

    def docker(self, *args):
        if args[0] == "inspect":
            return self.live
        self.assertIn("SELECT migration FROM migrations", args[4])
        return "new_file"

    def compose(self, *args, latest_image=None):
        if args[0] == "config":
            return json.dumps({"services": {"coolify": self.model}})
        self.assertEqual(args[0], "up")
        self.assertEqual(args[-1], "coolify")
        self.assertIn("--no-deps", args)
        self.assertIn("never", args)
        self.live = DIGEST
        self.starts += 1

    def test_promote_then_lost_reply_and_recheck(self):
        for _ in range(2):
            host.promote(SESSION, self.plan, DIGEST)
        self.assertEqual(self.starts, 1)
        self.assertEqual(self.current_marker, host.marker("admin", "4.7.10"))
        host.verify(SESSION, self.plan, DIGEST)
        self.assertEqual(self.current_marker, host.marker("admin", "4.7.11"))
        self.current_env = BASE_ENV
        with self.assertRaisesRegex(stable.Blocked, "ENV_DRIFT"):
            host.verify(SESSION, self.plan, DIGEST)

    def test_never_change_env_on_unexpected_compose_ports(self):
        self.model["ports"][1]["host_ip"] = "0.0.0.0"
        with self.assertRaisesRegex(stable.Blocked, "COMPOSE_DRIFT"):
            host.promote(SESSION, self.plan, DIGEST)
        self.assertEqual(self.starts, 0)
        self.assertEqual(self.current_env, BASE_ENV)

    def test_missing_migrations(self):
        with self.assertRaisesRegex(stable.Blocked, "MIGRATIONS_PENDING"):
            host.check_migrations({"required_migrations": ["another_file"]})

    def test_unknown_container_is_never_recreated(self):
        self.live = "sha256:" + "f"*64
        with self.assertRaisesRegex(stable.Blocked, "IMAGE_DRIFT"):
            host.promote(SESSION, self.plan, DIGEST)
        self.assertEqual(self.starts, 0)
