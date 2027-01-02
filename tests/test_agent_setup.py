"""Local tests for the optional workstation skill and its setup handoff."""

import base64
from contextlib import nullcontext, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import operator_release, setup_agent as bridge
from tests.test_operator_release import ORG, REPOSITORY, repository_row
from tests.test_operator_setup import key

SKILL = Path(__file__).resolve().parents[1] / "skills" / "solo-vps-setup"
sys.path.insert(0, str(SKILL / "scripts"))
try:
    import install
    import onboarding
    import owner_config as config
    import transport
finally:
    sys.path.pop(0)


def example():
    return dict(VPS_IP="192.0.2.1", ADMIN_KEY_FILE="/example", VPS_HOST_KEY_SHA256="SHA256:" + "A"*43,
                VPS_PASSWORD="private" + "=# literal", COOLIFY_PASSWORD="Test#" + "123 only abc",
                COOLIFY_EMAIL="owner@example.org", DASHBOARD_DOMAIN="panel.example.org",
                RECOVERY_CONSOLE="confirmed")


class ConfigTests(unittest.TestCase):
    def test_apply_help_uses_the_release_platforms(self):
        for tag, newer in (("v2.1.1", False), ("v2.2.0", True), ("v2.3.0", True), ("v2.4.0", True), ("v2.4.1", True)):
            output = io.StringIO()
            with patch.object(transport, "TAG", tag), patch.object(install.os, "umask"), \
                    redirect_stdout(output), self.assertRaises(SystemExit) as complete:
                install.main(["--help"])
            self.assertEqual(complete.exception.code, 0)
            help_text = " ".join(output.getvalue().split())
            for text in ("Установка", "fresh server", "全新服务器", "Ubuntu 24.04", "amd64"):
                self.assertIn(text, help_text)
            for text in ("26.04", "Debian 13"):
                self.assertIs(text in help_text, newer)

    def setUp(self):
        # Honour a private TMPDIR outside any checkout, just like the operator.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name, "setup.env")
        self.cfg = example()
        self.file.write_text("".join(f"{k}={v}\n" for k, v in self.cfg.items()))
        self.file.chmod(0o600)

    def test_private_literal_only(self):
        self.assertEqual(config.read_config(self.file), self.cfg)
        link = self.file.with_suffix(".link")
        link.symlink_to(self.file)
        with self.assertRaises(config.Stop):
            config.read_config(link)
        self.file.chmod(0o644)
        with self.assertRaisesRegex(config.Stop, "PRIVATE_CONFIG"):
            config.read_config(self.file)
        self.file.chmod(0o600)
        for bad in ("VPS_IP=duplicate", "SHELL=unused", "another line"):
            with self.file.open("a") as out:
                out.write(bad + "\n")
            with self.assertRaises(config.Stop):
                config.read_config(self.file)

    def test_missing_fields_do_not_leak_values(self):
        self.file.write_text("VPS_PASSWORD=" + self.cfg["VPS_PASSWORD"])
        buf = io.StringIO()
        with patch.object(install, "provision") as provision, redirect_stdout(buf):
            self.assertEqual(install.main(["--config", str(self.file), "--apply"]), 2)
        provision.assert_not_called()
        result = json.loads(buf.getvalue())
        self.assertEqual(result["stop"], "MISSING")
        self.assertIn("COOLIFY_EMAIL", result["fields"])
        self.assertNotIn(self.cfg["VPS_PASSWORD"], buf.getvalue())

    def test_local_only_and_no_exception_detail(self):
        with (patch.object(install, "validate"), patch.object(install, "prerequisites"),
              patch.object(install, "admin_public_key", return_value=key(b"a")),
              patch.object(install, "browser_session", return_value=nullcontext(None)),
              patch.object(install, "provision", side_effect=OSError("private detail")) as run,
              redirect_stdout(io.StringIO()) as out):
            self.assertEqual(install.main(["--config", str(self.file)]), 0)
            run.assert_not_called()
            self.assertEqual(install.main(["--apply", "--config", str(self.file)]), 2)
        self.assertNotIn("private", out.getvalue())
        self.assertNotIn(str(self.file), out.getvalue())

    def test_invalid_inputs_and_finish(self):
        with patch.object(config.ipaddress, "IPv4Address", return_value=Mock(is_global=True, is_multicast=False)):
            config.validate(self.cfg)
            for invalid in (dict(COOLIFY_PASSWORD="weak"), dict(ADMIN_USER="root"),
                            dict(DASHBOARD_DOMAIN="https://panel.example.org"),
                            dict(VPS_HOST_KEY_SHA256="unknown"), dict(RECOVERY_CONSOLE="no"),
                            dict(VPS_KEY_FILE="/both"), dict(CLOUDFLARE_TOKEN="invalid")):
                with self.assertRaises(config.Stop):
                    config.validate({**self.cfg, **invalid})
            self.cfg.pop("VPS_PASSWORD")
            config.validate(self.cfg, finish=True)
            with self.assertRaises(config.Stop):
                config.validate(self.cfg)

    def test_dns_never_overwrites(self):
        domain, ip = self.cfg["DASHBOARD_DOMAIN"], self.cfg["VPS_IP"]
        self.cfg["CLOUDFLARE_TOKEN"] = "synthetic"
        with patch.object(config, "cloudflare") as api, patch.object(config, "addresses") as dns:
            for records in ({ip, "::1"}, {"192.0.2.2"}):
                dns.return_value = records
                with self.assertRaisesRegex(config.Stop, "CONFLICT"):
                    config.ensure_dns(self.cfg, create=True)
            api.assert_not_called()
            dns.return_value = set()
            api.return_value = [{"type": "CNAME"}]
            with self.assertRaisesRegex(config.Stop, "EXISTS"):
                config.ensure_dns(self.cfg, create=True)
            api.assert_called_once_with(self.cfg, "GET", {"name": domain})
            dns.side_effect = [set(), {ip}]
            api.side_effect = [[], {"content": ip, "proxied": False}]
            config.ensure_dns(self.cfg, create=True)
            self.assertEqual(api.call_args.args[1], "POST")

    def test_host_key_pinned_before_login(self):
        raw = b"synthetic-public-host-key"
        line = self.cfg["VPS_IP"].encode() + b" ssh-ed25519 " + base64.b64encode(raw)
        with patch.object(transport, "run", return_value=line):
            with self.assertRaisesRegex(config.Stop, "HOST_KEY_MISMATCH"):
                transport.host_pin(self.cfg, self.file.parent)
            self.cfg["VPS_HOST_KEY_SHA256"] = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode()[:-1]
            self.assertEqual(transport.host_pin(self.cfg, self.file.parent).read_bytes().strip(), line)

    def test_keyscan_stdout_comment_never_becomes_a_pin(self):
        raw = b"synthetic-public-host-key"
        host = self.cfg["VPS_IP"].encode()
        banner = b"# " + host + b":22 SSH-2.0-OpenSSH_test\r\n"
        line = host + b" ssh-ed25519 " + base64.b64encode(raw)
        with patch.object(transport, "run", return_value=banner + line + b"\n") as scan:
            with self.assertRaisesRegex(config.Stop, "HOST_KEY_MISMATCH"):
                transport.host_pin(self.cfg, self.file.parent)
            self.cfg["VPS_HOST_KEY_SHA256"] = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
            target = transport.host_pin(self.cfg, self.file.parent)
            self.assertEqual(target.read_bytes(), line + b"\n")
            for bad in (b"", line + b"\n" + line, b"unexpected\n" + line,
                        line.replace(host, b"other"), line.replace(b"ed25519", b"rsa"), line + b"!"):
                scan.return_value = banner + bad
                with self.assertRaisesRegex(config.Stop, "^HOST_KEY$"):
                    transport.host_pin(self.cfg, self.file.parent)
                self.assertEqual(target.read_bytes(), line + b"\n")

    def test_skill_release_matches_public_downloads(self):
        root = SKILL.parents[1]
        tag = transport.TAG
        self.assertIn(f"## [{tag.removeprefix('v')}] - ", (root / "CHANGELOG.md").read_text())
        self.assertIn(f"Solo VPS {tag} ", (SKILL / "SKILL.md").read_text())
        url = f"https://github.com/{ORG}/releases/download/{tag}/{SKILL.name}.zip"
        editions = {".ru.md": "README.md", ".md": "README.en.md", ".zh.md": "README.zh-CN.md"}
        for suffix, readme in editions.items():
            with self.subTest(language=suffix):
                self.assertIn(f"]({url})", (root / readme).read_text())
                guide = (root / "docs" / f"agents{suffix}").read_text()
                self.assertIn(f"]({url})", guide)
                self.assertIn(f"]({url}.sha256)", guide)

    def release(self, name):
        return dict(tag_name=transport.TAG, published_at="published", draft=False, prerelease=False,
                    html_url=f"https://github.com/{name}/releases/tag/{transport.TAG}")

    def test_standalone_skill_and_cli_pin_the_same_publisher(self):
        self.assertEqual(transport.REPOSITORY_ID, operator_release.REPOSITORY_ID)
        self.assertEqual(transport.OWNERS, operator_release.REPOSITORY_OWNERS)
        ref = "refs/tags/" + transport.TAG
        self.assertEqual(set(transport.OWNERS), {ORG})
        for name in transport.OWNERS:
            row = repository_row(name)
            source = f"https://github.com/{name}.git"
            with self.subTest(name=name), patch.object(transport, "HTTPSConnection") as client, \
                    patch.object(transport, "run") as run:
                con = client.return_value
                result = con.getresponse.return_value
                result.status = 200
                result.read.side_effect = [json.dumps(x).encode() for x in (row, self.release(name), row)]
                run.return_value = ("b"*40 + "\t" + ref + "\n" + "a"*40 + "\t" + ref + "^{}\n").encode()
                self.assertEqual(transport.release_source(), (source, "a"*40))
                self.assertEqual([c.args[1] for c in con.request.call_args_list],
                                 ["/repositories/1385408074", f"/repos/{name}/releases/tags/{transport.TAG}",
                                  f"/repos/{name}"])
                self.assertEqual(con.close.call_count, 3)
                self.assertIn(source, run.call_args.args[0])
                self.assertIn("http.followRedirects=false", run.call_args.args[0])

    def test_stable_release_required(self):
        row = repository_row(ORG)
        release = self.release(ORG)
        for change in (dict(draft=True), dict(prerelease=True), dict(tag_name="v0.0.0"), dict(html_url=""),
                       dict(html_url=self.release(REPOSITORY)["html_url"])):
            with patch.object(transport, "_github", side_effect=[row, dict(release, **change)]), \
                    patch.object(transport, "run") as run, self.assertRaisesRegex(config.Stop, "RELEASE_UNAVAILABLE"):
                transport.release_source()
            run.assert_not_called()

    def test_refuses_foreign_owner_duplicate_identity_redirect_or_name_reuse(self):
        row = repository_row(ORG)
        for invalid in (repository_row(REPOSITORY), dict(row, id=1394654023),
                        dict(row, owner=repository_row(REPOSITORY)["owner"]),
                        dict(row, owner=dict(row["owner"], id=375163361.0)),
                        dict(row, full_name="other/solo-vps"), dict(row, private=True), dict(row, fork=True)):
            with patch.object(transport, "_github", return_value=invalid), \
                    patch.object(transport, "run") as run, self.assertRaisesRegex(config.Stop, "RELEASE_UNAVAILABLE"):
                transport.release_source()
            run.assert_not_called()
        for status, body in ((301, json.dumps(row)), (200, '{"id":0,' + json.dumps(row)[1:]),
                             (200, "null"), (200, " " * 1048577)):
            with patch.object(transport, "HTTPSConnection") as client, self.assertRaises(config.Stop):
                result = client.return_value.getresponse.return_value
                result.status, result.read.return_value = status, body.encode()
                transport.release_source()
        ref = ("b"*40 + "\trefs/tags/" + transport.TAG + "\n").encode()
        for data in (ref, b"", ref + ref, ref.replace(b"tags/", b"heads/")):
            with patch.object(transport, "_github", side_effect=[row, self.release(ORG), repository_row(REPOSITORY)]), \
                    patch.object(transport, "run", return_value=data), self.assertRaises(config.Stop):
                transport.release_source()

    def test_prepare_binds_the_verified_owner_and_exact_commit_before_running_setup(self):
        source = f"https://github.com/{ORG}.git"
        commit = "a"*40
        conn = transport.Connection([], "root", "/unused")
        with patch.object(conn, "command", return_value=b"") as run:
            for wrong in (source + "/extra", source + ";echo", "https://other.example/x"):
                with self.assertRaises(config.Stop):
                    conn.prepare(wrong, commit)
            run.assert_not_called()
            conn.prepare(source, commit)
        body = run.call_args.args[0]
        self.assertIn("http.followRedirects=false clone", body)
        self.assertIn("--branch " + transport.TAG + " " + source, body)
        self.assertIn("refs/tags/" + transport.TAG + "^{commit}", body)
        self.assertLess(body.index("checkout -q --detach " + commit), body.index("setup --check"))
        self.assertNotIn(REPOSITORY, body)

    def test_password_uses_ephemeral_fd(self):
        secret = self.cfg["VPS_PASSWORD"]
        with transport.password_pipe(secret) as (fds, argv):
            self.assertEqual(argv, ["sshpass", "-d", str(fds[0])])
            self.assertEqual(os.read(fds[0], 1024), secret.encode() + b"\n")
        with self.assertRaises(OSError):
            os.fstat(fds[0])


