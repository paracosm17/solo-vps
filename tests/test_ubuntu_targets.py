"""Evaluate the release checks used by setup and the independently callable roles."""
from contextlib import nullcontext
import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import yaml
from jinja2 import Environment, StrictUndefined


ROOT = Path(__file__).resolve().parents[1]
RELEASES = (
    ("Ubuntu", "26.04", "resolute", True),
    ("Ubuntu", "24.04", "noble", True),
    ("Ubuntu", "26.04", "noble", False),
    ("Ubuntu", "24.04", "resolute", False),
    ("Ubuntu", "26.04", "", False),
    ("Ubuntu", "26.10", "stonking", False),
    ("Debian", "26.04", "resolute", False),
    ("Debian", "13", "trixie", True),
    ("Debian", "12", "bookworm", False),
    ("Debian", "13", "bookworm", False),
    ("Debian", "14", "trixie", False),
    ("Ubuntu", "13", "trixie", False),
    ("Ubuntu", "", "", False),
)


def local_module(path):
    # The controller may already have an unrelated installed ansible package.
    plugin = ROOT / "ansible" / path
    spec = importlib.util.spec_from_file_location(plugin.stem, plugin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ansible_jinja():
    module = local_module("filter_plugins/solo_vps_target.py")
    env = Environment(undefined=StrictUndefined, trim_blocks=True)
    env.filters.update(module.FilterModule().filters())
    return env


class DebianSources(unittest.TestCase):
    def test_unconfigured_docker_packages_cannot_pass_as_a_complete_install(self):
        root = ROOT / "ansible/roles/docker/tasks"
        for path in ("main.yml", "verify.yml"):
            first = yaml.safe_load((root / path).read_text())[0]
            self.assertEqual(first["ansible.builtin.import_tasks"], "assert-config.yml")
        tasks = yaml.safe_load((root / "assert-config.yml").read_text())
        audit, = [t for t in tasks if t.get("register") == "solo_vps_docker_dpkg_audit"]
        guard = tasks[tasks.index(audit) + 1]
        cmd = audit["ansible.builtin.command"]
        self.assertEqual(cmd, {"argv": ["/usr/bin/dpkg", "--audit"], "strip_empty_ends": False})
        self.assertIs(audit["check_mode"], False)
        self.assertIs(audit["changed_when"], False)
        env = ansible_jinja()
        for task in (audit, guard):
            applies = env.compile_expression(task["when"])
            self.assertFalse(applies(ansible_facts=dict(distribution="Ubuntu")))
            self.assertTrue(applies(ansible_facts=dict(distribution="Debian")))
        rules = [env.compile_expression(r) for r in guard["ansible.builtin.assert"]["that"]]

        def accepts(rc=0, stdout="", stderr=""):
            result = dict(rc=rc, stdout=stdout, stderr=stderr)
            return all(rule(solo_vps_docker_dpkg_audit=result) for rule in rules)

        self.assertTrue(accepts())
        self.assertFalse(accepts(rc=1))
        self.assertFalse(accepts(stderr="database unavailable"))
        self.assertFalse(accepts(stdout="unpacked"))
        if Path(cmd["argv"][0]).is_file():
            with tempfile.TemporaryDirectory() as folder:
                db = Path(folder)
                (db / "updates").mkdir()
                (db / "info").mkdir()
                (db / "status").write_text("".join(
                    f"Package: {pkg}\nStatus: install ok unpacked\nArchitecture: amd64\n"
                    "Maintainer: Lab <lab@example.invalid>\nVersion: 1\nDescription: lab\n\n"
                    for pkg in self.apt.DOCKER))
                proc = subprocess.run([cmd["argv"][0], "--admindir=" + folder, "--audit"],
                                      capture_output=True, text=True, env={"PATH": os.defpath, "LANG": "C"})
                self.assertEqual(proc.returncode, 0)
                self.assertTrue(all(pkg in proc.stdout for pkg in self.apt.DOCKER))
                self.assertFalse(accepts(proc.returncode, proc.stdout, proc.stderr))

    def test_partial_installation_stops_before_docker_repository_changes(self):
        tasks = yaml.safe_load((ROOT / "ansible/roles/docker/tasks/main.yml").read_text())
        guard, = [task for task in tasks if task["name"].startswith("Stop on partial Debian")]
        for task in tasks[:tasks.index(guard)]:
            self.assertTrue({"ansible.builtin.import_tasks", "ansible.builtin.package_facts",
                             "ansible.builtin.set_fact"} & task.keys())
        env = ansible_jinja()
        applies = env.compile_expression(guard["when"])
        self.assertFalse(applies(ansible_facts=dict(distribution="Ubuntu")))
        self.assertTrue(applies(ansible_facts=dict(distribution="Debian")))
        condition, = guard["ansible.builtin.assert"]["that"]
        accept = env.compile_expression(condition)
        for count in range(len(self.apt.DOCKER) + 1):
            self.assertEqual(accept(solo_vps_docker_packages=self.apt.DOCKER,
                                    solo_vps_docker_missing_packages=self.apt.DOCKER[:count]),
                             count in (0, len(self.apt.DOCKER)))

    def setUp(self):
        self.apt = local_module("library/solo_vps_debian_sources.py")
        self.active = NS(exists=True, has_packages=True, size=4096, is_trusted=True,
                         archive_uri=lambda path: "https://download.docker.com/linux/debian/" + path)
        self.sources = Mock()
        self.sources.find_index.return_value = self.active

    def test_only_active_trusted_security_index_matches(self):
        entry = NS(origin="Debian", label="Debian-Security", component="main", architecture="amd64",
                   not_source=False, codename="trixie-security")
        self.assertTrue(self.apt.security_available(self.sources, [entry]))
        self.assertFalse(self.apt.security_available(self.sources, []))
        for attr, value in (("component", "contrib"), ("architecture", "arm64"), ("not_source", True),
                            ("label", "Debian"), ("origin", "Other"), ("codename", "trixie")):
            bad = NS(**(vars(entry) | {attr: value}))
            self.assertFalse(self.apt.security_available(self.sources, [bad]))
        for inactive in (None, NS(**(vars(self.active) | {"is_trusted": False})),
                         NS(**(vars(self.active) | {"size": 0})), NS(exists=False)):
            self.sources.find_index.return_value = inactive
            self.assertFalse(self.apt.security_available(self.sources, [entry]))

    def test_exact_docker_candidates_on_a_fresh_host(self):
        version = "5:29.10.2-1~debian.13~trixie"
        entry = NS(origin="Docker", label="Docker CE", component="stable", architecture="amd64",
                   not_source=False, archive="trixie")
        candidates = {k: NS(ver_str=version if k.startswith("docker-ce") else "2.4.3-1~debian.13~trixie",
                            arch="amd64", file_list=[(entry, 0)]) for k in self.apt.DOCKER}
        cache = {name: NS(name=name, current_ver=None) for name in candidates}
        policy = NS(get_candidate_ver=lambda package: candidates[package.name])

        def pins(ce=version):
            return self.apt.docker_pins(self.sources, cache, policy, ce)

        self.assertEqual(pins(), [name + "=" + candidate.ver_str for name, candidate in candidates.items()])
        for wrong in ("5:30.0.1-1~debian.13~trixie", "29.10.2", "5:29.10.1-1~debian.13~trixie",
                      "5:29..1-1~debian.13~trixie"):
            with self.assertRaises(ValueError):
                pins(wrong)
        foreign = NS(**(vars(entry) | {"archive": "bookworm"}))
        for item, field, value in (
            (entry, "component", "test"), (entry, "origin", "Other"), (entry, "label", "Other"),
            (self.active, "archive_uri", lambda _: "https://example.invalid/linux/debian/"),
            (self.active, "is_trusted", False), (cache["docker-ce"], "current_ver", object()),
            (candidates["docker-ce-cli"], "ver_str", "29.0.0"),
            (candidates["docker-buildx-plugin"], "file_list", [(entry, 0), (foreign, 1)]),
            (candidates["containerd.io"], "file_list", []), (candidates["docker-compose-plugin"], "arch", "arm64"),
        ):
            with self.subTest(field=field), patch.object(item, field, value), self.assertRaises(ValueError):
                pins()


class UbuntuTargetsTests(unittest.TestCase):
    def test_lifecycle_uses_the_same_early_preflight_and_native_debian_probe(self):
        roles = ROOT / "ansible/roles"
        checks = yaml.safe_load((roles / "preflight/tasks/main.yml").read_text())
        probe, = [t for t in checks if t.get("register") == "solo_vps_preflight_dpkg"]
        self.assertEqual(probe["ansible.builtin.command"]["argv"], ["/usr/bin/dpkg", "--print-architecture"])
        self.assertIs(probe["changed_when"], False)
        self.assertIs(probe["check_mode"], False)
        env = ansible_jinja()
        applies = env.compile_expression(probe["when"])
        fails = env.compile_expression(probe["failed_when"])
        self.assertTrue(applies(ansible_facts=dict(distribution="Debian")))
        self.assertFalse(applies(ansible_facts=dict(distribution="Ubuntu")))
        for rc, arch in ((0, "amd64"), (1, "amd64"), (0, "arm64"), (0, "i386"), (0, ""), (0, "amd64 i386")):
            self.assertEqual(fails(solo_vps_preflight_dpkg=NS(rc=rc, stdout=arch)), (rc, arch) != (0, "amd64"))
        common, = yaml.safe_load((ROOT / "ansible/playbooks/preflight.yml").read_text())
        self.assertEqual(common["roles"], [{"role": "preflight"}])
        for name in ("recover-coolify", "coolify-upgrade", "coolify-upgrade-resume", "coolify-upgrade-preflight",
                     "proxy-upgrade", "coolify-evaluate-upgrade", "coolify-evaluate-resume", "coolify-evaluate-preflight"):
            entry = yaml.safe_load((ROOT / "ansible/playbooks" / (name + ".yml")).read_text())[0]
            self.assertEqual(entry["ansible.builtin.import_playbook"], "preflight.yml")
            if name == "proxy-upgrade":
                # The registered controller handles the qualified proxy write path.
                env.filters["solo_vps_proxy_source_qualified"] = lambda _: False
                condition = env.compile_expression(entry["when"])
                for mode in ("preflight", "upgrade", "resume"):
                    self.assertTrue(condition(ansible_check_mode=False, solo_vps_proxy_mode=mode))
            else:
                self.assertEqual(set(entry), {"name", "ansible.builtin.import_playbook"})

    @patch("scripts.setup_host.setup_guard.debian_amd64", return_value=True)
    def test_setup_and_stable_match_exact_os_records(self, native):
        from scripts.setup_host import setup_guard as guard

        for name, version, codename, valid in RELEASES:
            info = dict(ID=name.lower(), VERSION_ID=version, VERSION_CODENAME=codename)
            with self.subTest(info=info):
                observed = guard.target_system(info, "x86_64")
                expected = ({"ubuntu": version} if name == "Ubuntu" else {"system": guard.DEBIAN})
                self.assertEqual(observed, expected if valid else None)
                active = dict(identity=expected)
                self.assertEqual(guard.stable_system(active, info, "x86_64"), valid)
                self.assertFalse(guard.stable_system(active, info, "aarch64"))
                self.assertEqual(guard.target_system(info, "aarch64"),
                                 expected if valid and name == "Ubuntu" else None)
                self.assertFalse(guard.stable_system(dict(active, recovery={}), info, "x86_64"))
                for marker in (True, "5" * 64):
                    self.assertEqual(guard.stable_system(dict(active, recovery=marker), info, "x86_64"), valid)
        native.return_value = False
        for version, code in guard.UBUNTU.items():
            system = dict(ID="ubuntu", VERSION_ID=version, VERSION_CODENAME=code)
            session = dict(identity={"ubuntu": version})
            self.assertFalse(guard.stable_system(session, system, "x86_64"))
            self.assertFalse(guard.stable_system(dict(session, recovery=True), system, "x86_64"))
        info = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
        self.assertIsNone(guard.target_system(info, "x86_64"))
        self.assertFalse(guard.stable_system(dict(identity={"system": guard.DEBIAN}), info, "x86_64"))

    def test_native_debian_arch_needs_a_successful_unambiguous_dpkg_probe(self):
        from scripts.setup_host import setup_guard as guard
        with patch.object(subprocess, "run") as probe:
            for value in (b"amd64\n", b"i386\n", b"", b"amd64\ni386\n"):
                probe.return_value.stdout = value
                self.assertEqual(guard.debian_amd64(), value == b"amd64\n")
                self.assertEqual(probe.call_args.args[0], ["/usr/bin/dpkg", "--print-architecture"])
                self.assertIs(probe.call_args.kwargs["check"], True)
            for error in (FileNotFoundError(), subprocess.TimeoutExpired("dpkg", 10),
                          subprocess.CalledProcessError(1, "dpkg")):
                probe.side_effect = error
                self.assertFalse(guard.debian_amd64())

    def test_guided_operations_check_profile_before_live_identity(self):
        from scripts import maintenance_host as maintenance, rebuild_journal as rebuild
        from scripts.existing_common import Stop

        session = {"admin": "ops"}
        history = dict(completed="platform", pending=None, verification={"reason_code": "OK"}, session=session)
        names = ["setup.json", "setup.log", ".reservation.json.lock"]
        guard = maintenance.guard
        with patch.object(os, "geteuid", return_value=0), patch.object(os, "listdir", return_value=names), \
                patch.object(guard, "_reservation_directory", return_value=nullcontext((None, 42))), \
                patch.object(guard, "_reservation_lock", return_value=nullcontext()), \
                patch.object(guard, "read_reservation", return_value=None), \
                patch.object(rebuild.setup, "_history", return_value=history), \
                patch.object(maintenance, "receipt", return_value=None), \
                patch.object(maintenance.host, "check_identity", side_effect=Stop("LIVE_CHECK")) as check:
            for profile in (maintenance, rebuild):
                for write in (False, True):
                    for identity in ({"ubuntu": "26.04"}, {}, {"ubuntu": "24.04"}, {"ubuntu": "22.04"},
                                     {"ubuntu": "26.04", "system": maintenance.reservation.setup.DEBIAN},
                                     {"system": maintenance.reservation.setup.DEBIAN}):
                        with self.subTest(module=profile.__name__, write=write, identity=identity):
                            session["identity"] = identity
                            check.reset_mock()
                            allowed = identity in ({"ubuntu": "24.04"}, {"ubuntu": "26.04"},
                                                   {"system": rebuild.setup.DEBIAN})
                            with self.assertRaisesRegex(Stop, "LIVE_CHECK" if allowed else "HOST_MISMATCH"):
                                with profile.locked(write):
                                    self.fail("unexpected lease")
                            if allowed:
                                check.assert_called_once_with(session)
                            else:
                                check.assert_not_called()

    def test_documented_docker_releases_match_host_gate(self):
        policy = yaml.safe_load((ROOT / "docs/contracts/platform-lifecycle-policy.yml").read_text())
        host_vars = yaml.safe_load((ROOT / "ansible/playbooks/group_vars/all/ubuntu.yml").read_text())
        self.assertEqual(
            policy["docker"]["supported_distribution_versions"],
            list(host_vars["solo_vps_ubuntu_releases"]),
        )
        self.assertEqual(policy["docker"]["additional_targets"], [
            dict(distribution="Debian", version="13", codename="trixie", architecture="amd64")])

    def test_host_roles_accept_only_supported_release_pairs(self):
        rules_file = ROOT / "ansible/playbooks/group_vars/all/ubuntu.yml"
        shared = yaml.safe_load(rules_file.read_text())
        jinja = ansible_jinja()
        cases = [(name, version, code, "x86_64", version.split(".")[0], valid)
                 for name, version, code, valid in RELEASES] + [
            ("Ubuntu", "26.04", "resolute", "aarch64", "26", True),
            ("Debian", "13.3", "trixie", "x86_64", "13", True),
            ("Debian", "13.3", "trixie", "aarch64", "13", False),
            ("Debian", "13.3", "trixie", "x86_64", "12", False),
            ("Debian", "13/testing", "trixie", "x86_64", "13", False),
            ("Debian", "13.", "trixie", "x86_64", "13", False),
            ("Kali", "13", "trixie", "x86_64", "13", False)]
        for role, tasks in (
            ("preflight", "main.yml"),
            ("docker", "assert-config.yml"),
            ("backup", "assert-config.yml"),
            ("updates", "main.yml"),
            ("updates", "verify.yml"),
        ):
            directory = ROOT / "ansible/roles" / role
            defaults = yaml.safe_load((directory / "defaults/main.yml").read_text())
            assertions = [
                jinja.compile_expression(expr)
                for task in yaml.safe_load((directory / "tasks" / tasks).read_text())
                for expr in task.get("ansible.builtin.assert", {}).get("that", [])
                if "solo_vps_distribution" in expr or "solo_vps_docker_key_url" in expr
            ]
            self.assertTrue(assertions, role)
            for distro, version, codename, arch, major, expected in cases:
                with self.subTest(role=role, distro=distro, version=version, codename=codename, arch=arch):
                    facts = {
                        "distribution": distro,
                        "distribution_version": version,
                        "distribution_major_version": major,
                        "distribution_release": codename,
                        "architecture": arch,
                        "userspace_architecture": arch,
                    }
                    values = dict(defaults, **shared, ansible_facts=facts)
                    if role == "docker":
                        for name in ("solo_vps_docker_repository_uri", "solo_vps_docker_key_url"):
                            values[name] = jinja.from_string(values[name]).render(**values)
                    allowed = all(rule(**values) for rule in assertions)
                    self.assertEqual(allowed, expected)
                    if expected and distro == "Debian":
                        wrong = dict(values, ansible_facts=dict(facts, userspace_architecture="i386"))
                        self.assertFalse(all(rule(**wrong) for rule in assertions))
                    if role == "docker" and expected:
                        self.assertEqual(values["solo_vps_docker_key_url"],
                                         f"https://download.docker.com/linux/{distro.lower()}/gpg")
                        values["solo_vps_docker_repository_uri"] = "https://example.invalid/linux/other"
                        self.assertFalse(all(rule(**values) for rule in assertions))

    @unittest.skipUnless(shutil.which("apt-config"), "requires the APT configuration parser")
    def test_actual_apt_origin_lists_replace_inherited_values_without_a_reboot(self):
        role = ROOT / "ansible/roles/updates"
        defaults = yaml.safe_load((role / "defaults/main.yml").read_text())
        policy = (role / "templates/99zz-solo-vps-unattended-upgrades.j2").read_text()
        jinja = ansible_jinja()
        jinja.filters["regex_findall"] = lambda text, pattern: re.findall(pattern, text)
        verify = yaml.safe_load((role / "tasks/verify.yml").read_text())
        derives = next(task["ansible.builtin.set_fact"] for task in verify if "ansible.builtin.set_fact" in task)
        guards = [jinja.compile_expression(condition) for task in verify
                  for condition in task.get("ansible.builtin.assert", {}).get("that", [])
                  if "solo_vps_updates_effective_" in condition]
        self.assertEqual(len(guards), 2)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "policy"
            inherited = ('Dir::Etc::Parts "-"; Dir::Etc::main "-";\n'
                         'Unattended-Upgrade::Origins-Pattern {"origin=ThirdParty";};\n'
                         'Unattended-Upgrade::Allowed-Origins {"Other:unstable";};\n'
                         'Unattended-Upgrade::Automatic-Reboot "true";\n')
            for name in ("Ubuntu", "Debian"):
                env = dict(defaults, ansible_facts=dict(distribution=name))
                path.write_text(inherited + jinja.from_string(policy).render(**env))
                config = subprocess.run(["apt-config", "dump"], env={"APT_CONFIG": str(path), "PATH": os.defpath},
                                        text=True, capture_output=True, check=True).stdout
                self.assertNotIn("ThirdParty", config)
                self.assertNotIn("Other:unstable", config)
                self.assertIn('Unattended-Upgrade::Automatic-Reboot "false";', config)
                self.assertIn('Unattended-Upgrade::Automatic-Reboot-WithUsers "false";', config)
                for extra in ("", 'Unattended-Upgrade::Origins-Pattern::extra "origin=ThirdParty";',
                              'Unattended-Upgrade::Allowed-Origins:: "Other:unstable";'):
                    env["solo_vps_updates_apt_config"] = dict(stdout=config + "\n" + extra)
                    for k, expr in derives.items():
                        if "_effective_" in k:
                            env[k] = jinja.compile_expression(expr.strip()[2:-2])(**env)
                    self.assertEqual(all(g(**env) for g in guards), not extra)
                    if not extra and name == "Debian":
                        self.assertEqual(env["solo_vps_updates_effective_origins_patterns"],
                                         ["origin=Debian,codename=trixie-security,label=Debian-Security"])
                        self.assertEqual(env["solo_vps_updates_effective_allowed_origins"], [])

    def test_controller_setup_checks_release_before_installing(self):
        script = (ROOT / "scripts/controller_setup.sh").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Exercise the actual script against a fixture. Stub the package and key tools.
            fixture = work / "os-release"
            (work / "setup").write_text(script.replace("/etc/os-release", str(fixture)))
            stubs = {
                "uname": "echo x86_64",
                "dpkg": "echo amd64",
                "dpkg-query": "echo 'install ok installed'",
                "python3": "exit 0",
                "apt-get": "exit 99",
                "sudo": "exit 99",
            }
            for command, body in stubs.items():
                stub = work / command
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{work}:{os.defpath}"}
            for distro, version, codename, expected in RELEASES:
                with self.subTest(distro=distro, version=version, codename=codename):
                    fixture.write_text(f"ID={distro.lower()}\nVERSION_ID={version}\nVERSION_CODENAME={codename}\n")
                    result = subprocess.run(
                        ["bash", str(work / "setup")], env=env, capture_output=True, text=True
                    )
                    self.assertEqual(result.returncode, 0 if expected else 2, result.stderr)
            fixture.write_text("ID=debian\nVERSION_ID=13\nVERSION_CODENAME=trixie\n")
            for tool, output in (("uname", "aarch64"), ("dpkg", "i386")):
                stub = work / tool
                stub.write_text("#!/bin/sh\necho " + output + "\n")
                result = subprocess.run(["bash", str(work / "setup")], env=env, capture_output=True)
                self.assertEqual(result.returncode, 2)
                stub.write_text("#!/bin/sh\n" + stubs[tool] + "\n")
