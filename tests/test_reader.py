"""Compare and roll back only the selected status reader."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import operator_fleet as fleet, operator_notes as notes, operator_reader as reader
from scripts.existing_common import Stop, encode, save
from tests.test_custody import fixture, c


class Reader(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root/"solo-observer"
        self.state.mkdir(mode=0o700)
        self.dirs = []
        files = fixture()
        for key in c.REGISTRATIONS:
            directory = (self.root/".local/share/solo-vps"/key).parent
            directory.mkdir(parents=True, mode=0o700)
            save(directory/"installation.json", files[key].replace(b"b"*40, reader.LEGACY.encode()))
            self.dirs.append(directory)

    def test_reject_legacy_pending_and_wrong_order(self):
        records = reader.registrations(self.dirs)
        self.assertNotEqual(*[v["installation_id"] for v in records])
        with self.assertRaises((Stop, KeyError)):
            reader.registrations(self.dirs[::-1])
        for name in ("operation-journal.json", "proxy-operation.json"):
            marker = self.dirs[0]/name
            marker.touch()
            with self.assertRaisesRegex(Stop, "REVIEW_JOURNAL"):
                reader.registrations(self.dirs)
            marker.unlink()

    def test_observer_and_separate_approval(self):
        summary = fleet.demo()
        _, observer = fleet.inspect(summary)
        save(self.state/fleet.MARK, encode(observer))
        candidate = "f"*40
        key = dict(schema=reader.SCHEMA, previous=reader.LEGACY, selected=candidate,
                   observer=reader.digest(encode(observer)), controller="a"*64,
                   inputs=dict(config="d"*64, inventory="e"*64))
        args = argparse.Namespace(state=self.state, action="select", approve_plan="a"*64, commit=candidate)
        with ExitStack() as stack:
            uid = os.getuid() or 1000
            stack.enter_context(patch.object(reader, "os", wraps=os))
            reader.os.getuid.return_value = reader.os.geteuid.return_value = uid
            stack.enter_context(patch.object(reader.pwd, "getpwuid", return_value=argparse.Namespace(pw_dir=self.root)))
            stack.enter_context(patch.object(Path, "home", return_value=self.root))
            stack.enter_context(patch.object(reader, "selection", return_value=(key, dict(plan_id="b"*64, changes=0))))
            with self.assertRaisesRegex(Stop, "APPROVAL_MISMATCH"):
                reader.run(args)
            args.approve_plan = "b"*64
            self.assertEqual(reader.run(args)["changes"], 1)
            self.assertEqual(reader.run(args)["changes"], 0)
            with self.assertRaisesRegex(Stop, "READER_SELECTED"):
                fleet.observe(argparse.Namespace(action="forget-plan", state=self.state))
            args.action = "rollback"
            with self.assertRaisesRegex(Stop, "APPROVAL_MISMATCH"):
                reader.run(args)
            args.action = "rollback-plan"
            args.approve_plan = reader.run(args)["plan_id"]
            args.action = "rollback"
            self.assertEqual(reader.run(args)["reason_code"], "READER_REMOVED")
            self.assertEqual(fleet.receipt(self.state), observer)
            self.assertFalse((self.state/reader.MARK).exists())

    def test_real_status_projection_with_audit_skipped(self):
        from scripts.operator_queries import status_response
        from tests.test_operator_versions import fixture as baseline, NOW
        release, manifest, record, observation = baseline(9)
        observation.update(stable="verified", managed_version="4.7.13")
        observation["runtime"].update(observed_coolify="4.7.13")
        observation["checks"] = dict(passed=["managed_marker", "target_operation_guard",
                                             "coolify_container", "traefik_container"], failed=[], skipped=["audit"])
        status = status_response(release, manifest, observation, None, allow_stable=True, now=NOW)
        with patch.object(reader, "verify_checkout"), patch.object(reader.subprocess, "run") as run:
            run.return_value = argparse.Namespace(returncode=0, stdout=encode(status))
            paths = (self.state, reader.LEGACY, self.root, self.dirs[1].parent, release)
            self.assertEqual(reader.read_status(*paths)["channel"], "stable")
            status["checks"]["skipped"].append("target_operation_guard")
            run.return_value.stdout = encode(status)
            with self.assertRaisesRegex(Stop, "UNVERIFIED_STATUS"):
                reader.read_status(*paths)

    def test_external_guides_separate_from_mini(self):
        for role in notes.ROLES:
            files = notes.files(role)
            for label in ("Network operator", "Platform operator", "Backup operator", "fleet status"):
                self.assertIn(label.encode(), files["INFRA.md"])
            self.assertNotIn(b"mini status", files["INFRA.md"])
            self.assertNotEqual(files["AGENTS.md"], notes.guide.notes("single")["AGENTS.md"])
