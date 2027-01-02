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
NOBLE = {"identity": {"ubuntu": "24.04"}}


class Cli(unittest.TestCase):
    def test_package_plan_commits_to_the_argument_parser(self):
        original = Path.read_bytes
        baseline = host.implementation()

        def alternative(path):
            data = original(path)
            return data + b"# altered" if path.name == "maintenance_arguments.py" else data

        with patch.object(Path, "read_bytes", alternative):
            self.assertNotEqual(host.implementation(), baseline)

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
                patch.object(op.stable, "preview", return_value=op.stable.result("STABLE_PATCH", True, plan_id="b"*64)), \
                patch.object(op.stable, "dispatch") as dispatch:
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                op.coolify(args)
            dispatch.assert_not_called()
        with patch.object(op.os, "geteuid", return_value=0), patch.object(host, "no_move"), \
                patch.object(op.stable, "preview", return_value=op.stable.result("SENTINEL_STALE")), \
                patch.object(op.stable, "dispatch") as dispatch:
            self.assertEqual(op.coolify(args)["reason_code"], "SENTINEL_STALE")
            dispatch.assert_not_called()
        args.action = "plan"
        with patch.object(op.os, "geteuid", return_value=0), patch.object(host, "no_move"), \
                patch.object(op.stable, "preview", return_value=op.stable.result("DEPLOYMENTS_ACTIVE")):
            info = op.coolify(args)
        self.assertEqual((info["reason_code"], info["changes"], info["exit_code"]), ("DEPLOYMENTS_ACTIVE", 0, 2))


