"""Offline receipt diagnostics. Exercise production response builders without host access."""
import contextlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import unittest

from scripts import existing_common, maintenance_host, maintenance_permission as delegation
from scripts import operator_next, rebuild_host, solo_vps_cli

KEY = "a"*64
PANEL = dict(schema="solo-vps.rebuild.v1", operation=KEY, changes=0, exit_code=0, live_probe=True,
             phase="PRIVATE_VERIFIED", reason_code="PRIVATE_VERIFIED", quarantine=True,
             rollback=False, source_fencing="OWNER_ATTESTED", public_handoff=False,
             next_action="REVIEW_EXTERNAL_HANDOFF", services=2, request_ok=True)
PACKAGE = dict(name="curl", installed="7.0.1", target="7.0.2", bytes=42, architecture="amd64", sha256=KEY)
MOVE = dict(schema="solo-vps.migrate.v1", operation=KEY, lab=True, public_handoff=False, phase="OPENING",
            reason_code="OPENING", live_probe=True, direction="FORWARD_ONLY", changes=0, archive_sha256=KEY,
            request_ok=True, exit_code=0,
            interrupted_access=dict(side="target", database_login=True, application_owns_files=False))


def message(kind, record):
    buf = StringIO()
    with contextlib.redirect_stdout(buf):
        existing_common.reply(kind, lambda: record.copy())
    return json.loads(buf.getvalue())


def pending(**overrides):
    plan = dict(component="ubuntu", changes=[PACKAGE], runtime={"services": {"count": 5}})
    with patch.object(maintenance_host, "reboot", return_value=False):
        fields = maintenance_host.report(dict(key=KEY, plan=plan))
    fields.update(reason_code="MAINTENANCE_PENDING", changes=0, phase="INSTALLING",
                  installer="UNKNOWN", unit_active=False, package_state="AFTER", exit_code=2,
                  next_action="VERIFY_INSTALLED")
    return message("maintenance", dict(fields, **overrides))


