"""Offline controller tests. No virtualization, network, SSH or Docker required."""
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import prove_disposable_clean_target as proof
from scripts import solo_lab as lab
from scripts import solo_lab_platform as platform


class LabTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.token = "svlab-0123456789abcdef"
        self.work = self.root / "current"
        self.work.mkdir(mode=0o700)
        (self.work / "owner").write_text(self.token)
        self.record = self.root / ".guest"
        info = self.work.stat()
        self.record.write_text(f"{info.st_dev}:{info.st_ino}:{self.token}")

    def test_rejects_other_vm_before_power_or_delete(self):
        (self.work / "owner").write_text("svlab-0011223344556677")
        with patch.object(lab, "monitor") as monitor, self.assertRaises(ValueError):
            lab.destroy(self.root)
        monitor.assert_not_called()
        self.assertTrue(self.work.exists())

    def test_refuses_replaced_directory_even_with_copied_owner(self):
        self.work.rename(self.root / "previous")
        self.work.mkdir(mode=0o700)
        (self.work / "owner").write_text(self.token)
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.assertTrue(self.work.exists())

    def test_refuses_symbolic_link_and_running_pid(self):
        (self.work / "qemu.pid").write_text(str(os.getpid()))
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.work.rename(self.root / "other")
        self.work.symlink_to(self.root / "other")
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.assertTrue(self.work.is_symlink())

    def test_stopped_vm_teardown_preserves_siblings(self):
        (self.work / "qemu.pid").write_text("9999999999")
        (self.root / "other").touch()
        lab.destroy(self.root)
        self.assertFalse(self.work.exists())
        self.assertFalse(self.record.exists())
        self.assertTrue((self.root / "other").exists())

    def test_no_overwrite_or_foreign_command_interpolation(self):
        with patch.object(lab, "network") as net, self.assertRaises(ValueError):
            lab.create(self.root, "26.04")
        net.assert_not_called()
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        for name in ("", "relative", str(self.root / "x$y"), str(self.root / "x;z"), str(lab.ROOT)):
            with self.subTest(name=name), patch.dict(os.environ, SOLO_VPS_LAB_ROOT=name), \
                    patch.object(os, "geteuid", return_value=1000), self.assertRaises(ValueError):
                with lab.lab():
                    self.fail("entered invalid directory")

    def test_transport_does_not_inherit_host_access(self):
        bad = dict(CONFIG="elsewhere", INVENTORY="elsewhere", ANSIBLE_SSH_EXECUTABLE="elsewhere",
                   SSH_AUTH_SOCK="elsewhere", MAKEFLAGS="INVENTORY=elsewhere", MAKEFILES="/other",
                   MFLAGS="bad", MAKEOVERRIDES="bad", ANSIBLE_CONFIG="elsewhere",
                   ANSIBLE_SSH_ARGS="-o ForwardAgent=yes", ANSIBLE_PRIVATE_KEY_FILE="/other")
        with patch.dict(os.environ, bad):
            env = proof.make_env(self.work, self.root, self.work / "key", self.work / "hosts")
        self.assertEqual(env["INVENTORY"], str(self.root))
        self.assertEqual(env["CONFIG"], str(self.work))
        self.assertEqual(env["ANSIBLE_PRIVATE_KEY_FILE"], str(self.work / "key"))
        self.assertFalse(set(bad).difference(("INVENTORY", "CONFIG", "ANSIBLE_SSH_ARGS",
                                             "ANSIBLE_PRIVATE_KEY_FILE")).intersection(env))
        args = proof.ssh_command(self.work / "key", self.work / "hosts", "ops", lab.GUEST, "true")
        for required in ("-F /dev/null", "IdentityAgent=none", "ControlPath=none", "ForwardAgent=no",
                         "StrictHostKeyChecking=yes", "GlobalKnownHostsFile=/dev/null"):
            self.assertIn(required, " ".join(args))
            self.assertIn(required, env["ANSIBLE_SSH_ARGS"] + " " + env["ANSIBLE_SSH_COMMON_ARGS"])

    def test_dirty_tree_has_own_identity(self):
        (self.root / ".git").mkdir()
        head = subprocess.CompletedProcess([], 0, stdout="0" * 40)
        dirty = subprocess.CompletedProcess([], 0, stdout=b" M changed")
        with patch.object(subprocess, "run", side_effect=[head, dirty, head, dirty]):
            first = proof.tree_fingerprint(self.root)
            (self.work / "owner").write_text("new")
            self.assertNotEqual(first, proof.tree_fingerprint(self.root))
        self.assertTrue(first.startswith("tree-sha256:"))

    def test_bad_fingerprint_on_reboot_keeps_last_good_pin(self):
        known = self.work / "known_hosts"
        known.write_text("original")
        with patch.object(proof, "run_capture", side_effect=["new", "256 SHA256:different"]), \
                self.assertRaises(proof.ProofError):
            proof.ssh_keyscan(lab.GUEST, "SHA256:expected", known)
        self.assertEqual(known.read_text(), "original")
        with patch.object(proof, "run_capture", side_effect=["new", "256 SHA256:expected"]):
            proof.ssh_keyscan(lab.GUEST, "SHA256:expected", known)
        self.assertEqual(known.read_text(), "new\n")

    def test_origin_is_not_a_replacement(self):
        backup = self.root / "backups" / (self.token + "-4.7.10")
        backup.mkdir(parents=True, mode=0o700)
        (backup / "evidence.json").write_text(json.dumps(dict(ubuntu="24.04", guest=self.token)))
        guest = Mock(root=self.root, version="24.04", token=self.token)
        with self.assertRaises(ValueError):
            platform.Guest.recover(guest, backup)
        guest.upload.assert_not_called()

    def test_stable_requires_exact_lab_candidate_before_approval(self):
        plan = dict(reason_code="STABLE_PATCH", installed="4.7.10", target="4.7.11",
                    commit=platform.PATCH_COMMIT, digest=platform.PATCH_IMAGE, migrations=4, plan_id="a" * 64)
        self.assertEqual(platform.qualified_plan(plan), plan["plan_id"])
        for key, value in dict(reason_code="CURRENT", target="4.7.12", installed="4.7.9",
                               commit="1" * 40, digest="sha256:" + "0" * 64, migrations=5, plan_id=None).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                platform.qualified_plan({**plan, key: value})

    def test_mutated_guest_cannot_rebaseline_workload(self):
        guest = Mock(work=self.work)
        guest.app_state.return_value = dict(file="1" * 64, containers=["2" * 64, "3" * 64])
        platform.Guest.witness(guest)
        for field, value in (("file", "4" * 64), ("containers", ["5" * 64, "3" * 64])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                guest.app_state.return_value = dict(file="1" * 64, containers=["2" * 64, "3" * 64])
                guest.app_state.return_value[field] = value
                platform.Guest.witness(guest)
                platform.Guest.check_app(guest)
        guest.get.assert_not_called()

    def test_core_provenance_retains_scope_and_hash_without_identifiers(self):
        (self.work / "version").write_text("26.04")
        (self.work / "image-sha256").write_text("0" * 64)
        with patch.object(proof, "tree_fingerprint", return_value="git:" + "a" * 40):
            lab.evidence(self.root, "boot")
            result = self.root / "results" / self.token
            (result / "clean-target-evidence.json").write_text("{}")
            lab.evidence(self.root, "test-install")
        raw = (result / "lab.jsonl").read_text()
        self.assertNotIn(self.token, raw)
        self.assertNotIn(lab.GUEST, raw)
        self.assertNotIn(str(self.root), raw)
        boot, core = map(json.loads, raw.splitlines())
        self.assertEqual(boot["guest"], "QEMU/KVM")
        self.assertEqual(core["core_sha256"], hashlib.sha256(b"{}").hexdigest())

    def test_export_rejects_mismatch_duplicates_and_tampering(self):
        files = {"release": b"4.7.10", "counts": b"1|1|42", "canary": b"random",
                 "app.dump": b"PGDMP", "coolify-db.dump": b"PGDMP", "control-plane.tar.gz": b"fixture"}
        hashes = {n: hashlib.sha256(files[n]).hexdigest() for n in platform.EXPORTS[:2]}
        files["checkpoint.json"] = json.dumps({"files": hashes}).encode()

        def archive(extra=None):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as tar:
                for name, data in list(files.items()) + (extra or []):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            return stream.getvalue()

        self.assertEqual(platform.check_export(archive(), "4.7.10"), hashlib.sha256(b"random").hexdigest())
        with self.assertRaises(ValueError):
            platform.check_export(archive(), "4.7.8")
        for name in ("release", "../extra"):
            with self.assertRaises(ValueError):
                platform.check_export(archive([(name, b"x")]), "4.7.10")
        files["coolify-db.dump"] += b"x"
        with self.assertRaises(ValueError):
            platform.check_export(archive(), "4.7.10")

    def test_failed_core_never_advances_to_another_guest(self):
        with patch.object(lab, "create") as create, patch.object(lab, "destroy") as destroy, \
                patch.object(lab, "core", side_effect=ValueError("failed")), self.assertRaises(ValueError):
            lab.suite(self.root, "full")
        create.assert_called_once_with(self.root, "26.04")
        destroy.assert_not_called()

    def test_full_matrix_is_serial_and_restores_to_new_guest(self):
        calls = []
        with ExitStack() as stack:
            for action in ("create", "core", "destroy"):
                stack.enter_context(patch.object(lab, action, side_effect=lambda *args, name=action:
                                                 calls.append((name, *args[1:]))))
            guests = [Mock(token=self.token) for _ in range(14)]
            stack.enter_context(patch.object(lab, "evidence"))
            stack.enter_context(patch.object(platform, "Guest", side_effect=guests))
            lab.suite(self.root, "full")
        self.assertEqual(calls, [("create", "26.04"), ("core",), ("destroy",),
                                 ("create", "24.04"), ("core",), ("destroy",),
                                 ("create", "26.04"), ("destroy",),
                                 ("create", "24.04"), ("destroy",), ("create", "24.04"), ("destroy",)])
        guests[2].reviewed.assert_called_once()
        guests[7].stable.assert_called_once()
        guests[9].postcheck.assert_called_once_with()
        guests[11].recover.assert_called_once_with(self.root / "backups" / (self.token + "-4.7.10"))
