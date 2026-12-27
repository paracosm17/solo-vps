"""Offline controls for the staged release selector and the isolated package window."""
from contextlib import contextmanager
import copy
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from scripts import maintenance_host as host, maintenance_packages as apt
from scripts import maintenance_source as source, operator_maintenance as op
from scripts.existing_common import Stop, digest, encode

KEY = "a" * 64


class Cli(unittest.TestCase):
    def test_help_and_sanitized_error(self):
        for extra in (["--help"], ["apply", "--help"]):
            result = subprocess.run(["bin/solo-vps", "maintenance", *extra], capture_output=True)
            self.assertEqual(result.returncode, 0)
            self.assertIn(b"apply", result.stdout)
        result = subprocess.run(["bin/solo-vps", "maintenance", "apply", "docker", "--approve-plan", "private.test"],
                                capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"private.test", result.stderr + result.stdout)

    def test_flags_and_component_boundary(self):
        args = NS(action="apply", component="docker", approve_plan=KEY, exclusive=True, restore_tested=True)
        for field in ("exclusive", "restore_tested", "approve_plan"):
            invalid = copy.copy(args)
            setattr(invalid, field, False if field != "approve_plan" else "a")
            with patch.object(host, "dispatch") as action, self.assertRaisesRegex(Stop, "CONFIRMATION_REQUIRED"):
                op.execute(invalid)
            action.assert_not_called()
        args.checkout = Path("/test")
        with self.assertRaisesRegex(Stop, "UNEXPECTED_SOURCE"):
            op.execute(args)

    def test_stable_plan_must_match_and_reported_failure_keeps_its_code(self):
        args = NS(component="coolify", action="apply", approve_plan=KEY)
        with patch.object(op.os, "geteuid", return_value=0), patch.object(host, "no_move"), \
                patch.object(op.stable, "preview", return_value=dict(reason_code="STABLE_PATCH", plan_id="b"*64)), \
                patch.object(op.stable, "dispatch") as dispatch:
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                op.coolify(args)
            dispatch.assert_not_called()
        args.action = "plan"
        with patch.object(op.os, "geteuid", return_value=0), patch.object(host, "no_move"), \
                patch.object(op.stable, "preview", return_value=op.stable.result("DEPLOYMENTS_ACTIVE")):
            info = op.coolify(args)
        self.assertEqual((info["reason_code"], info["changes"], info["exit_code"]), ("DEPLOYMENTS_ACTIVE", 0, 2))


class Packages(unittest.TestCase):
    def setUp(self):
        self.api = NS(SELSTATE_HOLD=2, version_compare=lambda a, b: (a > b) - (a < b))
        self.origin = NS(archive="noble", label="Docker CE", origin="Docker",
                         site="download.docker.com", component="stable", trusted=True)
        self.installed = NS(version="5:29.10.1-1", architecture="amd64")
        self.target = NS(version="5:29.10.2-1", architecture="amd64", origins=[self.origin],
                         downloadable=True, record={"SHA256": KEY}, size=50)
        self.pkg = NS(installed=self.installed, candidate=self.target, _pkg=NS(selected_state=1),
                      name="docker-ce", is_installed=True, marked_upgrade=True, marked_delete=False,
                      marked_downgrade=False, marked_reinstall=False, mark_install=Mock())

    def test_limits(self):
        row = apt.candidate(self.pkg, "docker", self.api)
        self.assertEqual((row["name"], row["sha256"]), ("docker-ce", KEY))
        cases = ((self.pkg._pkg, "selected_state", 2), (self.target, "version", "5:30.0-1"),
                 (self.target, "version", "5:29.10.0-1"), (self.target, "version", "5:29.10.1-1"),
                 (self.target, "architecture", "arm64"), (self.target, "record", {}),
                 (self.target, "size", 0), (self.target, "downloadable", False),
                 (self.origin, "trusted", False), (self.origin, "label", "different"),
                 (self.origin, "site", "example.org"), (self.origin, "component", "test"))
        for obj, attr, value in cases:
            with self.subTest(attr=attr), patch.object(obj, attr, value), self.assertRaises(Stop):
                apt.candidate(self.pkg, "docker", self.api)

    def test_ubuntu_security(self):
        good = NS(archive="noble-security", label="Ubuntu", origin="Ubuntu",
                  site="security.ubuntu.com", component="main", trusted=True)
        also = NS(**dict(vars(good), archive="noble-updates", site="archive.ubuntu.com"))
        self.assertTrue(apt.origin([good], "ubuntu"))
        self.assertTrue(apt.origin([also, good], "ubuntu"))
        self.assertFalse(apt.origin([also], "ubuntu"))
        for attr, invalid in (("component", "universe"), ("archive", "jammy-security"),
                              ("site", "security.ubuntu.com.example.org"), ("trusted", False)):
            with patch.object(good, attr, invalid):
                self.assertFalse(apt.origin([good, also], "ubuntu"))

    def test_unexpected_dependency(self):
        pkg = self.pkg
        class Cache(dict):
            def get_changes(self):
                return self.selected
        c = Cache({"docker-ce": pkg})
        c.selected, c.broken_count = [pkg], 0
        selected = [apt.candidate(pkg, "docker", self.api)]
        with patch.object(apt, "inspect", return_value={"docker": {"blocked": [], "changes": selected}}):
            self.assertEqual(apt.select(c, self.api, "docker"), selected)
            for rows in ([], [pkg, pkg]):
                c.selected = rows
                with self.assertRaisesRegex(Stop, "DEPENDENCY_REVIEW"):
                    apt.select(c, self.api, "docker")
            c.selected = [pkg]
            for attr in ("marked_reinstall", "marked_delete", "marked_downgrade"):
                with patch.object(pkg, attr, True), self.assertRaisesRegex(Stop, "DEPENDENCY_REVIEW"):
                    apt.select(c, self.api, "docker")
            with patch.object(self.target, "size", 51), self.assertRaisesRegex(Stop, "PACKAGE_SET_CHANGED"):
                apt.select(c, self.api, "docker")