class FlowTests(unittest.TestCase):
    def test_bad_rotation_policy_stops_before_dns_and_any_install(self):
        conn = transport.Connection([], "root", "/unused")
        with (patch.object(install, "release_source", return_value=(transport.UPSTREAMS[0], "a"*40)),
              patch.object(install, "host_pin"), patch.object(install, "announce"),
              patch.object(install, "connect", return_value=nullcontext(conn)),
              patch.object(conn, "command", side_effect=[b"", config.Stop("CHECK_LOGROTATE")]) as probe,
              patch.object(install, "ensure_dns") as dns, patch.object(conn, "prepare") as prepare):
            with self.assertRaisesRegex(config.Stop, "^CHECK_LOGROTATE$"):
                install.provision(example(), key(b"a"), None, None, False)
            dns.assert_not_called()
            prepare.assert_not_called()
        script, reason = probe.call_args.args
        self.assertEqual(reason, "CHECK_LOGROTATE")
        self.assertIn("/usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf", script)
        with tempfile.TemporaryDirectory() as work:
            program = Path(work) / "probe"
            command = script.replace("/usr/sbin/logrotate", str(program))
            for mode in ("absent", "valid", "broken", "dangling"):
                with self.subTest(mode=mode):
                    if mode == "dangling":
                        program.unlink()
                        program.symlink_to("missing")
                    elif mode != "absent":
                        program.write_text("#!/bin/sh\necho private-log >&2\nexit " +
                                           ("0" if mode == "valid" else "1") + "\n")
                        program.chmod(0o700)
                    result = subprocess.run(["/bin/sh", "-c", command], capture_output=True)
                    self.assertEqual(result.returncode == 0, mode in ("absent", "valid"))
                    self.assertEqual(result.stdout + result.stderr, b"")

    def test_failed_service_stops_before_dns_and_any_install(self):
        conn = transport.Connection([], "root", "/unused")
        with (patch.object(install, "release_source", return_value=(transport.UPSTREAMS[0], "a"*40)),
              patch.object(install, "host_pin"), patch.object(install, "announce"),
              patch.object(install, "connect", return_value=nullcontext(conn)),
              patch.object(conn, "command", return_value=b"private-name.service failed") as probe,
              patch.object(install, "ensure_dns") as dns, patch.object(conn, "prepare") as prepare):
            with self.assertRaisesRegex(config.Stop, "^FAILED_HOST_UNITS$"):
                install.provision(dict(VPS_IP="192.0.2.1", DASHBOARD_DOMAIN="panel.example.org"),
                                  "key", None, None, False)
            self.assertIn("systemctl --failed", probe.call_args.args[0])
            dns.assert_not_called()
            prepare.assert_not_called()

    def test_profile_is_checked_before_dns_and_before_preparing_source(self):
        # Execute the actual shell, replacing only the host facts, not the allowlist.
        conn = transport.Connection([], "root", "/unused")
        for release, target, version, codename, machine, valid in (
            ("v2.1.1", "ubuntu", "24.04", "noble", "x86_64", True),
            ("v2.1.1", "ubuntu", "26.04", "resolute", "x86_64", False),
            ("v2.1.1", "debian", "13", "trixie", "x86_64", False),
            ("v2.2.0", "debian", "13", "trixie", "x86_64", True),
            ("v2.2.0", "debian", "13", "trixie", "aarch64", False),
            ("v2.2.0", "debian", "13", "bookworm", "x86_64", False),
            ("v2.2.0", "debian", "12", "trixie", "x86_64", False),
            ("v2.2.0", "ubuntu", "13", "trixie", "x86_64", False),
            ("v2.2.0", "ubuntu", "26.04", "resolute", "x86_64", True),
            ("v2.2.0", "ubuntu", "24.04", "noble", "x86_64", True),
            ("v2.2.0", "ubuntu", "24.04", "resolute", "x86_64", False),
            ("v2.2.0", "ubuntu", "26.04", "noble", "x86_64", False),
            ("v2.2.0", "ubuntu", "26.04", "resolute", "aarch64", False),
            ("v2.2.0", "debian", "26.04", "resolute", "x86_64", False),
            ("v2.2.0", "ubuntu", "25.10", "questing", "x86_64", False),
            ("v2.3.0", "debian", "13", "trixie", "x86_64", True),
            ("v2.3.0", "debian", "13", "trixie", "aarch64", False),
            ("v2.3.0", "debian", "13", "bookworm", "x86_64", False),
            ("v2.3.0", "debian", "12", "trixie", "x86_64", False),
            ("v2.3.0", "ubuntu", "13", "trixie", "x86_64", False),
            ("v2.3.0", "ubuntu", "26.04", "resolute", "x86_64", True),
            ("v2.3.0", "ubuntu", "24.04", "noble", "x86_64", True),
            ("v2.3.0", "ubuntu", "24.04", "resolute", "x86_64", False),
            ("v2.3.0", "ubuntu", "26.04", "noble", "x86_64", False),
            ("v2.3.0", "ubuntu", "26.04", "resolute", "aarch64", False),
            ("v2.3.0", "debian", "26.04", "resolute", "x86_64", False),
            ("v2.3.0", "ubuntu", "25.10", "questing", "x86_64", False),
            ("v2.4.1", "debian", "13", "trixie", "x86_64", True),
            ("v2.4.1", "debian", "13", "trixie", "aarch64", False),
            ("v2.4.1", "debian", "13", "bookworm", "x86_64", False),
            ("v2.4.1", "debian", "12", "trixie", "x86_64", False),
            ("v2.4.1", "ubuntu", "13", "trixie", "x86_64", False),
            ("v2.4.1", "ubuntu", "26.04", "resolute", "x86_64", True),
            ("v2.4.1", "ubuntu", "24.04", "noble", "x86_64", True),
            ("v2.4.1", "ubuntu", "24.04", "resolute", "x86_64", False),
            ("v2.4.1", "ubuntu", "26.04", "noble", "x86_64", False),
            ("v2.4.1", "ubuntu", "26.04", "resolute", "aarch64", False),
            ("v2.4.1", "debian", "26.04", "resolute", "x86_64", False),
            ("v2.4.1", "ubuntu", "25.10", "questing", "x86_64", False),
        ):
            with self.subTest(release=release, version=version, machine=machine, codename=codename):
                with patch.object(transport, "TAG", release), patch.object(conn, "command", return_value=b"") as probe:
                    conn.fresh()
                script = probe.call_args_list[0].args[0].split("for f in ", 1)[0]
                script = script.replace(". /etc/os-release", ":").replace("$(id -u)", "0")
                script = script.replace("$(uname -m)", machine)
                foreign = script.replace("$(dpkg --print-architecture)", "i386")
                script = script.replace("$(dpkg --print-architecture)", "amd64")
                result = subprocess.run(["/bin/sh", "-c", script], capture_output=True,
                                        env={"ID": target, "VERSION_ID": version, "VERSION_CODENAME": codename})
                self.assertEqual(result.returncode == 0, valid)
                self.assertNotEqual(subprocess.run(
                    ["/bin/sh", "-c", foreign], capture_output=True,
                    env={"ID": target, "VERSION_ID": version, "VERSION_CODENAME": codename}).returncode, 0)

        with (patch.object(install, "release_source", return_value=(transport.UPSTREAMS[0], "a"*40)),
              patch.object(install, "host_pin"), patch.object(install, "announce"),
              patch.object(install, "connect", return_value=nullcontext(conn)),
              patch.object(conn, "command", side_effect=config.Stop("CHECK_FRESH_HOST")) as probe,
              patch.object(install, "ensure_dns") as dns, patch.object(conn, "prepare") as prepare):
            with self.assertRaisesRegex(config.Stop, "CHECK_FRESH_HOST"):
                install.provision(example(), key(b"a"), None, None, False)
            probe.assert_called_once()
            dns.assert_not_called()
            prepare.assert_not_called()

    @patch.object(bridge.platform, "machine", return_value="aarch64")
    def test_agent_rejects_arm_even_though_wizard_accepts_it(self, _arch):
        host = Mock()
        with self.assertRaises(bridge.wizard.Stop):
            bridge.step(host, dict.fromkeys(("stage", "commit", "host", "admin", "domain", "public_key",
                                            "recovery", "login_proved")))
        host.inspect.assert_not_called()
        host.run.assert_not_called()

    def run_flow(self, finish=False, fail=None):
        seen = self.seen = []
        def open_connection(cfg, pin, name, tunnel=False):
            seen.append((name, tunnel))
            conn = Mock()
            def stage(stage, binding, *args, **kwargs):
                self.assertEqual(set(binding), {"admin", "domain", "host", "public_key", "recovery", "commit"})
                seen.append(stage)
            def prove(admin):
                if fail == name:
                    raise config.Stop("LOGIN_FAILED")
                seen.append(name + "_login")
            conn.stage.side_effect = stage
            conn.prepare.side_effect = lambda url, sha: self.assertEqual(
                (url, sha), ("https://github.com/" + ORG + ".git", "a"*40))
            conn.prove_admin.side_effect = prove
            return nullcontext(conn)
        def ui(browser, cfg, fresh, restart, announce):
            seen.append("register" if fresh else "login")
            if fresh:
                restart()
        with (patch.object(install, "connect", side_effect=open_connection),
              patch.object(install, "release_source", return_value=("https://github.com/" + ORG + ".git", "a"*40)),
              patch.object(install, "host_pin"),
              patch.object(install, "onboard", side_effect=ui), patch.object(install, "announce"),
              patch.object(install, "ensure_dns")):
            install.provision(example(), key(b"a"), None, None, finish)

    def test_fresh_admin_before_and_after(self):
        self.run_flow()
        self.assertEqual(self.seen, [("bootstrap", False), "prepare", ("proof", True), "proof_login", "secure",
                                     ("admin", False), "admin_login", "platform", "inspect",
                                     "register", "proxy", "verify"])

    def test_failed_login_stops_next_write(self):
        for account, stage in (("proof", "secure"), ("admin", "platform")):
            with self.assertRaises(config.Stop):
                self.run_flow(fail=account)
            self.assertNotIn(stage, self.seen)

    def test_finish_never_uses_root_or_registers(self):
        self.run_flow(finish=True)
        self.assertEqual(self.seen, [("admin", True), "admin_login", "inspect", "login", "verify"])

    @patch.object(bridge.platform, "machine", return_value="x86_64")
    def test_refuse_unrelated_target_or_existing_platform(self, _arch):
        host = Mock(caller="root")
        cfg = example()
        req = dict(admin="ops", host=cfg["VPS_IP"], domain=cfg["DASHBOARD_DOMAIN"], commit="a"*40,
                   recovery=True, public_key=key(b"a"), stage="prepare", login_proved=False)
        instance = dict(ubuntu="24.04", machine="machine", commit=req["commit"], coolify="4.7.10")
        system = dict(schema="solo-vps.system.v1", distribution="debian", version="13",
                      codename="trixie", architecture="amd64")
        debian = dict(instance, system=system)
        del debian["ubuntu"]
        with patch.object(bridge, "usable_addresses", return_value=[req["host"]]):
            for identity, state in ((instance, {"existing": True}), ({**instance, "commit": "b"*40}, None),
                                    (dict(instance, system=system), None),
                                    (dict(debian, system=dict(system, version=13)), None),
                                    (dict(debian, system=dict(system, future="1")), None),
                                    ({**instance, "ubuntu": "25.10"}, None)):
                host.inspect.return_value = identity, state
                with self.assertRaises(bridge.wizard.Stop):
                    bridge.step(host, req)
            host.run.assert_not_called()
            with patch.object(bridge, "new_admin", return_value=True):
                host.inspect.return_value = debian, None
                self.assertEqual(bridge.step(host, req), "APPLIED")
                debian_session = host.run.call_args.args[0]
                self.assertEqual(debian_session["identity"], debian)
                self.assertEqual(bridge.wizard.system_name(debian), "Debian 13")
                host.inspect.return_value = instance, dict(session=debian_session, completed="apply")
                with self.assertRaisesRegex(bridge.wizard.Stop, "STATE_CHANGED"):
                    bridge.step(host, {**req, "stage": "secure", "login_proved": True})
                for release in ("26.04", "24.04"):
                    host.inspect.return_value = dict(instance, ubuntu=release), None
                    self.assertEqual(bridge.step(host, req), "APPLIED")
                    self.assertEqual(host.run.call_args.args[0]["identity"]["ubuntu"], release)
            session = host.run.call_args.args[0]
            host.inspect.return_value = instance, dict(session=session, completed="apply")
            with self.assertRaises(bridge.wizard.Stop):
                bridge.step(host, {**req, "stage": "secure"})
            self.assertEqual(bridge.step(host, {**req, "stage": "secure", "login_proved": True}), "SECURED")
            host.caller = "ops"
            host.inspect.return_value = instance, dict(session=session, completed="platform",
                                                       verification={"reason_code": "OK"})
            with patch.object(bridge, "check_platform"), self.assertRaisesRegex(bridge.wizard.Stop, "ALREADY_VERIFIED"):
                bridge.step(host, {**req, "stage": "inspect"})

    def test_empty_proxy_pins_current_image_before_native_pull(self):
        for version in ("3.8.2", "3.8.3"):
            for image_id in bridge.OBSERVED_PROXIES[version]:
                with self.subTest(version=version, image_id=image_id):
                    self.check_proxy_pin(version, image_id)

    def check_proxy_pin(self, version, image_id):
        saved = """services:
  traefik:
    image: traefik:v3.8
    container_name: coolify-proxy
    labels:
      coolify.proxy: 'true'
    ports: ['80:80/tcp', '443:443/tcp']
"""
        image = "traefik:v" + version + "@" + bridge.OBSERVED_PROXIES[version][0]
        before = dict(Config={"Image": "traefik:v3.8"}, State={"Running": True, "Health": {"Status": "healthy"}},
                      Image=image_id, NetworkSettings={"Networks": {"coolify": {}}})
        after = {**before, "Config": {"Image": image}}
        model = json.dumps({"services": {"traefik": {"image": "traefik:v3.8"}}, "networks": {"coolify": {}}})
        with (patch.object(bridge, "check_platform"), patch.object(bridge.proxy, "safe_publications", return_value=True),
              patch.object(bridge.proxy, "proxy_state", side_effect=[before, after]),
              patch.object(bridge.proxy, "run", side_effect=[model, before["Image"]]),
              patch.object(bridge.proxy, "native", side_effect=[
                  {"configuration": saved}, {}, {"configuration": bridge.replace_image(saved, image)}
              ]) as native):
            self.assertEqual(bridge.restart_proxy("ops"), "PROXY_READY")
            payload = native.call_args_list[1].args[1]
            self.assertIn(image, payload["configuration"])
            self.assertEqual(payload["original_sha256"], hashlib.sha256(saved.encode()).hexdigest())

    def test_no_proxy_restart_with_apps(self):
        with (patch.object(bridge.proxy, "run", return_value="coolify\ncoolify-db\ncoolify-redis\napp\n"),
              patch.object(bridge.proxy, "native") as native):
            with self.assertRaises(bridge.wizard.Stop):
                bridge.restart_proxy("ops")
            native.assert_not_called()

    def test_origin_exact(self):
        origin = "https://panel.example.org"
        for bad in (origin+".example.org", origin+"@example.org", origin+":8000", "http://panel.example.org"):
            self.assertFalse(onboarding.same_origin(origin, bad))
