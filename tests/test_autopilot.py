"""Offline verification using ephemeral local OpenSSH identities."""
from contextlib import contextmanager
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import operator_autopilot as auto
from scripts import operator_mini as mini
from scripts import operator_replacement as reserve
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

    def spare(self):
        sample = test_mini.sample()
        spare = dict(sample["ingress"], host="192.0.2.3", address="10.0.2.1",
                     host_key=sample["ingress"]["host_key"][:-2]+"BA")
        profile = dict(sample, standby=dict(interface="wg2", ingress=spare, ca="/private/spare",
                                            origin="10.0.2.2", peer="A"*43+"="))
        primary = "a"*64
        membership = mini.membership_id(profile, "origin", primary)
        self.records["prod"] = dict(mini.ticket(membership, "prod", 8, None),
                                    last_operation="c"*64, ingress_identity=primary)

        @contextmanager
        def connect(role, data, public, source, write):
            prod = role == "prod"
            if prod:
                self.assertFalse(write)
            else:
                self.assertEqual(data["ingress"], spare)
            def rpc(action, **kw):
                self.assertTrue(write or action == "verify")
                self.events.append((role, action))
                if action == "record":
                    self.assertEqual(kw["before"], self.records[role])
                    self.records[role] = kw["after"]
            yield dict(machine=role, identity="origin" if prod else "replacement", leaf=None if prod else self.leaf,
                       peer="prod-key", wg=profile["standby"]["peer"], standby="prod-key",
                       record=self.records[role], pointer_conflict=not prod), rpc

        self.enterContext(patch.object(mini, "connection", connect))
        self.enterContext(patch.object(mini, "load_profile", lambda _: (profile, profile, {"standby": b""})))
        self.enterContext(patch.object(reserve, "isolated_test"))
        self.enterContext(patch.object(reserve, "check_failure"))
        return profile

    def test_replacement_after_outage_revalidate_membership(self):
        profile = self.spare()
        private = mini.m.haproxy(mini.m.isolated_profile(profile))
        self.assertIn(b"bind /run/solo-vps-private/https.sock mode 0600 user admin ", private)
        self.assertNotIn(b"bind 0.0.0.0", private)
        plan = reserve.execute(None, "replacement-plan")
        self.assertEqual(plan["preserved_home_on"], ["standby"])
        for change in ({"domain": "other.example.org"}, {"marker": "c"*64}):
            with patch.dict(profile, change), self.assertRaisesRegex(Blocked, "MEMBERSHIP_CONFLICT"):
                reserve.execute(None, "replacement-plan")
        self.records["prod"].pop("ingress_identity")
        with self.assertRaises(Blocked):
            reserve.execute(None, "replacement-plan")

    def test_expiry_after_activation_then_explicit_reapproval_and_lost_ack(self):
        self.spare()
        plan = reserve.execute(None, "replacement-plan")
        raw = plan["permit"]
        self.sign(dict(raw, expires=raw["issued"]+30))
        grant = auto.Grant(self.path, auto.REPLACE)

        def expire(step, phase):
            if (step, phase) == (2, "before_receipt"):
                grant.deadline = 0

        with self.assertRaisesRegex(Blocked, "PERMIT_EXPIRED"):
            reserve.execute(None, "recover", grant, hook=expire)
        self.assertEqual(self.records["ingress"]["cursor"], 2)
        self.assertFalse(grant.done.exists())
        self.leaf = "rotated"
        with self.assertRaisesRegex(Blocked, "PERMIT_MISMATCH"):
            reserve.execute(None, "recover", auto.Grant(self.path, auto.REPLACE))
        fresh = reserve.execute(None, "replacement-plan")["permit"]
        self.assertEqual(fresh["operation"], raw["operation"])
        self.assertNotEqual(fresh["plan_id"], raw["plan_id"])
        self.assertEqual(fresh["intent"], raw["intent"])
        self.sign(dict(fresh, operation="c"*64))
        with self.assertRaisesRegex(Blocked, "PERMIT_MISMATCH"):
            reserve.execute(None, "recover", auto.Grant(self.path, auto.REPLACE))
        self.sign(fresh)
        def interrupt(step, phase):
            if (step, phase) == (2, "committed"):
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            reserve.execute(None, "recover", auto.Grant(self.path, auto.REPLACE), hook=interrupt)
        self.assertFalse(grant.done.exists())
        with patch.object(auto.time, "time", return_value=fresh["expires"]):
            with self.assertRaisesRegex(Blocked, "PERMIT_EXPIRED"):
                auto.Grant(self.path, auto.REPLACE)
            after = reserve.execute(None, "replacement-status")
            self.assertNotIn("permit", reserve.execute(None, "replacement-plan"))
            self.assertFalse(grant.done.exists())
        self.assertEqual((after["changes"], after["operation"]), (0, raw["operation"]))
        for expected in ("RECHECK", "REPEAT"):
            result = reserve.execute(None, "recover", auto.Grant(self.path, auto.REPLACE))
            self.assertEqual(result["coverage"], expected)
        self.assertEqual(self.events.count(("ingress", "record")), 3)