class Transaction(unittest.TestCase):
    def setUp(self):
        self.plan = dict(installation="b" * 32, component="docker", code="c" * 64, installed={"a": "1", "b": "2"},
                         changes=[{"name": "a", "target": "3"}, {"name": "b", "target": "4"}],
                         runtime=dict(services=dict(count=2)), session=digest(encode({})), apt=KEY)
        self.key = digest(encode(self.plan))
        self.doc = dict(schema=1, state="ARMED", plan=self.plan, key=self.key)

    def test_durable_ticket(self):
        current = host.ticket(self.doc)
        self.assertEqual(host.guard.validate_reservation(current), current)
        for field, value in (("request_sha256", "sha256:" + KEY), ("operation_id", KEY),
                             ("scope_id", host.unit(KEY)), ("scope_id", host.reservation.unit(self.key))):
            with self.subTest(field=field), self.assertRaises(host.guard.GuardError):
                host.guard.validate_reservation(dict(current, **{field: value}))
        with self.assertRaises(host.guard.GuardError):
            host.guard.validate_reservation(dict(current, state="released", release_proof_sha256="sha256:" + KEY))

    def test_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "state"
            with patch.object(host, "BASE", directory), patch.object(host, "RECEIPT", directory / "package.json"):
                host.write(self.doc, None)
                self.assertEqual(host.receipt(), self.doc)
                self.assertRaises(Stop, host.write, self.doc, None)
                self.assertRaises(Stop, host.write, self.doc, dict(self.doc, state="VERIFIED"))
                host.write(dict(self.doc, key=KEY), self.doc)
                self.assertRaisesRegex(Stop, "JOURNAL_INVALID", host.receipt)

    def test_compare_partial(self):
        for result, installed in (("BEFORE", self.plan["installed"]), ("AFTER", {"a": "3", "b": "4"}),
                                  ("PARTIAL", {"a": "3", "b": "2"}), ("PARTIAL", {"a": "1"})):
            self.assertEqual(host.compare(self.plan, installed), result)

    def test_pending_and_unreadable_package_db(self):
        @contextmanager
        def pending(*args, **kwargs):
            yield 1, {}, None, self.doc, host.ticket(self.doc)
        with patch.object(host, "locked", pending), patch.object(host.stable, "scope_empty", return_value=False), \
                patch.object(apt, "database", side_effect=Stop("DPKG_INCOMPLETE")):
            info = host.describe()
        self.assertEqual((info["package_state"], info["unit_active"], info["changes"]), ("UNKNOWN", True, 0))
        self.assertEqual(info["plan_id"], self.key)

    def test_no_unlocked_release_or_active_worker(self):
        with patch.object(host.guard, "read_reservation", return_value=host.ticket(self.doc)), \
                patch.object(host, "receipt", return_value=self.doc), patch.object(host.os, "unlink") as unlink:
            self.assertRaises(Stop, host.release, 5, self.doc)
            with patch.object(host.stable, "scope_empty", return_value=False):
                self.doc["state"] = "VERIFIED"
                self.assertRaises(Stop, host.release, 5, self.doc)
                self.assertRaises(Stop, host.dispatch, "resume", "docker", self.key)
            unlink.assert_not_called()

    def test_incomplete_portable_move(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir)
            (path / "notes").mkdir()
            with patch.object(host.portable_init, "BASE", path), patch.object(host.portable_init, "protected"), \
                    patch.object(host.portable_target, "durable_gate") as gate:
                for phase in ("RESERVED", "FROZEN", "OPENING", "STAGED", "CLOSING", "RETURNING"):
                    gate.return_value = {"phase": phase}
                    self.assertRaisesRegex(Stop, "MOVE_PENDING", host.no_move)
                for phase in ("ACTIVE", "PRIMARY", "EMPTY", "CANCELLED", "RETURNED", "RELEASED"):
                    gate.return_value = {"phase": phase}
                    host.no_move()

    def test_retry_rules(self):
        @contextmanager
        def pending(*args, **kwargs):
            yield 1, {}, None, self.doc, host.ticket(self.doc)

        @contextmanager
        def database(*args):
            yield Mock(), Mock()

        name = "0::/system.slice/" + host.unit(self.key)
        with patch.object(Path, "read_text", return_value=name), patch.object(host, "locked", pending), \
                patch.object(host, "implementation", return_value=self.plan["code"]), patch.object(apt, "database", database), \
                patch.object(apt, "versions") as versions, patch.object(apt, "commit") as commit, \
                patch.object(host, "verify") as verify, patch.object(host, "write") as write, \
                patch.object(host.guard, "read_reservation", return_value=host.ticket(self.doc)):
            versions.return_value = {"a": "3", "b": "2"}
            self.assertRaisesRegex(Stop, "CHECK_PACKAGE_STATE", host.transact, "resume", "docker", self.key)
            self.assertRaisesRegex(Stop, "MAINTENANCE_PENDING", host.transact, "apply", "docker", self.key)
            self.assertRaisesRegex(Stop, "PLAN_CHANGED", host.transact, "resume", "ubuntu", self.key)
            versions.return_value = self.plan["installed"]
            with patch.object(host, "snapshot", return_value=dict(self.plan, apt="new")):
                self.assertRaisesRegex(Stop, "PLAN_CHANGED", host.transact, "resume", "docker", self.key)
            commit.assert_not_called()
            verify.assert_not_called()
            write.assert_not_called()
            versions.return_value = {"a": "3", "b": "4"}
            self.assertEqual(host.transact("resume", "docker", self.key), "VERIFIED")
            commit.assert_not_called()
            verify.assert_called_once()
            write.assert_called_once_with(dict(self.doc, state="VERIFIED"), self.doc)


