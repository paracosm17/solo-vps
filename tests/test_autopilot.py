"""Offline verification using ephemeral local OpenSSH identities."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import operator_autopilot as auto
from scripts import operator_mini as mini
from scripts.mini_model import Blocked
from tests import test_mini


class AutopilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.enterContext(patch.object(auto, "AUTHORITY", self.root))
        self.key = self.root / "owner"
        self.path = self.root / "permit"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture",
                        "-f", self.key], check=True, capture_output=True)
        self.key.with_suffix(".pub").chmod(0o600)
        test_mini.ReplayTests.setUp(self)
        self.raw = auto.request(auto.ACTIVATE, self.plan)

    def sign(self, data=None):
        raw = json.dumps(data or self.raw).encode()
        self.path.write_bytes(raw)
        sig = self.path.with_suffix(".sig")
        sig.write_bytes(subprocess.run(["ssh-keygen", "-Y", "sign", "-n", auto.NAMESPACE,
                                        "-f", self.key], input=raw, capture_output=True, check=True).stdout)
        for file in (sig, self.path):
            file.chmod(0o600)

    def grant(self):
        return auto.Grant(self.path, auto.ACTIVATE)

    def test_authentication_and_scope(self):
        self.sign()
        self.grant()
        self.path.write_bytes(self.path.read_bytes()+b" ")
        with self.assertRaisesRegex(Blocked, "SIGNATURE_INVALID"):
            self.grant()
        for change in (dict(action=auto.REPLACE), dict(generation=True), dict(generation=2),
                       dict(unknown=False), dict(executor="f"*64), dict(operation=".."),
                       dict(expires=self.raw["expires"]+1), dict(issued=1, expires=2)):
            self.sign(dict(self.raw, **change))
            with self.assertRaises(Blocked):
                self.grant()
        self.assertFalse(self.events)

    def test_expiry_before_write_no_renewal(self):
        self.sign()
        grant = self.grant()
        with patch.object(auto.time, "time", return_value=grant.data["expires"]):
            with self.assertRaisesRegex(Blocked, "PERMIT_EXPIRED"):
                auto.activate(None, grant)
        self.assertFalse(any(self.records.values()))

    def test_loss_of_authority_after_effect(self):
        self.sign()
        def revoke(index, phase):
            if index == 2 and phase == "after":
                self.path.unlink()
        with self.assertRaises(OSError):
            auto.activate(None, self.grant(), hook=revoke)
        self.assertEqual(self.records["prod"]["cursor"], 2)
        self.assertNotIn(("activate", "ingress"), self.events)

    def test_crash_replay_same_operation_only(self):
        self.sign()
        def pause(index, phase):
            if index == 4 and phase == "after":
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            auto.activate(None, self.grant(), hook=pause)
        before = copy.deepcopy(self.records)
        self.sign(auto.request(auto.ACTIVATE, self.plan))
        with self.assertRaisesRegex(Blocked, "PERMIT_MISMATCH"):
            auto.activate(None, self.grant())
        self.assertEqual(before, self.records)
        self.sign()
        self.assertEqual(auto.activate(None, self.grant())["coverage"], "RESUMED")
        saved = copy.deepcopy(self.records)
        self.assertEqual(auto.activate(None, self.grant())["coverage"], "REPEAT")
        self.assertEqual(saved, self.records)
        self.records.update(prod=None, ingress=None)
        with self.assertRaisesRegex(Blocked, "PERMIT_USED"):
            auto.activate(None, self.grant())

    def test_unrelated_completion_never_consumes_interrupted_claim(self):
        self.sign()
        grant = self.grant()
        with self.assertRaises(InterruptedError):
            with grant.acquire(pending=False, completed=False):
                raise InterruptedError()
        mini.execute(None, "apply", self.plan)
        with self.assertRaisesRegex(Blocked, "PERMIT_MISMATCH"):
            auto.activate(None, self.grant())
        self.assertFalse(grant.done.exists())

    def test_completion_between_observation_and_apply_is_not_ours(self):
        self.sign()
        grant = self.grant()
        execute = mini.execute
        def interleave(path, action, *args, **kwargs):
            if action == "apply":
                execute(path, "apply", self.plan)
            return execute(path, action, *args, **kwargs)
        with patch.object(mini, "execute", interleave), self.assertRaisesRegex(Blocked, "PERMIT_MISMATCH"):
            auto.activate(None, grant)
        self.assertFalse(grant.done.exists())

    def test_coordinator_exclusion_and_binding(self):
        self.sign()
        grant = self.grant()
        with grant.acquire(pending=False, completed=False):
            with self.assertRaisesRegex(Blocked, "COORDINATOR_BUSY"):
                auto.activate(None, self.grant())
            with self.assertRaisesRegex(Blocked, "INVALID_SCOPE"):
                mini.execute(None, "reapprove", mandate=grant)
        self.assertFalse(any(self.records.values()))
