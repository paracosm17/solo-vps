"""Filesystem tests use a directory descriptor, never the machine's /etc."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import agent_guide as guide


class GuideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        original = guide.read
        self.enterContext(patch.object(guide, "read", lambda fd, name: original(fd, name, uid=os.getuid())))
        self.enterContext(patch.object(guide, "directory", self.folder))

    @contextmanager
    def folder(self, *args, **kwargs):
        yield self.fd

    def test_publish_promote_and_repeat(self):
        self.assertEqual(guide.inspect()["reason_code"], "GUIDE_MISSING")
        self.assertTrue(guide.reconcile(self.fd, "single", False))
        self.assertFalse(list(self.root.iterdir()))
        for role in ("single", "prod"):
            self.assertTrue(guide.reconcile(self.fd, role, True))
            self.assertEqual(guide.inspect()["role"], role)
            before = {p: p.stat().st_ino for p in self.root.iterdir()}
            self.assertFalse(guide.reconcile(self.fd, role, True))
            self.assertEqual(before, {p: p.stat().st_ino for p in self.root.iterdir()})
        with self.assertRaises(guide.Conflict):
            guide.reconcile(self.fd, "single", True)

    def test_external_marker_prevents_mixed_ownership_and_publication(self):
        from scripts import operator_notes as external

        self.root.chmod(0o755)
        for name, data in external.files("edge").items():
            guide.create_new(self.fd, name, data)
        self.assertEqual(external.inspect()["role"], "external-edge")
        self.assertEqual(guide.inspect()["reason_code"], "GUIDE_CONFLICT")
        for role in guide.ROLES:
            for name, data in guide.notes(role).items():
                (self.root / name).write_bytes(data)
            before = {p: p.read_bytes() for p in self.root.iterdir()}
            self.assertEqual(external.inspect()["reason_code"], "GUIDE_CONFLICT")
            for write in (False, True):
                with self.assertRaises(guide.Conflict):
                    guide.reconcile(self.fd, role, write)
            self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        for name in guide.notes("single"):
            (self.root / name).unlink()
        self.assertEqual(external.inspect()["reason_code"], "GUIDE_CONFLICT")
        with self.assertRaises(guide.Conflict):
            guide.reconcile(self.fd, "single", True)

    def test_historical_guides_remain_readable_without_rewriting(self):
        from scripts import operator_notes as external
        from scripts.operator_release import REPOSITORY
        self.root.chmod(0o755)
        for role in (*guide.ROLES, *external.ROLES):
            with self.subTest(role=role):
                for path in self.root.iterdir():
                    path.unlink()
                panel = role in external.ROLES
                docs = external.documents(role) if panel else guide.notes(role)
                self.assertIn(b"smisla-net/solo-vps", docs["AGENTS.md"])
                docs["AGENTS.md"] = docs["AGENTS.md"].replace(b"smisla-net/solo-vps", REPOSITORY.encode())
                if panel:
                    marker = external.encode({k: external.digest(v) for k, v in docs.items()})
                    docs[external.OWNER] = marker
                for name, data in docs.items():
                    path = self.root / name
                    path.write_bytes(data)
                    path.chmod(0o644)

                def snapshot():
                    return {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.iterdir()}

                before = snapshot()
                self.assertEqual(external.inspect()["role"], "external-" + role if panel else role)
                self.assertEqual(snapshot(), before)
                if panel:
                    self.assertEqual(external.matched_marker(self.fd, role), marker)
                    (self.root / external.OWNER).write_bytes(external.files(role)[external.OWNER])
                    self.assertEqual(external.inspect()["reason_code"], "GUIDE_CONFLICT")
                    (self.root / external.OWNER).write_bytes(marker)
                else:
                    self.assertFalse(guide.reconcile(self.fd, role, True))
                    self.assertEqual(snapshot(), before)
                (self.root / "AGENTS.md").write_bytes(docs["AGENTS.md"] + b" ")
                self.assertEqual(external.inspect()["reason_code"], "GUIDE_CONFLICT")

    def test_modified_note_prevents_transition(self):
        guide.reconcile(self.fd, "single", True)
        note = self.root / "AGENTS.md"
        note.write_text("owner override")
        with self.assertRaises(guide.Conflict):
            guide.reconcile(self.fd, "prod", True)
        self.assertEqual(guide.inspect()["reason_code"], "GUIDE_CONFLICT")
        self.assertEqual(note.read_text(), "owner override")

    def test_links_fifo_and_unexpected_owner_content(self):
        foreign = self.root / "mine"
        foreign.write_text("private marker")
        note = self.root / "INFRA.md"
        for create in (lambda: note.symlink_to(foreign), lambda: note.hardlink_to(foreign),
                       lambda: os.mkfifo(note), lambda: note.write_text("other")):
            create()
            with self.assertRaises((OSError, ValueError)):
                guide.reconcile(self.fd, "ingress", True)
            self.assertFalse((self.root / "AGENTS.md").exists())
            self.assertNotIn("private marker", json.dumps(guide.inspect()))
            self.assertEqual(foreign.read_text(), "private marker")
            note.unlink()

    def test_existing_home_file_is_preserved(self):
        note = self.root / "AGENTS.md"
        self.assertEqual(guide.pointer(self.root, os.getuid()), "CREATED")
        self.assertEqual(guide.pointer(self.root, os.getuid()), "PRESENT")
        note.write_text("owner")
        self.assertEqual(guide.pointer(self.root, os.getuid()), "PRESERVED")
        self.assertEqual(note.read_text(), "owner")

    def test_create_race_does_not_replace(self):
        create = guide.create_new
        def raced(fd, name, data):
            (self.root / name).write_text("existing")
            create(fd, name, data)
        with patch.object(guide, "create_new", raced):
            self.assertEqual(guide.pointer(self.root, os.getuid()), "PRESERVED")
        self.assertEqual((self.root / "AGENTS.md").read_text(), "existing")


class DiscoveryTests(unittest.TestCase):
    def test_inspect_has_one_public_result(self):
        cli = Path(__file__).resolve().parents[1] / "bin/solo-vps"
        result = subprocess.run([cli, "inspect", "--json"], capture_output=True, timeout=10)
        doc = json.loads(result.stdout)
        self.assertEqual(result.returncode, doc["exit_code"])
        self.assertTrue(doc["read_only"])
        self.assertEqual(doc["guide"], "/etc/solo-vps/AGENTS.md")
        self.assertEqual(doc["guide_version"], 1)