class Registry(unittest.TestCase):
    def test_candidate_binding_and_scope(self):
        legacy = dict(repository="public", manifest_sha256=KEY, coolify_version="4.7.10", fingerprint=KEY,
                      tag="v1.3.0", commit="1"*40)
        record = dict(release=legacy, source="/home/demo/r1", config="/home/demo/config",
                      inventory="/home/demo/hosts", playbook="/home/demo/ansible", collections="/home/demo/c")
        args = NS(tag="v1.4.0", checkout=Path("/home/demo/r2"))
        dest = dict(legacy, commit="2"*40, tag=args.tag)
        directory = Path("/home/demo/state/cli")
        with patch.object(source.registration, "owned_path", side_effect=lambda path, **kw: path), \
                patch.object(source.releases, "verify_release", return_value=dest):
            changed = source.choose(args, directory, record)
            self.assertEqual(changed, dict(record, source=str(args.checkout), release=dest))
            args.checkout = Path("/home/demo/state")
            self.assertRaisesRegex(Stop, "SIBLING_REQUIRED", source.choose, args, directory, record)
            args.checkout = Path("/home/demo/r1")
            self.assertRaisesRegex(Stop, "SOURCE_ALIAS", source.choose, args, directory, record)
            args.checkout = Path("/home/demo/r2")
            dest["fingerprint"] = "f"*64
            self.assertRaisesRegex(Stop, "HOST_MIGRATION_REQUIRED", source.choose, args, directory, record)

    def test_only_audit_can_be_skipped(self):
        record = dict(release=dict(tag="v1.3.0", commit="d"*40))
        state = dict(reason_code="OK", freshness="FRESH", drift=[], pending_host=None, reservation="empty",
                     pending_phase=None, source=dict(**record["release"], verified=True),
                     coolify={"observed": "4.7.10"}, traefik={"observed": "3.7.16"},
                     checks=dict(failed=[], skipped=["audit"], passed=sorted(source.CHECKS)))
        with patch("scripts.solo_vps_cli.status", return_value=state):
            self.assertEqual(source.observed(None, record)["skipped"], ["audit"])
            for field, value in (("pending_host", True), ("reservation", "active"), ("pending_phase", "plan"),
                                 ("drift", ["VERSION_DRIFT"]), ("freshness", "STALE")):
                with patch.dict(state, {field: value}), self.assertRaises(Stop):
                    source.observed(None, record)
            state["checks"]["skipped"] = ["target_operation_guard"]
            self.assertRaises(Stop, source.observed, None, record)
