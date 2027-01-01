"""Offline Stable-channel lifecycle. No Docker engine or live endpoint is used."""
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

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
            "container_id": "d"*64,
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
    def test_stable_matches_machine_arch_and_recorded_release_before_any_change(self):
        machine = b"e" * 32 + b"\n"
        identity = dict(ubuntu="26.04", machine=host.setup_host.digest(machine),
                        manifest=host.setup_host.digest(machine))
        session = dict(identity=identity, admin="ops", domain="panel.solo.test", host="192.0.2.2")
        with tempfile.TemporaryDirectory() as raw, \
                patch.object(host, "DATA", Path(raw)), patch.object(host, "SOURCE", Path(raw)), \
                patch.object(Path, "read_bytes", return_value=machine), \
                patch.object(host.setup_host, "usable_addresses", return_value={session["host"]}), \
                patch.object(host.platform, "freedesktop_os_release") as distro, \
                patch.object(host.platform, "machine") as arch:
            for version, codename in (("24.04", "noble"), ("26.04", "resolute")):
                release = dict(ID="ubuntu", VERSION_ID=version, VERSION_CODENAME=codename)
                identity["ubuntu"] = version
                distro.return_value, arch.return_value = release, "x86_64"
                host.check_identity(session)
                for change in [dict(VERSION_ID="22.04"), dict(ID="debian"),
                               dict(VERSION_CODENAME="foreign"), dict(VERSION_CODENAME=None)]:
                    distro.return_value = release | change
                    with self.subTest(version=version, change=change), self.assertRaisesRegex(
                            host.Blocked, "HOST_MISMATCH"):
                        host.check_identity(session)
                distro.return_value = release
                arch.return_value = "aarch64"
                with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                    host.check_identity(session)
            arch.return_value = "x86_64"
            with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                host.check_identity(session | dict(recovery={}))
            identity["ubuntu"] = "24.04"
            with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                host.check_identity(session)
            distro.return_value = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
            del identity["ubuntu"]
            system = dict(schema="solo-vps.system.v1", distribution="debian", version="13",
                          codename="trixie", architecture="amd64")
            identity["system"] = system
            with patch.object(host.setup_host.setup_guard, "debian_amd64", return_value=False):
                with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                    host.check_identity(session)
            with patch.object(host.setup_host.setup_guard, "debian_amd64", return_value=True):
                host.check_identity(session)
            with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                host.check_identity(session | dict(recovery={}))
            for change in (dict(ubuntu="24.04"), dict(system=dict(system, schema="solo-vps.system.v2")),
                           dict(system=dict(system, architecture="arm64")), dict(system="debian-13")):
                with self.subTest(change=change), self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                    host.check_identity(session | dict(identity=identity | change))
            arch.return_value = "aarch64"
            with self.assertRaisesRegex(host.Blocked, "HOST_MISMATCH"):
                host.check_identity(session)

    def test_platform_checks_receipt_before_reconciling_and_skips_mutations(self):
        playbook = yaml.safe_load((stable.ROOT / "ansible/playbooks/coolify.yml").read_bytes())
        tasks = playbook[-1]["tasks"]
        receipt, = [i for i, task in enumerate(tasks) if "solo_vps_stable_receipt" in task]
        roles = {task["ansible.builtin.import_role"]["tasks_from"]: i for i, task in enumerate(tasks)
                 if "ansible.builtin.import_role" in task}
        for role in ("resume-install", "readiness", "install", "reconcile-runtime-access", "reconcile-proxy"):
            self.assertLess(receipt, roles[role])
        cleanup, = [task for task in tasks if "ansible.builtin.file" in task]
        for task in (tasks[roles["reconcile-runtime-access"]], tasks[roles["reconcile-proxy"]], cleanup):
            self.assertEqual(task["when"], "solo_vps_platform_patch.selected | length == 0")
        verify = tasks[roles["verify"]]
        self.assertIn("solo_vps_platform_patch.selected | length > 0",
                      verify["vars"]["solo_vps_coolify_read_only_sentinel_check"])

    def test_missing_checkpoint_reports_the_recovery_boundary(self):
        with tempfile.TemporaryDirectory() as home, patch.object(host, "CHECKPOINTS", Path(home) / "missing"):
            with self.assertRaisesRegex(stable.Blocked, "CHECKPOINT_INVALID"):
                host.verify_checkpoint("coolify-fixture")

    def test_pruned_image_can_only_be_reloaded_by_the_original_identity(self):
        ref = host.image(TARGET["version"], TARGET["digest"])
        with patch.object(host, "docker") as docker, patch.object(host, "inspect_image") as inspect:
            inspect.side_effect = [stable.Blocked("HOST_COMMAND_FAILED"), DIGEST]
            host.ensure_image(TARGET, DIGEST)
            docker.assert_called_once_with("pull", ref, timeout=600)
            inspect.assert_called_with(ref, TARGET["commit"], TARGET["digest"])
            inspect.side_effect = [stable.Blocked("HOST_COMMAND_FAILED"), stable.BASE_DIGEST]
            with self.assertRaisesRegex(stable.Blocked, "IMAGE_DRIFT"):
                host.ensure_image(TARGET, DIGEST)
            docker.reset_mock()
            inspect.side_effect = stable.Blocked("IMAGE_REVISION")
            with self.assertRaisesRegex(stable.Blocked, "IMAGE_REVISION"):
                host.ensure_image(TARGET, DIGEST)
            docker.assert_not_called()

    def test_reinstall_repairs_legacy_bundle_for_the_same_commit(self):
        sha = "a"*40

        def blobs(source, commit, names):
            self.assertEqual(commit, sha)
            return {name: (source / name).read_bytes() for name in names}

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home), \
                patch.object(operator_bootstrap, "verify_release", return_value={"commit": sha}), \
                patch.object(operator_bootstrap, "read_blobs", side_effect=blobs):
            with patch.object(operator_bootstrap, "STABLE_FILES", ()):
                binary = operator_bootstrap.install(stable.ROOT, "v0.4.0")
                old = binary.resolve().parents[1]
            self.assertFalse((old / "scripts/operator_stable.py").exists())
            for _ in range(2):
                self.assertEqual(operator_bootstrap.install(stable.ROOT, "v0.4.0"), binary)
                new = binary.resolve().parents[1]
                self.assertNotEqual(new, old)
                self.assertTrue(all((new / file).is_file() for file in op.SOURCE_FILES))
                self.assertTrue((old / "bin/solo-vps").is_file())
            (new / "scripts/operator_stable.py").write_text("modified")
            with self.assertRaises(operator_bootstrap.InstallationError):
                operator_bootstrap.install(stable.ROOT, "v0.4.0")
            self.assertEqual(binary.resolve().parents[1], new)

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
                     ["update", "--cancel-plan", "x"],
                     ["update", "--channel", "stable", "--cancel-plan", ""],
                     ["update", "--channel", "stable", "--cancel-plan", "x", "--json"],
                     ["update", "--channel", "stable", "--cancel-plan", "x", "--resume", "x"],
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
                            ("pull", DIGEST), ("ensure_image", None), ("prepare_checkpoint", "coolify-fixture"),
                            ("verify_checkpoint", None),
                            ("promote", "e"*64), ("verify", None)):
            setattr(self, name, stack.enter_context(patch.object(host, name, return_value=value)))
        with self.open() as current:
            self.key = stable.fingerprint(op.plan(current))

    def open(self):
        return lease.lease(write=True, path=self.path, owner=self.uid)

    def test_never_adopt_active_proxy_and_preserve_verified_workstation_proof(self):
        from tests.test_proxy_operation import ProxyOperationTests
        original = self.path.with_name("setup.json").read_bytes()
        for owner in ("f"*32, SESSION["installation_id"]):
            case = ProxyOperationTests()
            self.addCleanup(case.doCleanups)
            case.setUp()
            self.assertEqual(case.action("submit", installation=owner)["state"], "pending")
            self.path = case.reservation
            with lease.guard._reservation_directory(self.path, self.uid) as (_, fd):
                lease.guard.write_private(fd, "setup.json", self.uid, original)
            with self.assertRaises(lease.guard.GuardBusy), self.open():
                self.fail("active proxy writer admitted")
            case.complete_worker()
            self.assertEqual(case.action("release", installation=owner)["state"], "released")
            before = self.path.read_bytes()
            with self.open() as current:
                key = stable.fingerprint(op.plan(current))
                op.run_job(current, key, False)
                self.assertEqual(current.operation["generation"], 2)
                self.assertEqual(current.operation["installation_id"], SESSION["installation_id"])
                current.finish(key, lambda _: True)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(lease.guard.read_state(self.path, self.uid), "released")
            case.system.worker_path.with_name("operation.json").unlink()
            with self.assertRaises(lease.guard.GuardError), self.open():
                self.fail("unproven release admitted")

    def test_cancel_requires_unchanged_origin_exact_plan_no_marker_and_empty_scope(self):
        self.pull.side_effect = stable.Blocked("IMAGE_REVISION")
        with self.open() as current, self.assertRaisesRegex(stable.Blocked, "IMAGE_REVISION"):
            op.run_job(current, self.key, False)
        real = lease.lease
        with patch.object(lease, "lease", side_effect=lambda **kw: real(path=self.path, owner=self.uid, **kw)), \
                patch.object(op, "scope_empty", return_value=False) as empty, \
                patch.object(host, "check_untouched") as untouched:
            with self.assertRaisesRegex(stable.Blocked, "OPERATION_ACTIVE"):
                op.cancel(self.key)
            empty.return_value = True
            with self.assertRaisesRegex(stable.Blocked, "CANCEL_UNSAFE"):
                op.cancel("f"*64)
            host.PENDING.write_text("other")
            with self.assertRaisesRegex(stable.Blocked, "CANCEL_UNSAFE"):
                op.cancel(self.key)
            host.PENDING.unlink()
            untouched.side_effect = stable.Blocked("CANCEL_UNSAFE")
            with self.assertRaisesRegex(stable.Blocked, "CANCEL_UNSAFE"):
                op.cancel(self.key)
            untouched.side_effect = None
            self.inspect.side_effect = self.identify.side_effect = stable.Blocked("DISK")
            empty.side_effect = [True, False]
            with self.assertRaises(lease.guard.GuardBusy):
                op.cancel(self.key)
            empty.side_effect = None
            self.assertTrue(self.path.exists())
            self.assertEqual(op.cancel(self.key)["reason_code"], "PLAN_CANCELLED")
            untouched.assert_called_with(SESSION, OBSERVED)
        self.inspect.side_effect = self.identify.side_effect = None
        with self.open() as current:
            self.assertEqual(stable.fingerprint(op.plan(current)), self.key)
        self.promote.assert_not_called()

    def test_never_cancel_after_switch_even_if_marker_missing(self):
        self.verify.side_effect = stable.Blocked("MIGRATIONS_PENDING")
        with self.open() as current, self.assertRaises(stable.Blocked):
            op.run_job(current, self.key, False)
        host.PENDING.unlink()
        real = lease.lease
        with patch.object(lease, "lease", side_effect=lambda **kw: real(path=self.path, owner=self.uid, **kw)), \
                patch.object(op, "scope_empty", return_value=True), self.assertRaisesRegex(stable.Blocked, "CANCEL_UNSAFE"):
            op.cancel(self.key)
        with self.open() as current:
            self.assertEqual(current.job["phase"], "verifying")

    @unittest.skipUnless("fork" in multiprocessing.get_all_start_methods(), "requires POSIX fork")
    def test_worker_exit_at_each_persisted_boundary(self):
        # Real process death drops the lock without unwinding context managers.
        write = lease.Lease.write
        created = self.root / "created"

        def promote(*args):
            if not created.exists():
                created.write_text("once")
                if point == "recreated":
                    os._exit(73)
            return "e"*64

        def interrupt(current, name, doc):
            write(current, name, doc)
            if (name == lease.JOB and doc["phase"] == point) or (name == lease.ACTIVE and point == "receipt"):
                os._exit(73)

        def worker():
            with self.open() as current, patch.object(lease.Lease, "write", interrupt):
                op.run_job(current, self.key, False)

        self.promote.side_effect = promote
        for point in ("reserved", "pulled", "checkpoint", "switching", "recreated", "verifying", "receipt", "verified"):
            with self.subTest(point=point):
                child = multiprocessing.get_context("fork").Process(target=worker)
                child.start()
                child.join(10)
                if child.is_alive():
                    child.kill()
                    child.join()
                self.assertEqual(child.exitcode, 73)
                with self.open() as current:
                    self.assertEqual(op.run_job(current, self.key, True)["reason_code"], "VERIFIED")
                    current.finish(self.key, lambda _: True)
                self.assertEqual(created.read_text(), "once")
                self.assertFalse(host.PENDING.exists())
                self.assertFalse(self.path.exists())
                self.assertFalse(self.path.with_name(lease.JOB).exists())
                self.path.with_name(lease.ACTIVE).unlink()
                created.unlink()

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

    def test_image_unavailable_after_checkpoint_stays_before_switch(self):
        self.ensure_image.side_effect = stable.Blocked("HOST_COMMAND_FAILED")
        with self.open() as current, self.assertRaisesRegex(stable.Blocked, "HOST_COMMAND_FAILED"):
            op.run_job(current, self.key, False)
        self.assertFalse(host.PENDING.exists())
        self.promote.assert_not_called()
        self.ensure_image.side_effect = None
        with self.open() as current:
            self.assertEqual(current.job["phase"], "checkpoint")
            op.run_job(current, self.key, True)
            current.finish(self.key, lambda _: True)
        self.prepare_checkpoint.assert_called_once()
        self.ensure_image.assert_called_with(TARGET, DIGEST)
        self.promote.assert_called_once()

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
        self.container_id = OBSERVED["container_id"]
        self.state = "running"
        self.service = "coolify"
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
        ctx.enter_context(patch.object(host, "runtime", side_effect=lambda *a, **kw: {"Id": self.container_id}))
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
        if args == ("container", "inspect", "coolify"):
            if self.state == "missing":
                raise stable.Blocked("HOST_COMMAND_FAILED")
            return json.dumps([{"Id": self.container_id, "Name": "/coolify", "Image": self.live,
                                "State": {"Status": self.state, "Running": self.state == "running",
                                          "Health": {"Status": "healthy"}},
                                "Config": {"Image": self.ref if self.live == DIGEST else host.image("4.7.10"),
                                           "Labels": {"com.docker.compose.service": self.service}}}])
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
        self.container_id = "e"*64
        self.starts += 1

    def test_promote_then_lost_reply_and_recheck(self):
        for _ in range(2):
            host.promote(SESSION, self.plan, DIGEST)
        self.assertEqual(self.starts, 1)
        self.assertEqual(self.current_marker, host.marker("admin", "4.7.10"))
        host.verify(SESSION, self.plan, DIGEST, self.container_id)
        self.assertEqual(self.current_marker, host.marker("admin", "4.7.11"))
        self.current_env = BASE_ENV
        with self.assertRaisesRegex(stable.Blocked, "ENV_DRIFT"):
            host.verify(SESSION, self.plan, DIGEST, self.container_id)

    def test_missing_stopped_or_foreign_panel_is_never_recreated(self):
        for self.state in ("missing", "created", "exited", "restarting"):
            with self.subTest(state=self.state), self.assertRaisesRegex(stable.Blocked, "RECONCILE_CONTAINER"):
                host.promote(SESSION, self.plan, DIGEST)
        self.state = "running"
        self.service = "other"
        with self.assertRaisesRegex(stable.Blocked, "RECONCILE_CONTAINER"):
            host.promote(SESSION, self.plan, DIGEST)
        self.service = "coolify"
        self.container_id = "f"*64
        with self.assertRaisesRegex(stable.Blocked, "RECONCILE_CONTAINER"):
            host.promote(SESSION, self.plan, DIGEST)
        self.assertEqual(self.starts, 0)
        self.assertEqual(self.current_env, BASE_ENV)

    def test_cancellation_proves_original_container_marker_and_env_locally(self):
        origin = self.plan["origin"]
        with patch.object(host, "check_identity") as identity, patch.object(host, "check_edge") as network:
            host.check_untouched(SESSION, origin)
            for name, value in (("container_id", "e"*64), ("tag", "4.7.9"), ("version", "4.7.9"),
                                ("environment", "b"*64), ("image_id", DIGEST)):
                with self.subTest(name=name), self.assertRaisesRegex(stable.Blocked, "CANCEL_UNSAFE"):
                    host.check_untouched(SESSION, dict(origin, **{name: value}))
            identity.assert_called_with(SESSION)
            network.assert_not_called()

    def test_partial_switch_and_replacement_cannot_commit(self):
        started = host.promote(SESSION, self.plan, DIGEST)
        self.state = "created"
        with self.assertRaisesRegex(stable.Blocked, "RECONCILE_CONTAINER"):
            host.promote(SESSION, self.plan, DIGEST)
        self.state = "running"
        self.container_id = "f"*64
        with self.assertRaisesRegex(stable.Blocked, "RECONCILE_CONTAINER"):
            host.verify(SESSION, self.plan, DIGEST, started)
        self.assertEqual(self.current_marker, host.marker("admin", "4.7.10"))
        self.assertEqual(self.starts, 1)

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