class Packages(unittest.TestCase):
    def test_cloud_cache_uses_the_same_uncompressed_package_files(self):
        indexes = [NS(origin="Debian", component="main", architecture="amd64", codename="trixie"+suffix,
                      filename=str(apt.stable_index(url, suffix)[1])) for url, suffix in apt.DEBIAN_LISTS.values()]
        apt.cloud_cache([NS(origin="Docker"), *reversed(indexes)])
        for invalid in [indexes[1:], indexes + indexes[:1], indexes[:1]*3]:
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.cloud_cache(invalid)
        indexes[-1].filename += ".lz4"
        with self.assertRaisesRegex(Stop, "APT_SOURCES"):
            apt.cloud_cache(indexes)

    def test_signed_stable_alias_is_pinned_to_trixie_and_the_installed_index(self):
        body = b"synthetic package index"
        verified = dict(Suite="stable-security", Codename="trixie-security", Label="Debian-Security",
                        Origin="Debian", Date="Wed, 30 Dec 2026 10:00:00 UTC",
                        SHA256=f"{digest(body)} {len(body)} main/binary-amd64/Packages")
        verified["Valid-Until"] = "Wed, 06 Jan 2027 10:00:00 UTC"
        api = Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(apt, "LISTS", Path(tmp)), \
                patch.object(apt, "check_file"), patch.object(apt.time, "time", return_value=1798646400), \
                patch.object(apt.subprocess, "run") as verify:
            path = Path(tmp) / "security.debian.org_dists_stable-security_main_binary-amd64_Packages"
            path.write_bytes(body)
            (Path(tmp) / "security.debian.org_dists_stable-security_InRelease").write_bytes(b"raw")
            verify.return_value = NS(returncode=0, stdout=b"verified")
            args = (*apt.DEBIAN_LISTS["security.list"], "/usr/share/keyrings/debian-archive-keyring.pgp")
            api.TagSection.return_value = verified
            self.assertEqual(apt.signed_index(api, *args), digest(b"raw"))
            self.assertIn("/usr/share/keyrings/debian-archive-keyring.pgp", verify.call_args.args[0])
            self.assertEqual(verify.call_args.kwargs["input"], b"raw")
            api.TagSection.assert_called_once_with("verified")
            for key, value in [("Codename", "forky-security"), ("Suite", "testing-security"),
                               ("Label", "Debian"), ("Origin", "other"), ("Date", "Sat, 30 Dec 2028 10:00:00 UTC"),
                               ("Valid-Until", "Wed, 30 Dec 2026 10:00:00 UTC"),
                               ("SHA256", verified["SHA256"] + "\n" + verified["SHA256"])]:
                api.TagSection.return_value = {**verified, key: value}
                with self.subTest(field=key), self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.signed_index(api, *args)
            api.TagSection.return_value = verified
            path.write_bytes(b"X" + body[1:])
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.signed_index(api, *args)
            path.write_bytes(body)
            verify.return_value.returncode = 1
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.signed_index(api, *args)

    def test_cloud_lists_reject_trusted_overrides_and_implicit_mirrors(self):
        api = Mock()
        api.config.find_dir.return_value = str(apt.LISTS)
        sources = api.SourceList.return_value
        sources.read_main_list.return_value = True
        sources.list = [NS(uri="https://download.docker.com/linux/debian/", dist="trixie", is_trusted=True)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(apt, "check_file"), \
                patch.object(Path, "lstat", return_value=NS(st_mode=0o40755, st_uid=0)), \
                patch.object(apt, "pinned_key") as pin, \
                patch.object(apt, "signed_index", return_value="verified") as index:
            folder = Path(tmp)
            for name, (url, suffix) in apt.DEBIAN_LISTS.items():
                (folder / name).write_bytes(f"deb {url} stable{suffix} main\n".encode())
                sources.list.append(NS(uri=url.rstrip("/") + "/", dist="stable" + suffix, is_trusted=True))
            line = "deb http://deb.debian.org/debian stable main\n"
            for ext in (".gpg", ".pgp"):
                key = ("/usr/share/keyrings/debian-archive-keyring" + ext, digest(b"current"))
                pin.return_value = key
                index.reset_mock()
                self.assertEqual(len(apt.debian_lists(api, folder, key)[1]), 3)
                self.assertEqual([call.args[-1] for call in index.call_args_list], [key[0]] * 3)
                pin.return_value = (key[0], digest(b"changed"))
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.debian_lists(api, folder, key)
                pin.return_value = key
            sources.list[-1].is_trusted = False
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.debian_lists(api, folder, key)
            sources.list[-1].is_trusted = True
            sources.list.append(sources.list[-1])
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.debian_lists(api, folder, key)
            sources.list.pop()
            for source in (line + line, line.replace("deb ", "deb [trusted=yes] "),
                           line.replace("stable", "testing"), line.replace("deb.debian", "other.debian")):
                (folder / "default.list").write_text(source)
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.debian_lists(api, folder, key)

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

    def test_explicit_suites_and_cross_distribution_refusal(self):
        sessions = [(NOBLE, "noble"), (dict(identity={"ubuntu": "26.04"}), "resolute"),
                    (dict(identity={"system": host.reservation.setup.DEBIAN}), "trixie")]
        for session, suite in sessions:
            self.assertEqual(host.suite(session), suite)
            wrong = "ubuntu" if suite == "trixie" else "debian"
            with self.assertRaisesRegex(Stop, "HOST_MISMATCH"):
                host.snapshot(session, None, None, None, wrong)
            with self.assertRaisesRegex(Stop, "HOST_MISMATCH"):
                apt.select(None, None, wrong, suite)
            self.origin.archive = suite
            for other in apt.SUITES.values():
                self.assertEqual(apt.origin([self.origin], "docker", other), suite == other)
        with self.assertRaisesRegex(Stop, "HOST_MISMATCH"):
            host.suite(dict(identity=dict(ubuntu="24.04", system=host.reservation.setup.DEBIAN)))

    def test_bind_actual_deb822_paragraphs_and_reject_folded_fields(self):
        os_file = Path("/etc/apt/sources.list.d/debian.sources")
        fields = b"Types: deb\nURIs: https://deb.debian.org/debian\nSuites: trixie\nComponents: main\nSigned-By: key\n"
        valid = fields + b"\n" + fields
        with patch.object(apt, "check_file"), patch.object(Path, "read_bytes", return_value=valid) as read:
            rows, signature = apt.stanzas(os_file, [5, 5])
            self.assertEqual(signature, digest(valid))
            read.return_value = fields + b"Architectures: amd64\n"
            self.assertEqual(len(apt.stanzas(Path("docker.sources"), [6])[0]), 6)
            read.return_value = b"# comment\n" + valid
            self.assertEqual(apt.stanzas(os_file, [5, 5]), (rows, digest(read.return_value)))
            for wrong in (fields * 2, valid.replace(b"Signed-By", b" Signed-By"),
                          valid.replace(b"URIs", b"\tURIs"), valid.replace(b"Components", b"\nComponents"),
                          valid.replace(b"Types:", b"Types:\x00")):
                read.return_value = wrong
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.stanzas(os_file, [5, 5])
        config = Mock()
        config.find.return_value = "i386"
        with self.assertRaisesRegex(Stop, "APT_POLICY"):
            apt.apt_configuration(NS(config=config), "trixie")

    def test_only_the_packaged_debian_keyring_alias_is_accepted(self):
        source = Path("/usr/share/keyrings/debian-archive-keyring.gpg")
        actual = source.with_suffix(".pgp")
        link = NS(st_mode=0o120777, st_uid=0, st_size=26)
        directory = NS(st_mode=0o40755, st_uid=0)
        regular = NS(st_mode=0o100644, st_uid=0, st_size=512)
        stats = {source: link, actual: regular, source.parent: directory, Path("/etc/apt/keyrings/docker.asc"): link}
        with patch.object(Path, "lstat", autospec=True, side_effect=stats.__getitem__), \
                patch.object(Path, "is_symlink", return_value=True), \
                patch.object(apt.os, "readlink", return_value=actual.name) as read, \
                patch.object(Path, "read_bytes", return_value=b"stock") as contents:
            self.assertEqual(apt.pinned_key(source), (str(actual), digest(b"stock")))
            for other in ("other", "../" + actual.name, str(actual)):
                read.return_value = other
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.pinned_key(source)
            read.return_value = actual.name
            for path, invalid in ((actual, link), (source, NS(st_uid=42)),
                                  (source.parent, NS(st_mode=0o40777, st_uid=0))):
                with patch.dict(stats, {path: invalid}), self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.pinned_key(source)
            with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                apt.pinned_key(Path("/etc/apt/keyrings/docker.asc"))
            contents.assert_called_once()

    def test_debian_mirror_contents_are_checked(self):
        fields = []
        for name, suites in (("debian", "trixie trixie-updates trixie-backports"),
                             ("debian-security", "trixie-security")):
            fields += ["Types: deb deb-src", f"URIs: mirror+file:///etc/apt/mirrors/{name}.list",
                       f"Suites: {suites}", "Components: main", "Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg"]
        expected = {"debian": ["https://deb.debian.org/debian"],
                    "debian-security": ["https://deb.debian.org/debian-security"]}
        with patch.object(apt, "data_lines", side_effect=lambda p: expected[p.stem]), \
                patch.object(Path, "lstat", return_value=NS(st_mode=0o40755, st_uid=0)):
            self.assertEqual(apt.os_sources(fields, "trixie"), expected)
            for i, bad in ((1, "URIs: file:///tmp/site"), (2, "Suites: stable"),
                           (3, "Components: main contrib"), (4, "Trusted: yes"), (7, "Suites: noble-security")):
                changed = fields.copy()
                changed[i] = bad
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.os_sources(changed, "trixie")
            for urls in (["https://deb.debian.org/debian-security", "https://example.com/"],
                         ["https://deb.debian.org/debian"], ["https://other.invalid/debian-security"]):
                expected["debian-security"] = urls
                with self.assertRaisesRegex(Stop, "APT_SOURCES"):
                    apt.os_sources(fields, "trixie")

    def test_only_the_matching_security_pocket_authorizes_a_package(self):
        sec = NS(codename="trixie-security", archive="stable-security", component="main", trusted=True,
                 origin="Debian", label="Debian-Security", site="")
        main = NS(**dict(vars(sec), codename="trixie", archive="stable", label="Debian", site="deb.debian.org"))
        self.assertTrue(apt.origin([sec], "debian", "trixie"))
        self.assertTrue(apt.origin([main, sec], "debian", "trixie"))
        self.assertFalse(apt.origin([main], "debian", "trixie"))
        for change in (dict(trusted=False), dict(component="non-free"), dict(site="foreign.example"),
                       dict(origin="Ubuntu"), dict(label="Debian"), dict(archive="testing-security"),
                       dict(codename="bookworm-security"), dict(codename="trixie-backports")):
            foreign = NS(**dict(vars(sec), **change))
            self.assertFalse(apt.origin([sec, foreign], "debian", "trixie"))
        ubuntu = NS(archive="resolute-security", label="Ubuntu", origin="Ubuntu",
                    site="security.ubuntu.com", component="main", trusted=True)
        self.assertTrue(apt.origin([ubuntu], "ubuntu", "resolute"))
        self.assertFalse(apt.origin([ubuntu], "ubuntu", "noble"))

    def test_installer_configuration_binds_hooks_and_rejects_redirects(self):
        data = 'Dir::Bin::dpkg "/usr/bin/dpkg";\nDPkg::Pre-Install-Pkgs:: "/usr/bin/true";'
        config = NS(dump=Mock(return_value=data), find_file=Mock(return_value="/usr/bin/dpkg"),
                    find=Mock(return_value=apt.ENV["PATH"]), value_list=Mock(return_value=[]))
        policy = apt.installer_policy(config)
        for change in ("DPkg::Pre-Invoke", "DPkg::Post-Invoke", "DPkg::Pre-Install-Pkgs"):
            with self.subTest(change=change):
                config.dump.return_value = data + "\n" + change + ':: "/usr/bin/true";'
                self.assertNotEqual(apt.installer_policy(config), policy)
        for method, value in (("find", "/opt/bin"), ("value_list", ["--root=/test"]),
                              ("find_file", "/opt/dpkg")):
            with patch.object(config, method, return_value=value):
                self.assertRaisesRegex(Stop, "APT_POLICY", apt.installer_policy, config)

    def test_limits(self):
        row = apt.candidate(self.pkg, "docker", self.api, "noble")
        self.assertEqual((row["name"], row["sha256"]), ("docker-ce", KEY))
        cases = ((self.pkg._pkg, "selected_state", 2), (self.target, "version", "5:30.0-1"),
                 (self.target, "version", "5:29.10.0-1"), (self.target, "version", "5:29.10.1-1"),
                 (self.target, "architecture", "arm64"), (self.target, "record", {}),
                 (self.target, "size", 0), (self.target, "downloadable", False),
                 (self.origin, "trusted", False), (self.origin, "label", "different"),
                 (self.origin, "site", "example.org"), (self.origin, "component", "test"))
        for obj, attr, value in cases:
            with self.subTest(attr=attr), patch.object(obj, attr, value), self.assertRaises(Stop):
                apt.candidate(self.pkg, "docker", self.api, "noble")

    def test_policy_cannot_hide_security_version(self):
        self.pkg.name = "curl"
        self.pkg.is_upgradable = True
        self.pkg.versions = [self.target, NS(version="5:29.10.2", origins=[NS(archive="noble-security")])]
        fake = Mock()
        fake.__iter__ = Mock(return_value=iter([self.pkg]))
        fake.__getitem__ = Mock(return_value=self.pkg)
        with patch.object(apt, "versions", return_value={"curl": "5:29.10.1-1"}):
            info = apt.inspect(fake, self.api, "noble")
        self.assertEqual(info["ubuntu"]["blocked"][0]["reason_code"], "SECURITY_CANDIDATE_HIDDEN")

    def test_ubuntu_security(self):
        good = NS(archive="noble-security", label="Ubuntu", origin="Ubuntu",
                  site="security.ubuntu.com", component="main", trusted=True)
        also = NS(**dict(vars(good), archive="noble-updates", site="archive.ubuntu.com"))
        self.assertTrue(apt.origin([good], "ubuntu", "noble"))
        self.assertTrue(apt.origin([also, good], "ubuntu", "noble"))
        self.assertFalse(apt.origin([also], "ubuntu", "noble"))
        for attr, invalid in (("component", "universe"), ("archive", "jammy-security"),
                              ("site", "security.ubuntu.com.example.org"), ("trusted", False)):
            with patch.object(good, attr, invalid):
                self.assertFalse(apt.origin([good, also], "ubuntu", "noble"))

    def test_unexpected_dependency(self):
        pkg = self.pkg
        class Cache(dict):
            def get_changes(self):
                return self.selected
        c = Cache({"docker-ce": pkg})
        c.selected, c.broken_count = [pkg], 0
        selected = [apt.candidate(pkg, "docker", self.api, "noble")]
        with patch.object(apt, "inspect", return_value={"docker": {"blocked": [], "changes": selected}}):
            self.assertEqual(apt.select(c, self.api, "docker", "noble"), selected)
            for rows in ([], [pkg, pkg]):
                c.selected = rows
                with self.assertRaisesRegex(Stop, "DEPENDENCY_REVIEW"):
                    apt.select(c, self.api, "docker", "noble")
            c.selected = [pkg]
            for attr in ("marked_reinstall", "marked_delete", "marked_downgrade"):
                with patch.object(pkg, attr, True), self.assertRaisesRegex(Stop, "DEPENDENCY_REVIEW"):
                    apt.select(c, self.api, "docker", "noble")
            with patch.object(self.target, "size", 51), self.assertRaisesRegex(Stop, "PACKAGE_SET_CHANGED"):
                apt.select(c, self.api, "docker", "noble")


class Transaction(unittest.TestCase):
    def setUp(self):
        self.plan = dict(installation="b" * 32, component="docker", code="c" * 64, installed={"a": "1", "b": "2"},
                         changes=[{"name": "a", "target": "3"}, {"name": "b", "target": "4"}],
                         runtime=dict(services=dict(count=2)), session=digest(encode({})), apt=KEY)
        self.key = digest(encode(self.plan))
        self.doc = dict(schema=1, state="ARMED", plan=self.plan, key=self.key, installer="NOT_STARTED")

    def test_check_present_and_missing_container_health(self):
        row = KEY + " sha256:" + "b" * 64 + " running "
        for health in ("none", "healthy", "unhealthy", "starting"):
            with self.subTest(health=health), patch.object(host.host, "docker",
                                                           side_effect=[KEY, row + health]) as docker:
                if health in ("none", "healthy"):
                    self.assertEqual(host.running()["count"], 1)
                else:
                    self.assertRaisesRegex(Stop, "CHECK_WORKLOADS", host.running)
                self.assertIn('index .State "Health"', docker.call_args.args[2])

    def test_durable_ticket(self):
        current = host.ticket(self.doc)
        self.assertEqual(host.guard.validate_reservation(current), current)
        for field, value in (("request_sha256", "sha256:" + KEY), ("operation_id", KEY),
                             ("scope_id", host.unit(KEY)), ("scope_id", host.reservation.unit(self.key))):
            with self.subTest(field=field), self.assertRaises(host.guard.GuardError):
                host.guard.validate_reservation(dict(current, **{field: value}))
        with self.assertRaises(host.guard.GuardError):
            host.guard.validate_reservation(dict(current, state="released", release_proof_sha256="sha256:" + KEY))

    def test_no_dispatch_from_unprivileged_parent(self):
        with patch.object(host.os, "geteuid", return_value=1000), patch.object(host.subprocess, "run") as run:
            self.assertRaisesRegex(Stop, "ON_VPS_ROOT_REQUIRED", host.dispatch, "apply", "docker", self.key)
            run.assert_not_called()

    def test_guard_directory_sync_precedes_handoff(self):
        with patch.object(host.portable_init, "sync"), patch.object(host.os, "fsync", side_effect=OSError()), \
                patch.object(host, "receipt", return_value=self.doc), patch.object(host.guard, "read_reservation",
                                                                          return_value=host.ticket(self.doc)):
            self.assertRaisesRegex(Stop, "CLAIM_NOT_DURABLE", host.sync_claim, 8, self.doc)

    def test_temporary_ticket_is_diagnostic_only(self):
        temp = ".reservation.json.0123456789abcdef.tmp"
        encoded = host.guard.encode_json(host.ticket(self.doc))
        with patch.object(host.guard, "read_private", return_value=encoded[:84]) as read:
            host.interrupted_files(8, {temp}, self.doc, None)
            self.assertRaises(Stop, host.interrupted_files, 8, {temp}, self.doc, host.ticket(self.doc))
            self.assertRaises(Stop, host.interrupted_files, 8, {temp, temp+"2"}, self.doc, None)
            read.return_value = b"unknown"
            self.assertRaisesRegex(Stop, "UNKNOWN_TEMPORARY_CLAIM", host.interrupted_files, 8, {temp}, self.doc, None)

    def test_cancelled_unpublished_ticket_preserves_diagnosis(self):
        session = {"installation_id": self.plan["installation"]}
        self.plan["session"] = digest(encode(session))
        self.doc.update(state="CANCELLED", key=digest(encode(self.plan)))

        @contextmanager
        def previous(**options):
            yield 5, session, None, self.doc, None

        with patch.object(host, "locked", previous), patch.object(host.os, "listdir",
                return_value=[".reservation.json.0123456789abcdef.tmp"]), patch.object(host.os, "unlink") as unlink:
            info = host.describe()
            self.assertEqual(info["phase"], "CANCELLED")
            self.assertEqual(info["plan_id"], self.doc["key"])
            self.assertEqual((info["reason_code"], info["changes"]), ("CHECK_GUARD_DIRECTORY", 0))
            unlink.assert_not_called()

    def test_stable_worker_rechecks_portable_gate(self):
        candidate = dict(origin={"version": "4.7.12"}, target={"version": "4.7.13"})
        lease = Mock()
        key = op.stable.fingerprint(candidate)
        lease.job = {"id": key, "plan": candidate}
        with patch.object(op.stable, "plan", return_value=candidate), \
                patch.object(op.stable.os.path, "lexists", return_value=True), \
                patch.object(host, "no_move", side_effect=[False, Stop("MOVE_PENDING"), Stop("MOVE_PENDING")]):
            op.stable.portable_boundary()
            for resume in (False, True):
                with self.assertRaisesRegex(op.stable.Blocked, "CHECK_PORTABLE_STATE"):
                    op.stable.run_job(lease, key, resume)
        lease.begin.assert_not_called()
        lease.reserve.assert_not_called()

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
            yield 1, NOBLE, None, self.doc, host.ticket(self.doc)
        with patch.object(host, "locked", pending), patch.object(host.stable, "scope_empty", return_value=False), \
                patch.object(apt, "database", side_effect=Stop("DPKG_INCOMPLETE")):
            info = host.describe()
        self.assertEqual((info["package_state"], info["unit_active"], info["changes"]), ("UNKNOWN", True, 0))
        self.assertEqual(info["plan_id"], self.key)

    def test_cancelled_claim_explains_finalize_without_reinstall(self):
        self.doc["state"] = "CANCELLED"

        @contextmanager
        def pending(*args, **kwargs):
            yield 1, NOBLE, None, self.doc, host.ticket(self.doc)

        with patch.object(host, "locked", pending), patch.object(host.os, "listdir", return_value=[]), \
                patch.object(host, "implementation", return_value=self.plan["code"]), \
                patch.object(host.stable, "scope_empty", return_value=True), patch.object(apt, "commit") as commit, \
                patch.object(apt, "database", side_effect=Stop("DPKG_INCOMPLETE")), \
                patch.object(host.Path, "read_text", return_value="0::/system.slice/" + host.unit(self.key)):
            info = host.describe()
            self.assertEqual((info["phase"], info["next_action"]), ("CANCELLED", "FINISH_CANCELLATION"))
            self.assertEqual(host.transact("resume", "docker", self.key), "CANCELLED")
            commit.assert_not_called()

    def test_no_unlocked_release_or_active_worker(self):
        with patch.object(host.guard, "read_reservation", return_value=host.ticket(self.doc)), \
                patch.object(host, "receipt", return_value=self.doc), patch.object(host.os, "unlink") as unlink:
            self.assertRaises(Stop, host.release, 5, self.doc)
            with patch.object(host.stable, "scope_empty", return_value=False), patch.object(host.os, "geteuid", return_value=0):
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

    def test_ubuntu_must_not_release_stale_socket_after_apt_hook(self):
        plan = dict(self.plan, component="ubuntu", sockets=None)
        key = digest(encode(plan))
        job = dict(self.doc, plan=plan, state="VERIFIED", installer="SUCCESS", key=key)

        @contextmanager
        def lease(*args, **kwargs):
            yield 1, NOBLE, None, job, host.ticket(job)

        @contextmanager
        def database(write, suite):
            self.assertEqual(suite, "noble")
            self.assertFalse(write)
            yield Mock(), Mock()

        sockets = dict(daemon={"socket": [1, 2]}, clients={name: {"socket": [1, 2]} for name in host.clients.SERVICES})
        with patch.object(host, "locked", lease), patch.object(host, "implementation", return_value=plan["code"]), \
                patch.object(host.stable, "scope_empty", return_value=True), patch.object(apt, "database", database), \
                patch.object(apt, "versions", return_value={"a": "3", "b": "4"}), patch.object(host, "match_runtime"), \
                patch.object(host, "runtime", return_value=plan["runtime"]), patch.object(host, "release") as release, \
                patch.object(host.clients, "observe", return_value=sockets), patch.object(host.clients, "restart") as restart:
            host.verify(plan, NOBLE, None)
            sockets["daemon"]["socket"] = [1, 3]
            self.assertRaisesRegex(Stop, "PACKAGES_INSTALLED_VERIFY_HOST", host.end, "ubuntu", key)
            release.assert_not_called()
            restart.assert_not_called()

    def test_engine_warmup_only_repeats_read_checks(self):
        @contextmanager
        def database(write, suite):
            self.assertEqual(suite, "noble")
            self.assertFalse(write)
            yield Mock(), Mock()

        with patch.object(apt, "database", database), patch.object(apt, "commit") as install, \
                patch.object(apt, "versions", return_value={"a": "3", "b": "4"}), \
                patch.object(host, "match_runtime") as versions, patch.object(host.time, "sleep") as wait, \
                patch.object(host, "runtime", side_effect=[Stop("UNHEALTHY"), self.plan["runtime"], {}]):
            with patch.object(host.clients, "verify") as client_check:
                host.verify(dict(self.plan, sockets={"original": True}), NOBLE, None)
                client_check.assert_called_once()
            self.assertRaisesRegex(Stop, "PACKAGES_INSTALLED_VERIFY_HOST", host.verify, self.plan, NOBLE, None)
            wait.assert_called_once_with(5)
            versions.assert_called_once()
            install.assert_not_called()

    def test_retry_rules(self):
        @contextmanager
        def pending(*args, **kwargs):
            yield 1, NOBLE, None, self.doc, host.ticket(self.doc)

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
            self.doc.update(state="INSTALLING", installer="UNKNOWN")
            self.assertRaisesRegex(Stop, "CHECK_PACKAGE_STATE", host.transact, "resume", "docker", self.key)
            commit.assert_not_called()
            versions.return_value = {"a": "3", "b": "4"}
            with patch.object(host, "sync_claim"):
                self.assertEqual(host.transact("resume", "docker", self.key), "VERIFIED")
            commit.assert_not_called()
            verify.assert_called_once()
            write.assert_called_once_with(dict(self.doc, state="VERIFIED"), self.doc)


class Registry(unittest.TestCase):
    def test_source_versions(self):
        allowed = {"v1.%s.0" % n for n in range(2, 10)} | {"v2.0.0", "v2.1.0", "v2.1.1", "v2.2.0", "v2.3.0", "v2.4.0", "v2.4.1"}
        candidates = {"v%d.%d.%d" % (major, minor, patch) for major in range(4)
                      for minor in range(12) for patch in range(2)}
        self.assertEqual({tag for tag in candidates if source.TAG.fullmatch(tag)}, allowed)
        for tag in ("v1.07.0", "v2.0.0-rc.1", "v2.1.1-rc.1", "v2.1.2", "v2.1.01", "v1.5.0\n", "1.6.0",
                    "v2.2.1", "v2.2.0-rc.1", "v2.4.2", "v2.4.01", "v2.4.1-rc.1"):
            self.assertIsNone(source.TAG.fullmatch(tag))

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