class ReceiptTests(unittest.TestCase):
    def result(self, record, expected=None):
        b = record if type(record) is bytes else json.dumps(record).encode()
        with patch.object(subprocess, "Popen", side_effect=AssertionError), \
                patch.object(os, "system", side_effect=AssertionError), \
                patch.object(Path, "read_bytes", side_effect=AssertionError):
            data = operator_next.read_receipt(BytesIO(b))
        self.assertEqual(data["authority"], "NONE")
        self.assertFalse(data["live_probe"])
        self.assertFalse(data["executable"])
        self.assertIsNone(data["read_argv"])
        self.assertIs(data["requires_owner"], True)
        self.assertEqual(data["changes"], 0)
        self.assertEqual(data["request_ok"], expected is not None)
        self.assertEqual(data["exit_code"], 0 if expected else 2)
        self.assertEqual(data["next_action"], expected or "REVIEW_ORIGINAL")
        self.assertNotIn(KEY, json.dumps(data))
        self.assertNotIn("PRIVATE_VALUE", json.dumps(data))
        self.assertNotIn("resume", json.dumps(data).lower())
        return data

    def test_busy_lost_installer_and_contradiction(self):
        self.result(pending(unit_active=True), "WAIT_AND_RECHECK")
        out = self.result(pending(), "REVIEW_INSTALLER")
        self.assertFalse(out["source_request_ok"])
        self.assertEqual((out["phase"], out["package_state"], out["installer"]), ("INSTALLING", "AFTER", "UNKNOWN"))
        self.result(pending(installer="FAILED"), "REVIEW_INSTALLER")
        self.result(pending(installer="SUCCESS"), "VERIFY_WITH_RESERVATION")
        self.result(pending(next_action="PRIVATE_VALUE"))
        self.result(pending(installer="NOT_STARTED"))
        self.result(pending(packages=[dict(PACKAGE, bytes=True)]))
        self.result(pending(restart_intents=["coolify-proxy"]))
        self.result(pending(packages=[PACKAGE, PACKAGE]))
        self.result(pending(phase="ARMED", installer="NOT_STARTED", next_action="REVIEW_RESUME",
                            package_state="BEFORE"), "REVIEW_UNSTARTED_JOB")
        self.result(pending(phase="ARMED", installer="NOT_STARTED", next_action="REVIEW_CANCEL",
                            package_state="BEFORE"), "REVIEW_UNSTARTED_JOB")
        self.result(pending(reason_code="INCOMPLETE_CLAIM", phase="ARMED", installer="NOT_STARTED",
                            next_action="REVIEW_CANCEL", package_state="BEFORE"), "CHECK_BOTH_RECORDS")

    def test_delegation_never_permits_a_paired_docker_cancel_hint(self):
        job = dict(key=KEY, plan=dict(component="docker", sockets={"daemon": "fixture"},
                                       changes=[dict(PACKAGE, name="docker-ce")],
                                       runtime={"services": {"count": 6}}))
        with patch.object(maintenance_host, "reboot", return_value=False):
            info = maintenance_host.report(job)
        info["changes"] = 0
        docker = dict(pending(), **info, phase="ARMED", installer="NOT_STARTED",
                      package_state="BEFORE", next_action="REVIEW_RESUME")
        self.result(docker, "REVIEW_UNSTARTED_JOB")
        self.result(dict(docker, next_action="REVIEW_CANCEL"))
        self.result(dict(docker, next_action="REVIEW_CANCEL", reason_code="INCOMPLETE_CLAIM"),
                    "CHECK_BOTH_RECORDS")

    def test_cancelled_fragment(self):
        from contextlib import nullcontext
        job = dict(key=KEY, state="CANCELLED", installer="NOT_STARTED",
                   plan={"installation": "fixture", "component": "ubuntu", "changes": [PACKAGE],
                         "runtime": {"services": {"count": 3}}})
        session = {"installation_id": "fixture"}
        job["plan"]["session"] = existing_common.digest(existing_common.encode(session))
        with patch.object(maintenance_host, "locked", return_value=nullcontext((9, session, None, job, None))), \
                patch("os.listdir", return_value=[".reservation.json.example.tmp"]), \
                patch.object(maintenance_host, "reboot", return_value=False):
            result = message("maintenance", maintenance_host.describe())
        data = self.result(result, "REVIEW_TEMPORARY_CLAIM")
        self.assertFalse(data["reservation"])
        self.assertEqual(data["phase"], "CANCELLED")
        self.result(dict(result, installer="UNKNOWN"))
        self.result(dict(result, next_action="REVIEW_RESUME"))
        self.result(dict(result, changes=1))

    def test_checked_host(self):
        runtime = dict.fromkeys(("containerd.io", "docker-ce", "docker-ce-cli", "docker-compose-plugin"), "1.0.2")
        info = dict(reason_code="HOST_INSPECTED", live_probe=True, changes=0, coolify="4.7.10", channel="reviewed",
                    services=6, packages=dict(installed=runtime, docker=dict(changes=[], blocked=[]),
                                              ubuntu=dict(changes=[PACKAGE], blocked=[]),
                                              ubuntu_security_outside_profile=17),
                    runtime=runtime, package_index="LOCAL", index_freshness="UNKNOWN",
                    source="SEPARATE_ADMIN_REGISTRATION", reboot_pending=True, last_package_effect="VERIFIED",
                    last_installer="UNKNOWN", last_package_plan_id=KEY)
        doc = message("maintenance", info)
        self.result(doc, "REVIEW_INSTALLER")
        other = dict(info["packages"])
        other["debian"] = other.pop("ubuntu")
        other["debian_security_outside_profile"] = other.pop("ubuntu_security_outside_profile")
        self.result(dict(doc, packages=other), "REVIEW_INSTALLER")
        self.result(dict(doc, packages=dict(other, ubuntu=other["debian"])))
        self.result(dict(doc, packages=dict(other, debian_security_outside_profile=True)))
        self.result(dict(doc, last_installer="SUCCESS"), "VERIFY_APPLICATION")
        self.result(dict(doc, last_package_effect=None, last_installer=None, last_package_plan_id=None),
                    "REVIEW_HOST")
        self.result(dict(doc, runtime={}))
        self.result(dict(doc, services=True))
        self.result(dict(doc, last_package_effect="CANCELLED"))

    def test_delegation(self):
        for phase, outcome, reason in (("REQUESTED", None, "REVIEW_OWNER_REQUEST"), ("READY", None, "RECHECK_PERMISSION"),
                                       ("ADMITTED", None, "CHECK_BOTH_RECORDS"), ("CHECKED", "FAILED", "CHECK_BOTH_RECORDS"),
                                       ("DONE", "UNKNOWN", "REVIEW_INSTALLER"), ("DONE", "SUCCESS", "VERIFY_APPLICATION"),
                                       ("REVOKED", None, "REVIEW_REVOKED"), ("CANCELLED", None, "CHECK_CANCELLATION")):
            row = dict(phase=phase, request=dict(operation=KEY, plan_id=KEY, packages=[PACKAGE],
                                                 generation=1, expires=1000), installer=outcome)
            with patch.object(delegation, "live"):
                doc = message("delegation", delegation.summary(row))
            self.assertEqual(self.result(doc, reason)["reader"],
                             "LOCAL_AGENT" if phase == "READY" else "HOST_ADMIN")
            self.result(dict(doc, next_action="PRIVATE_VALUE"))
            if phase in ("REQUESTED", "READY"):
                for failure in ("PERMIT_EXPIRED", "NEW_BOOT"):
                    with self.subTest(phase=phase, failure=failure), \
                            patch.object(delegation, "live", side_effect=existing_common.Stop(failure)):
                        expired = message("delegation", delegation.summary(row))
                        result = self.result(expired, "CHECK_EXPIRED_PERMISSION")
                        self.assertEqual(result["reader"], "LOCAL_AGENT" if phase == "READY" else "HOST_ADMIN")
                        self.assertFalse(result["source_request_ok"])

    def test_restore(self):
        out = self.result(PANEL, "VERIFY_PRIVATE_DATA")
        self.assertIs(out["public_handoff"], False)
        self.result(dict(PANEL, public_handoff=True))
        self.result(dict(PANEL, phase="OPENING"))
        self.result(dict(PANEL, rollback=True))
        self.result(dict(PANEL, source_fencing="PROVEN"))
        book = type("TestCase", (), {"log": {"plan": {"kind": "restore"}}, "phase": "OPENING",
                                      "key": KEY, "current": True})
        with patch.object(rebuild_host, "access", return_value=["ACTIVE", "CLOSED"]), \
                patch.object(rebuild_host.fence, "verify"):
            record = message("rebuild", dict(rebuild_host.status(book), live_probe=True))
        self.assertEqual(self.result(record, "CHECK_WRITERS")["writer_access"], ["ACTIVE", "CLOSED"])
        self.result(dict(record, writer_access=["ACTIVE", "PRIVATE_VALUE"]))
        self.result(dict(record, quarantine="UNKNOWN"))
        with patch.object(rebuild_host, "access", return_value=["ACTIVE", "CLOSED"]), \
                patch.object(rebuild_host.fence, "verify", side_effect=ValueError("PRIVATE_VALUE")):
            failure = message("rebuild", dict(rebuild_host.status(book), live_probe=True))
        self.assertEqual(self.result(failure, "CHECK_ISOLATION")["failed_check"], "OTHER")
        del failure["failed_check"]
        self.result(failure)
        failed = dict(record, reason_code="CHECK_REPLACEMENT", phase="PRIVATE_VERIFIED",
                      quarantine="UNKNOWN", failed_check="SERVICE_READ_TIMEOUT")
        self.assertEqual(self.result(failed, "CHECK_ISOLATION")["failed_check"], "SERVICE_READ_TIMEOUT")
        self.result(dict(failed, failed_check="PRIVATE_VALUE"))
        book.phase = "IMPORTING_PANEL"
        with patch.object(rebuild_host.fence, "verify"):
            self.result(message("rebuild", dict(rebuild_host.status(book), live_probe=True)), "NEVER_REPEAT_IMPORT")

    def test_pending_archive_evidence(self):
        for phase in ("CLOSING", "FROZEN", "SUSPENDING_PANEL", "SNAPSHOT", "STORED", "REOPENING",
                      "CAPTURED", "ABORTING", "CANCELLED"):
            for digest in (None, KEY):
                journal = {"plan": {"kind": "capture"}, "detail": {"sha256": digest}}
                book = type("Book", (), {"log": journal, "phase": phase, "current": True, "key": KEY})
                doc = message("rebuild", dict(rebuild_host.status(book), live_probe=True))
                sealed = phase in ("STORED", "REOPENING", "CAPTURED")
                allowed = sealed == bool(digest) or phase in ("ABORTING", "CANCELLED")
                with self.subTest(phase=phase, sealed=bool(digest)):
                    self.result(doc, "CHECK_SOURCE_WRITERS" if allowed else None)

    def test_capture_and_migration(self):
        record = dict(reason_code="CAPTURED", kind="capture", phase="CAPTURED", public_handoff=False, live_probe=True,
                      changes=0, reservation=False, operation=KEY, sha256=KEY)
        self.result(message("rebuild", record), "VERIFY_EXTERNAL_COPY")
        self.result(message("rebuild", dict(record, sha256=None)))
        self.result(message("rebuild", dict(record, reservation=True)))
        self.assertTrue(self.result(MOVE, "VERIFY_NEW_WRITER_ONLY")["lab"])
        self.result(dict(MOVE, direction="NOT_RELEASED"))
        self.result(dict(MOVE, interrupted_access=dict(MOVE["interrupted_access"], side="source")))
        self.result(dict(MOVE, archive_sha256=None))
        staged = dict(MOVE, reason_code="STAGED", phase="STAGED", direction="NOT_RELEASED")
        del staged["interrupted_access"]
        self.result(staged, "CHECK_BOTH_WRITERS")

    def test_occupied_target_keeps_current_writer_unconfirmed(self):
        import tempfile
        from scripts import portable_controller as controller
        from tests.test_portable import Records

        with tempfile.TemporaryDirectory() as tmp:
            session = Records(Path(tmp))
            session.entries["target"]["ticket"].update(phase="RESERVED", operation=KEY)
            def response(side, action):
                self.assertIn(action, ("observe", "receipt"))
                row = session.entries[side]
                return row if action == "observe" else row["ticket"]
            with patch.object(session, "call", side_effect=response):
                record = message("migrate", controller.workflow(session))
            self.assertEqual(record["reason_code"], "TARGET_OCCUPIED")
            data = self.result(record, "CHECK_BOTH_RECORDS")
            self.assertEqual(data["direction"], "CHECK_REQUIRED")
            self.assertIs(data["return_authorized"], False)

    def test_unreadable_transfer_metadata_preserves_the_verified_phase(self):
        from scripts import portable_controller as controller
        from tests.test_portable import Records

        for point, phase in ((None, "STAGED"), ("release", "RELEASED"), ("accept", "OPENING"),
                             ("start", "PRIVATE_READY")):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(controller, "age", side_effect=lambda _, data: existing_common.digest(data).encode()):
                session = Records(Path(tmp), point)
                session.apply("stage")
                if point:
                    with self.assertRaisesRegex(existing_common.Stop, "OUTCOME_UNKNOWN"):
                        session.apply("activate")
                if phase == "OPENING":
                    session.entries["target"]["grants"] = dict(database_login=False, application_owns_files=False)
                receipt, = Path(tmp).glob("transfer-*/receipt.json")
                receipt.write_bytes(b'{"proof":1,"proof":2}')
                session.args.action = "status"
                before = list(session.log)
                saved = message("migrate", controller.workflow(session))
                self.assertEqual((saved["reason_code"], saved["phase"]), ("INPUT_INVALID", phase))
                result = self.result(saved, "VERIFY_ARCHIVE_AND_WRITERS")
                direction = "FORWARD_ONLY" if point else "NOT_RELEASED"
                self.assertEqual((result["archive"], result["direction"]), ("UNVERIFIED", direction))
                self.assertIs(result["return_authorized"], False)
                self.assertFalse(result["source_request_ok"])
                self.assertEqual(session.log, before)
                self.result(dict(saved, archive_sha256=KEY))
                self.result(dict(saved, phase="PLANNED", direction="NOT_RELEASED"))
                self.result(dict(saved, request_ok=True, exit_code=0))
                self.result(b'{"phase":"RELEASED",' + json.dumps(saved).encode()[1:])

    def test_recorded_direction_survives_loss(self):
        import tempfile
        from scripts import portable_controller as controller
        from tests.test_portable import Records

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(controller, "age", side_effect=lambda _, data: existing_common.digest(data).encode()):
            session = Records(Path(tmp), "release")
            session.apply("stage")
            with self.assertRaisesRegex(existing_common.Stop, "OUTCOME_UNKNOWN"):
                session.apply("activate")
            folder, = Path(tmp).glob("transfer-*")
            folder.rename(Path(tmp) / "held")
            session.args.action = "status"
            saved = message("migrate", controller.workflow(session))
            result = self.result(saved, "VERIFY_ARCHIVE_AND_WRITERS")
            self.assertEqual((result["archive"], result["phase"], result["direction"]),
                             ("UNVERIFIED", "RELEASED", "FORWARD_ONLY"))
            self.assertIs(result["return_authorized"], False)
            self.result(dict(saved, direction="NOT_RELEASED"))
            self.result(dict(saved, archive_sha256=KEY))
            self.result(dict(saved, reason_code="PRIVATE_VALUE"))

            def unavailable(side, action):
                if action == "observe":
                    raise existing_common.Stop("DATABASE_ENDPOINT")
                self.assertEqual(action, "receipt")
                return session.entries[side]["ticket"]

            with patch.object(session, "call", side_effect=unavailable):
                lost = message("migrate", controller.workflow(session))
                result = self.result(lost, "CHECK_BOTH_RECORDS")
                self.assertEqual(result["direction"], "FORWARD_ONLY")
                self.assertIsNone(result["lab"])
                self.assertIs(result["return_authorized"], False)
                self.assertEqual(result["interrupted_access"], "UNKNOWN")
                self.result(dict(lost, return_authorized=True))
                self.result(dict(lost, reason_code="PRIVATE_VALUE"))
                self.result(dict(lost, receipts=dict(lost["receipts"], source="FROZEN")))
                for reason in ("DATA_DRIFT", "TARGET_OCCUPIED"):
                    current = message("migrate", controller.diagnostics(session, reason))
                    stop = self.result(current, "CHECK_BOTH_RECORDS")
                    self.assertEqual(stop["direction"], "FORWARD_ONLY")
                    self.assertIs(stop["return_authorized"], False)
                session.entries["target"]["ticket"]["operation"] = KEY
                mismatch = message("migrate", controller.workflow(session))
                self.assertEqual(self.result(mismatch, "CHECK_BOTH_RECORDS")["direction"], "CHECK_REQUIRED")

    def test_producer_recovery(self):
        from scripts import rebuild_restore
        from types import SimpleNamespace
        book = SimpleNamespace(key=KEY, phase="CAPTURED", current=None,
                               log={"plan": {"kind": "capture"}, "detail": {"sha256": KEY}})
        self.result(message("rebuild", dict(rebuild_host.status(book), live_probe=True)), "VERIFY_EXTERNAL_COPY")
        book.phase = "PRIVATE_VERIFIED"
        book.log = {"plan": {"kind": "restore"}, "detail": {"slots": {"alpha": {}, "beta": {}}}}
        doc = message("rebuild", dict(rebuild_restore.verified(book), live_probe=True))
        self.assertEqual(doc, PANEL)
        self.result(doc, "VERIFY_PRIVATE_DATA")
        self.result(dict(doc, changes=1))

    def test_no_credential_or_argument_echo(self):
        raw = json.dumps(PANEL).encode()
        for data in (b"", b"[]", b"null", b"42", b"\xff", b"{", b"{}{}", b"NaN", b"1.0", b"1e99999",
                     raw + raw, raw + b" " * 65536, b"[" * 2000, b'{"schema":"PRIVATE_VALUE",' + raw[1:],
                     dict(PANEL, exit_code=False), dict(PANEL, changes=0.0), dict(PANEL, services=True),
                     dict(PANEL, request_ok=1), dict(PANEL, next_action="PRIVATE_VALUE"),
                     dict(PANEL, reason_code={}), dict(PANEL, argv=["echo", "PRIVATE_VALUE"]),
                     dict(PANEL, nested={"a": {"b": "PRIVATE_VALUE"}})):
            self.result(data)
        self.result(raw + b" " * (65536 - len(raw)), "VERIFY_PRIVATE_DATA")

    def test_cli(self):
        with patch.object(solo_vps_cli, "read_json", side_effect=AssertionError), \
                patch.object(solo_vps_cli, "settings", side_effect=AssertionError), \
                patch.object(subprocess, "Popen", side_effect=AssertionError):
            for raw, code in ((json.dumps(PANEL).encode(), 0), (b'{', 2)):
                buf = StringIO()
                with patch.object(sys, "stdin") as handle, contextlib.redirect_stdout(buf):
                    handle.buffer = BytesIO(raw)
                    status = solo_vps_cli.main(["diagnose", "--brief", "--result", "-"])
                self.assertEqual(status, code)
                self.assertEqual(json.loads(buf.getvalue())["exit_code"], code)
                self.assertEqual(buf.getvalue().count("\n"), 1)

    def offline_process(self, binary):
        proc = subprocess.run(["/usr/bin/python3", "-IBS", binary, "diagnose", "--brief", "--result", "-"],
                              input=json.dumps(PANEL).encode(), capture_output=True, cwd="/",
                              env={"HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=15)
        self.assertEqual((proc.returncode, proc.stderr, proc.stdout.count(b"\n")), (0, b"", 1))
        self.assertEqual(json.loads(proc.stdout), self.result(PANEL, "VERIFY_PRIVATE_DATA"))

    def test_no_site_packages_or_registration(self):
        self.offline_process(Path(__file__).resolve().parents[1] / "bin/solo-vps")

    def test_compact_file_set_without_site_packages_or_registration(self):
        from scripts import operator_bootstrap as bootstrap
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            for name in bootstrap.BUNDLE + bootstrap.STABLE_FILES + bootstrap.MINI_FILES + bootstrap.EXISTING_FILES:
                path = Path(folder) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((root / name).read_bytes())
            self.offline_process(Path(folder) / "bin/solo-vps")

    def test_no_site_packages_cannot_approve_a_release_or_parse_host_config(self):
        root = Path(__file__).resolve().parents[1]
        probe = """from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from scripts import operator_release as release, operator_installation as local
def network(*args, **kw):
    raise AssertionError()
for fn, problem in (
        (lambda: release.registered_manifest(Path.cwd(), {}), release.ReleaseError),
        (lambda: release.verify_release(Path.cwd(), 'v1.2.0', opener=network), release.ReleaseError),
        (lambda: release.target_release(opener=network), release.ReleaseError),
        (lambda: local.target_bytes(b'x', b'y'), local.InstallationError)):
    try:
        fn()
    except problem as exc:
        assert 'PyYAML' in str(exc)
    else:
        raise AssertionError()
"""
        proc = subprocess.run(["/usr/bin/python3", "-IBS", "-c", probe, str(root)], cwd="/", capture_output=True,
                              env={"HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=15)
        self.assertEqual((proc.returncode, proc.stderr, proc.stdout), (0, b"", b""))
