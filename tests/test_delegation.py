"""One trusted executor, an isolated keypair and no live package operations."""
from contextlib import ExitStack
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import maintenance_agent as agent, maintenance_permission as permit, maintenance_host as host
from scripts import operator_delegation as cli
from scripts.existing_common import Stop, digest, encode


class Delegation(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.owner = self.root / "owner"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "offline",
                        "-f", self.owner], check=True, capture_output=True)
        public = self.owner.with_suffix(".pub")
        public.chmod(0o600)
        self.boot = self.root / "boot"
        self.boot.write_text("test-boot\n")
        self.package = dict(name="curl", installed="1", target="2", architecture="amd64", bytes=100, sha256="a"*64)
        self.plan = dict(component="ubuntu", code="mock", machine="machine", installation="a"*32, session=digest(encode({"installation_id": "a"*32})),
                         boot="test-boot", changes=[self.package])
        stack.enter_context(patch.multiple(permit, HOME=self.root, OWNER=public, BOOT=self.boot,
                                         privileged=Mock(), protected=Mock(), implementation=Mock(return_value="b"*64),
                                         agent_uid=Mock(return_value=1009), now=Mock(return_value=(10000, 3500))))
        self.req = permit.prepare(self.plan, "agent", 180)["request"]
        self.op = self.req["operation"]
        self.key = self.req["plan_id"]
        self.job = dict(schema=1, key=self.key, state="ARMED", installer="NOT_STARTED",
                        permission=self.op, plan=self.plan)

    def sign(self, request=None, scope=permit.NAMESPACE):
        return subprocess.run(["ssh-keygen", "-Y", "sign", "-f", self.owner, "-n", scope],
                              input=encode(request or self.req), capture_output=True, check=True).stdout

    def approve(self):
        return permit.authorize(self.op, self.sign())

    def test_debian_has_a_separate_signature_namespace_and_one_exact_plan(self):
        plan = dict(self.plan, component="debian")
        # A different installation has its own protected permission directory.
        with patch.object(permit, "HOME", self.root / "debian"):
            permit.HOME.mkdir(mode=0o700)
            req = permit.prepare(plan, "agent", 60)["request"]
            op = req["operation"]
            self.assertEqual((req["schema"], req["action"]), ("solo-vps-debian-v1", "debian.install-security-plan"))
            with self.assertRaisesRegex(Stop, "SIGNATURE_INVALID"):
                permit.authorize(op, self.sign(req))
            self.assertEqual(permit.current()["phase"], "REQUESTED")
            permit.authorize(op, self.sign(req, scope="solo-vps-debian-v1"))
            row = permit.current()
            permit.check(row, op, plan)
            with self.assertRaisesRegex(Stop, "PERMIT_MISMATCH"):
                permit.check(row, op, self.plan)
            with self.assertRaisesRegex(Stop, "PERMIT_RECORD"):
                permit.check_record(dict(row, request=dict(req, schema=permit.NAMESPACE)))
            permit.revoke(op)
            with self.assertRaisesRegex(Stop, "OWNER_OR_TARGET_CHANGED"):
                permit.prepare(self.plan, "agent", 60)

    def admit(self):
        self.approve()
        with permit.admission(self.op, self.job) as consent:
            consent()

    def test_offline_signature_is_bound_to_one_exact_request(self):
        self.assertEqual(self.req["plan_id"], digest(encode(self.plan)))
        self.assertEqual(permit.current()["phase"], "REQUESTED")
        with self.assertRaisesRegex(Stop, "NOT_AUTHORIZED"):
            agent.action(1009, "run")
        for bad in (self.sign(scope="solo-vps-mini"), self.sign(dict(self.req, generation=99)),
                    self.sign(dict(self.req, operation="0"*64)), self.sign(dict(self.req, uid=1012)),
                    self.sign(dict(self.req, packages=[dict(self.package, target="3")]))):
            with self.assertRaisesRegex(Stop, "SIGNATURE_INVALID"):
                permit.authorize(self.op, bad)
            self.assertEqual(permit.current()["phase"], "REQUESTED")
        self.assertEqual(self.approve()["reason_code"], "AUTHORIZED")
        self.assertEqual(self.approve()["reason_code"], "NO_OP")
        with self.assertRaisesRegex(Stop, "REVIEW_PREVIOUS_PERMISSION"):
            permit.prepare(self.plan, "agent", 60)
        self.assertEqual(permit.revoke(self.op)["reason_code"], "REVOKED")
        self.assertEqual(permit.revoke(self.op)["changes"], 0)
        with self.assertRaisesRegex(Stop, "NOT_PENDING"):
            self.approve()
        next_req = permit.prepare(self.plan, "agent", 45)["request"]
        self.assertNotEqual(next_req["operation"], self.op)
        self.assertEqual(next_req["generation"], 2)
        with self.assertRaisesRegex(Stop, "SIGNATURE_INVALID"):
            permit.authorize(next_req["operation"], self.sign())

    def test_invalid_permissions_and_host(self):
        self.approve()
        with self.assertRaisesRegex(Stop, "AGENT_USER"):
            agent.action(1010, "run")
        with patch.object(permit, "implementation", return_value="9"*64), self.assertRaisesRegex(Stop, "PERMIT_DRIFT"):
            agent.action(1009, "run")
        with patch.object(permit, "agent_uid", return_value=1012), self.assertRaisesRegex(Stop, "AGENT_USER_CHANGED"):
            permit.signed(permit.current())
        for changed in (dict(installation="c"*32), dict(machine="new"), dict(component="docker"),
                        dict(changes=[dict(self.package, target="4")])):
            with self.assertRaisesRegex(Stop, "PERMIT_MISMATCH"):
                permit.check(permit.current(), self.op, dict(self.plan, **changed))
        self.boot.write_text("new-boot")
        with self.assertRaisesRegex(Stop, "NEW_BOOT"):
            agent.action(1009, "run")
        self.assertEqual(agent.action(1009, "status")["next_action"], "REVOKE")

    def test_expiry_on_either_clock_rechecked_at_admission(self):
        self.approve()
        for now in ((10180, 3501), (10001, 3680), (9999, 3500), (10001, 3499)):
            with permit.admission(self.op, self.job) as consent:
                with patch.object(permit, "now", return_value=now), self.assertRaisesRegex(Stop, "PERMIT_EXPIRED"):
                    consent()
            self.assertEqual(permit.current()["phase"], "READY")
        permit.revoke(self.op)
        with self.assertRaisesRegex(Stop, "NOT_AUTHORIZED"), permit.admission(self.op, self.job):
            self.fail("revoked before admission")

    def test_receipt_after_a_missed_final_response_only_finishes_accounting(self):
        self.admit()
        with self.assertRaisesRegex(Stop, "ALREADY_ADMITTED"):
            permit.revoke(self.op)
        self.job.update(state="VERIFIED", installer="SUCCESS")
        permit.outcome(self.job, released=False)
        self.assertEqual(permit.current()["phase"], "CHECKED")
        with patch.object(host, "dispatch") as writer, patch.object(host, "locked") as locked, \
                patch.object(permit, "now", return_value=(20000, 9000)), \
                patch.object(host.stable, "scope_empty", return_value=True), \
                patch.object(host.guard, "read_reservation", return_value=None), \
                patch.object(host, "receipt", return_value=self.job):
            fd = os.open(self.root, os.O_DIRECTORY | os.O_RDONLY)
            self.addCleanup(os.close, fd)
            session = {"installation_id": self.plan["installation"]}
            locked.return_value.__enter__.return_value = (fd, session, None, self.job, None)
            self.assertEqual(agent.action(1009, "run")["reason_code"], "RECONCILED")
            self.assertEqual(permit.current()["phase"], "DONE")
            result = agent.action(1009, "run")
            self.assertEqual((result["changes"], result["reason_code"]), (0, "REPEAT"))
            writer.assert_not_called()

    def test_a_different_writer_or_unproven_outcome_is_not_a_success(self):
        self.admit()
        with patch.object(host, "dispatch") as writer, patch.object(host, "locked") as locked:
            for replacement, ticket, code in (
                ({"permission": "9"*64}, True, "PERMIT_MISMATCH"), ({"key": "b"*64}, True, "PERMIT_MISMATCH"),
                ({"permission": None}, True, "PERMIT_MISMATCH"), ({}, True, "OWNER_REVIEW_REQUIRED"),
                ({"state": "VERIFIED", "installer": "SUCCESS"}, None, "CLAIM_LOST")):
                locked.return_value.__enter__.return_value = (0, {}, None, dict(self.job, **replacement), ticket)
                with self.assertRaisesRegex(Stop, code):
                    agent.action(1009, "run")
            writer.assert_not_called()
        self.job.update(state="VERIFIED", installer="UNKNOWN")
        permit.outcome(self.job, released=False)
        with self.assertRaisesRegex(Stop, "INSTALLER_MISMATCH"):
            permit.outcome(dict(self.job, installer="SUCCESS"), released=True)
        permit.outcome(self.job, released=True)
        repeat = agent.action(1009, "run")
        self.assertEqual((repeat["exit_code"], repeat["next_action"]), (2, "REVIEW_INSTALLER"))

    def test_race_and_armed_owner_cancel(self):
        self.approve()
        with permit.admission(self.op, self.job):
            with self.assertRaisesRegex(Stop, "OPERATION_ACTIVE"):
                permit.revoke(self.op)
        with patch.object(host, "dispatch") as writer, patch.object(host, "locked") as locked:
            for ticket in (True, None):
                locked.return_value.__enter__.return_value = (0, {}, None, self.job, ticket)
                with self.assertRaisesRegex(Stop, "OWNER_CANCEL_REQUIRED"):
                    agent.action(1009, "run")
            writer.assert_not_called()
        permit.revoke(self.op)
        self.job["state"] = "CANCELLED"
        for released in (False, True):
            permit.outcome(self.job, released=released)
        self.assertEqual(permit.current()["phase"], "CANCELLED")

    def test_secret_free_output_and_exact_client_commands(self):
        self.approve()
        status = agent.action(1009, "status")
        self.assertNotIn("owner", status)
        self.assertNotIn("signature", status)
        self.assertIsInstance(status["packages"], int)
        with patch.object(cli.subprocess, "run") as launch:
            launch.return_value.stdout = encode(dict(status, schema="solo-vps.delegation.v1", exit_code=0, request_ok=True))
            launch.return_value.returncode = 0
            self.assertEqual(cli.client("status")["reason_code"], "READY")
            self.assertEqual(launch.call_args[0][0], ["/usr/bin/sudo", "-n", "--", "/usr/bin/python3", "-IB",
                                                     "/opt/solo-vps-agent/scripts/maintenance_agent.py", "status"])
            with self.assertRaisesRegex(Stop, "ACTION_NOT_ALLOWED"):
                cli.client("authorize")
            launch.assert_called_once()

    def test_only_os_security_payloads(self):
        self.assertNotEqual(host.ticket(self.job), host.ticket({k: v for k, v in self.job.items() if k != "permission"}))
        for entry in (dict(name="docker-ce"), dict(name="mail"), dict(bytes=True), dict(target="custom name")):
            row = permit.current()
            row["request"]["packages"] = [dict(self.package, **entry)]
            with self.assertRaisesRegex(Stop, "PERMIT_RECORD"):
                permit.check_record(row)
        with self.assertRaisesRegex(Stop, "ACTION_NOT_ALLOWED"):
            permit.target(dict(self.plan, component="docker"))

    def test_cli_rejects_extra_arguments_without_echoing_values(self):
        base = ["bin/solo-vps", "autopilot", "maintenance"]
        help_result = subprocess.run([*base, "--help"], capture_output=True, check=True)
        self.assertIn(b"authorize", help_result.stdout)
        for args in (["run", "--operation", "private.test"], ["authorize", "--operation", "private.test"],
                     ["request", "--agent", "private.test"], ["run", "--permit", "private.test"]):
            res = subprocess.run([*base, *args], capture_output=True)
            self.assertEqual(res.returncode, 2)
            self.assertNotIn(b"private.test", res.stdout + res.stderr)

    def test_previously_armed_operation_is_not_an_agent_install_path(self):
        self.admit()
        with patch.object(host, "locked") as locked, patch.object(host, "dispatch") as write:
            locked.return_value.__enter__.return_value = (0, {}, None, self.job, host.ticket(self.job))
            with self.assertRaisesRegex(Stop, "OWNER_REVIEW_REQUIRED"):
                agent.action(1009, "run")
            write.assert_not_called()
        permit.outcome(dict(self.job, state="CANCELLED"), released=False)
        with self.assertRaisesRegex(Stop, "NOT_AUTHORIZED"):
            agent.action(1009, "run")

    def test_lost_receipt_blocks_rearming_even_with_no_live_claim(self):
        from argparse import Namespace
        self.admit()
        self.job.update(state="VERIFIED", installer="SUCCESS")
        permit.outcome(self.job, released=False)
        args = Namespace(action="request", exclusive=True, restore_tested=True, agent="agent",
                         lifetime=90, approve_plan=self.key)
        with patch.object(host, "locked") as leased, patch.object(host.packages, "database") as apt, \
                patch.object(permit, "EXECUTOR", permit.ROOT), patch.object(os, "geteuid", return_value=0):
            leased.return_value.__enter__.return_value = (0, {"admin": "ops"}, None, self.job, None)
            with self.assertRaisesRegex(Stop, "REVIEW_BOTH_RECORDS"):
                cli.execute(args)
            (self.root / "permission.json").unlink()
            with self.assertRaisesRegex(Stop, "PERMIT_MISSING"):
                cli.execute(args)
            apt.assert_not_called()

    def test_profile_handoff_checks_the_actual_post_release_receipt(self):
        self.admit()
        self.job.update(state="VERIFIED", installer="SUCCESS")
        guard = host.guard.delegation_settled

        def read(path):
            return (self.root / path.name).read_bytes()

        self.assertTrue(guard(None, read))
        permit.outcome(self.job, released=False)
        self.assertFalse(guard(self.job, read))
        permit.outcome(self.job, released=True)
        self.assertTrue(guard(self.job, read))
        for field in ("plan_id", "operation", "target", "boot", "schema", "action", "packages"):
            with self.subTest(field=field):
                row = permit.current()
                row["request"][field] = "d"*64
                self.assertFalse(guard(self.job, lambda _: encode(row)))
        self.assertFalse(guard(dict(self.job, installer="UNKNOWN"), read))
        self.assertFalse(guard(self.job, lambda _: b'{"a":1,"a":2}'))
        self.assertFalse(guard(self.job, Mock(side_effect=FileNotFoundError)))
        new = permit.prepare(self.plan, "agent", 100)["request"]
        self.assertFalse(guard(self.job, read))
        permit.revoke(new["operation"])
        self.assertTrue(guard(self.job, read))

    def test_receipt_must_be_unique_and_private(self):
        self.approve()
        file = self.root / "permission.json"
        raw = file.read_bytes()
        file.chmod(0o644)
        with self.assertRaisesRegex(Stop, "UNSAFE_FILE"):
            agent.action(1009, "run")
        file.chmod(0o600)
        file.write_bytes(b'{"phase":"READY",' + raw[1:])
        with self.assertRaisesRegex(Stop, "INPUT_INVALID"):
            agent.action(1009, "run")
        file.unlink()
        with self.assertRaisesRegex(Stop, "PERMIT_MISSING"):
            agent.action(1009, "run")
        with self.assertRaisesRegex(Stop, "PERMIT_MISSING"):
            self.approve()

    def test_approval_cannot_cross_boot_and_has_a_deadline(self):
        with self.assertRaisesRegex(Stop, "WINDOW_REQUIRED"):
            permit.prepare(self.plan, "agent", 901)
        with patch.object(permit, "now", return_value=(10181, 3502)), self.assertRaisesRegex(Stop, "PERMIT_EXPIRED"):
            self.approve()
        self.assertEqual(permit.current()["phase"], "REQUESTED")
        self.boot.write_text("new-boot")
        with self.assertRaisesRegex(Stop, "NEW_BOOT"):
            self.approve()
        self.assertEqual(permit.current()["phase"], "REQUESTED")

    def test_an_armed_delegation_is_never_a_manual_resume_hint(self):
        with patch.object(host, "locked") as locked, patch.object(host, "report", return_value={}), \
                patch.object(host, "compare", return_value="BEFORE"), \
                patch.object(host.stable, "scope_empty", return_value=True), \
                patch.object(host.packages, "database") as apt, patch.object(host.packages, "versions"):
            apt.return_value.__enter__.return_value = ({}, None)
            for paired in (True, False):
                locked.return_value.__enter__.return_value = (0, {"identity": {"ubuntu": "24.04"}}, None, self.job, paired)
                self.assertEqual(host.describe()["next_action"], "REVIEW_CANCEL")
            manual = {k: v for k, v in self.job.items() if k != "permission"}
            locked.return_value.__enter__.return_value = (0, {"identity": {"ubuntu": "24.04"}}, None, manual, True)
            self.assertEqual(host.describe()["next_action"], "REVIEW_RESUME")

    def test_package_scope_contains_the_operation_and_component(self):
        self.approve()
        ticket = host.ticket(self.job)
        changed = host.ticket(dict(self.job, permission="b"*64))
        self.assertNotEqual(ticket["operation_id"], self.key)
        self.assertNotEqual(ticket["scope_id"], changed["scope_id"])
        with patch.object(host.os, "geteuid", return_value=0), patch.object(host.stable, "scope_empty", return_value=True), \
                patch.object(host.subprocess, "run") as launch:
            with self.assertRaisesRegex(Stop, "PERMIT_MISMATCH"):
                host.dispatch("apply", "docker", self.key, permit=self.op)
            launch.assert_not_called()

    def test_late_incomplete_install_is_not_an_authorization_to_retry(self):
        self.admit()
        self.job.update(state="INSTALLING", installer="UNKNOWN")
        with self.assertRaisesRegex(Stop, "VERIFY_REQUIRED"):
            permit.outcome(self.job, released=False)
        self.assertEqual(permit.current()["phase"], "ADMITTED")
        self.assertEqual(permit.summary(permit.current())["next_action"], "RECONCILE")
        with self.assertRaisesRegex(Stop, "NOT_AUTHORIZED"), permit.admission(self.op, self.job):
            raise AssertionError("second admission")

    def test_finish_receipt_after_reboot_requires_both_exact_receipts_and_no_claim(self):
        session = {"installation_id": self.plan["installation"]}
        self.admit()
        self.job.update(state="VERIFIED", installer="SUCCESS")
        permit.outcome(self.job, released=False)
        self.boot.write_text("new-boot\n")
        with self.assertRaisesRegex(Stop, "NEW_BOOT"):
            agent.action(1009, "run")
        with self.assertRaisesRegex(Stop, "ACTION_NOT_ALLOWED"):
            cli.client("finish-receipt")
        with self.assertRaisesRegex(Stop, "REVIEW_BOTH_RECORDS"):
            permit.accounted(self.job)
        with patch.object(host, "locked") as locked, patch.object(host.stable, "scope_empty", return_value=True), \
                patch.object(host, "dispatch") as writer, patch.object(host.packages, "database") as apt, \
                patch.object(host.guard, "read_reservation", return_value=None), \
                patch.object(host, "receipt", return_value=self.job), \
                patch.object(permit, "agent_uid", side_effect=KeyError("removed")) as user, \
                patch.object(permit, "implementation", side_effect=AssertionError("retired executor")):
            fd = os.open(self.root, os.O_DIRECTORY | os.O_RDONLY)
            self.addCleanup(os.close, fd)
            for mismatch, claim, who in (({}, True, session), ({"installer": "FAILED"}, None, session),
                                         ({"permission": "f"*64}, None, session), ({}, None, {"installation_id": "d"*32})):
                locked.return_value.__enter__.return_value = (fd, who, None, dict(self.job, **mismatch), claim)
                with self.assertRaises(Stop):
                    cli.finish_receipt(self.op)
                self.assertEqual(permit.current()["phase"], "CHECKED")
            locked.return_value.__enter__.return_value = (fd, session, None, self.job, None)
            self.assertEqual(cli.finish_receipt(self.op)["reason_code"], "RECEIPT_CLOSED")
            self.assertEqual(cli.finish_receipt(self.op)["reason_code"], "REPEAT")
            permit.accounted(self.job)
            user.assert_not_called()
            writer.assert_not_called()
            apt.assert_not_called()

    def test_visible_checked_without_durable_grant_cannot_release_a_claim(self):
        self.admit()
        self.job.update(state="VERIFIED", installer="SUCCESS")
        permit.outcome(self.job, released=False)
        session = {"installation_id": self.plan["installation"]}
        # Model the same readable CHECKED after a lost directory fsync.
        with patch.object(permit.os, "fsync", side_effect=OSError("I/O")), \
                patch.object(host, "release") as release, patch.object(host, "locked") as locked, \
                patch.object(host, "implementation", return_value="mock"), \
                patch.object(host.stable, "scope_empty", return_value=True), patch.object(host, "verify"):
            locked.return_value.__enter__.return_value = (0, session, None, self.job, host.ticket(self.job))
            with self.assertRaisesRegex(Stop, "PERMIT_NOT_DURABLE"):
                host.end("ubuntu", self.key, permit=self.op)
            release.assert_not_called()
        self.assertEqual(permit.current()["phase"], "CHECKED")
        permit.outcome(self.job, released=False)
        self.assertEqual(permit.current()["phase"], "CHECKED")

    def test_post_unlink_interruption_requires_durable_absence_for_both_actors(self):
        self.admit()
        self.job.update(state="VERIFIED", installer="SUCCESS")
        permit.outcome(self.job, released=False)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        session = {"installation_id": self.plan["installation"]}
        sync = os.fsync

        def fail_release_sync(target):
            if target == fd:
                raise OSError("I/O")
            return sync(target)

        with patch.object(host, "locked") as locked, patch.object(host.stable, "scope_empty", return_value=True), \
                patch.object(host, "dispatch") as writer, patch.object(host, "receipt", return_value=self.job), \
                patch.object(host.guard, "read_reservation", return_value=None) as reread:
            locked.return_value.__enter__.return_value = (fd, session, None, self.job, None)
            for call in (lambda: agent.action(1009, "run"), lambda: cli.finish_receipt(self.op)):
                with patch.object(os, "fsync", side_effect=fail_release_sync), \
                        self.assertRaisesRegex(Stop, "RELEASE_NOT_DURABLE"):
                    call()
                locked.assert_called_with(True)
                reread.return_value = host.ticket(self.job)
                with self.assertRaisesRegex(Stop, "REVIEW_BOTH_RECORDS"):
                    call()
                reread.return_value = None
                self.assertEqual(permit.current()["phase"], "CHECKED")
            locked.return_value.__enter__.return_value = (fd, {"installation_id": "b"*32}, None, self.job, None)
            with self.assertRaisesRegex(Stop, "PERMIT_MISMATCH"):
                agent.action(1009, "run")
            locked.return_value.__enter__.return_value = (fd, session, None, self.job, None)
            self.assertEqual(agent.action(1009, "run")["reason_code"], "RECONCILED")
            self.assertEqual(permit.current()["phase"], "DONE")
            writer.assert_not_called()

    def test_owner_reconciles_without_a_false_positive_or_another_install(self):
        self.admit()
        self.job.update(state="VERIFIED", installer="UNKNOWN")
        permit.outcome(self.job, released=False)
        self.assertEqual(agent.action(1009, "status")["next_action"], "CHECK_RESERVATION")
        session = {"installation_id": self.plan["installation"]}
        with patch.object(host, "locked") as locked, patch.object(host, "report", return_value={}), \
                patch.object(host, "verify"), patch.object(host, "sync_claim"), patch.object(host, "release") as drop, \
                patch.object(host, "implementation", return_value="mock"), patch.object(host.packages, "commit") as apt, \
                patch.object(host.stable, "scope_empty", return_value=True):
            locked.return_value.__enter__.return_value = (0, session, None, self.job, host.ticket(self.job))
            with self.assertRaisesRegex(Stop, "REVIEW_BOTH_RECORDS"):
                cli.finish_receipt(self.op)
            result = host.end("ubuntu", self.key, resumed=True)
            self.assertEqual(result["changes"], 0)
            drop.assert_called_once_with(0, self.job)
            apt.assert_not_called()
        self.assertEqual(result["reason_code"], "VERIFIED_AFTER_INTERRUPTION")
        self.assertEqual(result["installer"], "UNKNOWN")
        self.assertEqual(permit.current()["phase"], "DONE")
        for document in (result, agent.action(1009, "status"), agent.action(1009, "run")):
            self.assertEqual((document["exit_code"], document["next_action"]), (2, "REVIEW_INSTALLER"))


if __name__ == "__main__":
    unittest.main()
