"""Exercise the real wizard and target files without invoking sudo, systemd, SSH or a VPS."""

from __future__ import annotations

import base64
from contextlib import redirect_stdout, redirect_stderr
import io
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml

from scripts import operator_setup as wizard, setup_host as host, solo_vps_cli as cli
from scripts.operator_installation import ED25519_WIRE_HEADER
from scripts.operator_lifecycle import apply_host
from scripts.operator_setup import setup_guard as setup

guard = setup.guard


ROOT = Path(__file__).resolve().parents[1]
IP = "10.1.2.3"
DOMAIN = "panel.example.org"
INPUTS = ["", "ops", DOMAIN, "INSTALL"]
PROOFS = ["RECOVERY", "SECURE"]
DOCKER_PATHS = tuple(map(Path, (
    "/var/lib/docker", "/etc/docker", "/run/docker.sock", "/usr/bin/docker", "/snap/bin/docker",
)))


def key(char):
    return "ssh-ed25519 " + base64.b64encode(ED25519_WIRE_HEADER + char * 32).decode()


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "root/solo-vps"
        self.data = self.source.parent / host.DATA
        self.admin = self.base / "home/ops"
        self.state = self.base / "var/lib/solo-vps"
        self.state.parent.mkdir(parents=True)
        self.path = self.state / "operation-guard/reservation.json"
        self.fence = setup.FirstInstall(self.path, os.getuid())
        self.coolify = self.base / "data/coolify"
        for name in ("config/config.example.yml", "config/coolify-release.yml",
                     "ansible/inventories/example/hosts.yml", "Makefile", "bin/solo-vps"):
            target = self.source / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        for path in [self.source, *self.source.rglob("*")]:
            path.chmod(0o700 if path.is_dir() else 0o600)
        self.calls = []
        self.fail = None
        self.interrupt = None
        self.caller = "root"
        self.uid = os.getuid()
        self.admin_uid = self.uid or 1001
        self.version = "26.04"
        self.run_patch(patch.multiple(host, SOURCE=self.source, HOMES=self.admin.parent,
                                      POLICY=self.base / "hardening.conf", HARDENED=self.state / "ssh-hardened",
                                      COOLIFY=self.coolify, LOG=self.path.with_name("setup.log")))
        # The controller may have its own Docker installation. Only probe the synthetic host.
        present = host.present

        def fixture_present(path):
            if not path.is_relative_to(self.base):
                self.assertIn(path, DOCKER_PATHS, "unexpected probe outside the test host")
                path = self.base / path.relative_to("/")
            return present(path)

        self.run_patch(patch.object(host, "present", fixture_present))
        self.run_patch(patch.object(wizard, "FirstInstall", return_value=self.fence))
        self.run_patch(patch.object(cli, "ROOT", self.source))
        self.run_patch(patch.object(host, "usable_addresses", return_value=[IP]))
        self.run_patch(patch.object(wizard, "usable_addresses", return_value=[IP]))
        self.run_patch(patch.object(host, "check_capacity"))
        self.run_patch(patch.object(host, "check_units"))
        self.run_patch(patch.object(host, "check_logrotate"))
        self.dash = self.run_patch(patch.object(wizard, "check_dashboard"))
        self.run_patch(patch.object(host.pwd, "getpwnam", side_effect=self.account))
        self.run_patch(patch.object(host.SetupHost, "identity", self.identity))
        original = host.regular
        self.run_patch(patch.object(host, "regular", side_effect=lambda path, uid: original(path, self.uid)))
        self.run_patch(patch.object(subprocess, "run", side_effect=self.simulate))
        self.run_patch(patch.object(wizard.getpass, "getpass", return_value=key(b"h") + " comment-SECRET"))
        self.run_patch(patch.object(wizard.sys.stdin, "isatty", return_value=True))

    def run_patch(self, p):
        self.addCleanup(p.stop)
        return p.start()

    def identity(self):
        return dict(ubuntu=self.version, commit=None, source=host.source_digest(self.source, self.uid),
                    coolify=host.load_release(self.source / "config/coolify-release.yml")["version"])

    def account(self, name):
        if name != "ops" or not self.admin.exists():
            raise KeyError(name)
        return SimpleNamespace(pw_uid=self.admin_uid, pw_dir=str(self.admin))

    def simulate(self, argv, **kwargs):
        stage = argv[-1]
        self.calls.append(stage)
        self.assertIn(stage, (*setup.STAGES, "verify-ssh", "verify-coolify", "verify", "audit"))
        if stage in setup.STAGES:
            self.assertEqual(argv[0], "/usr/bin/systemd-run")
            self.assertIn("--property=ExitType=cgroup", argv)
            self.assertEqual(guard.read_state(self.path, self.uid), "active")
            with self.assertRaises(guard.GuardBusy):
                self.fence.inspect()
            self.assertEqual(stage == "platform", "--setenv=ANSIBLE_TRANSPORT=local" in argv)
            self.assertEqual(stage == "secure", any("SSH_HARDENING_CONFIRM=" in arg for arg in argv))
            self.assertIn("--uid=ops" if stage == "platform" else "--uid=root", argv)
            if self.interrupt == stage:
                raise KeyboardInterrupt()
            if self.fail == stage:
                raise subprocess.CalledProcessError(2, argv)
        else:
            self.assertEqual(argv[:6], ["/usr/bin/sudo", "-n", "-H", "-u", "ops", "--"])
            self.assertEqual(kwargs["cwd"], self.admin / "solo-vps")
            kwargs["stdout"].write(b"private log SECRET\n")
            return SimpleNamespace(returncode=int(self.fail == stage))

        if stage == "setup":
            (self.data / "config").mkdir(parents=True)
            shutil.copyfile(self.source / "config/config.example.yml", self.data / "config/config.yml")
            shutil.copyfile(self.source / "ansible/inventories/example/hosts.yml", self.data / "config/hosts.yml")
            (self.source.parent / ".ssh").mkdir()
            (self.source.parent / ".ssh/id_ed25519.pub").write_text(key(b"a") + " automation\n")
        elif stage == "apply":
            with redirect_stdout(io.StringIO()):
                apply_host(self.source, self.data / "config/config.yml", self.data / "config/hosts.yml",
                           None, run_step=lambda args: None)
            shutil.copytree(self.source, self.admin / "solo-vps")
            shutil.copytree(self.data, self.admin / host.DATA)
            (self.admin / host.DATA / ".admin-workspace").write_text("state=ready\n")
        elif stage == "secure":
            host.HARDENED.write_text("managed_by=solo-vps\nssh_hardening=verified\n")
            host.POLICY.touch()
        elif stage == "platform":
            record = json.loads(self.path.read_text())
            with patch.object(Path, "read_text", return_value="0::/system.slice/unrelated.service"):
                self.assertFalse(setup.current_install_scope(self.path, self.uid))
            with patch.object(Path, "read_text", return_value="0::/system.slice/" + record["scope_id"]), \
                    patch.object(os.path, "lexists", return_value=False):
                self.assertTrue(setup.current_install_scope(self.path, self.uid))
            self.coolify.mkdir(parents=True)
            (self.coolify / ".solo-vps-install-configured").touch()
            (self.coolify / ".solo-vps-managed").write_text(
                f"managed_by=solo-vps\ncoolify_version={self.identity()['coolify']}\nlocalhost_user=ops\n")
        return SimpleNamespace(returncode=0)

    def command(self, answers=(), *args, tty=True):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch.object(output, "isatty", return_value=tty), \
                patch.dict(os.environ, {"SUDO_USER": self.caller}), patch("builtins.input", side_effect=answers):
            result = cli.main(["setup", *args])
        text = output.getvalue()
        self.assertNotIn("SECRET", text)
        self.assertNotIn(key(b"h"), text)
        self.assertNotIn("Traceback", text)
        return result, text

    def query(self):
        calls = list(self.calls)
        rc, text = self.command([], "--json", tty=False)
        self.assertEqual(len(text.splitlines()), 1)
        info = json.loads(text)
        self.assertEqual(rc, info["exit_code"])
        self.assertEqual(info["schema"], "solo-vps.setup.v1")
        self.assertTrue(info["read_only"])
        self.assertNotIn(IP, text)
        self.assertNotIn(DOMAIN, text)
        self.assertEqual(calls, self.calls)
        return info

    def test_failed_base_image_precedes_claim_and_does_not_disclose_units(self):
        with patch.object(host, "check_units", side_effect=host.Stop("FAILED_HOST_UNITS")):
            rc, text = self.command([], "--json", tty=False)
            self.assertEqual(rc, 2)
            self.assertEqual(json.loads(text)["reason_code"], "FAILED_HOST_UNITS")
            self.assertFalse(self.calls)

    def test_bad_logrotate_precedes_the_installation_claim(self):
        with patch.object(host, "check_logrotate", side_effect=host.Stop("CHECK_LOGROTATE")):
            rc, text = self.command([], "--json", tty=False)
            self.assertEqual(rc, 2)
            self.assertEqual(json.loads(text)["reason_code"], "CHECK_LOGROTATE")
            self.assertFalse(self.calls)

    def root_done(self):
        rc, text = self.command(INPUTS + PROOFS)
        self.assertEqual(rc, 0, text)
        self.assertIn(wizard.CONTINUE, text)
        self.assertIn("ControlPath=none", text)
        self.assertIn("127.0.0.1:18000:127.0.0.1:8000", text)
        self.assertEqual(self.calls, ["setup", "apply", "secure"])
        self.assertEqual(self.query()["next_action"], "RECONNECT_AS_ADMIN")
        self.caller = "ops"

    def test_issue_only_reads_preflight_even_in_an_interactive_terminal(self):
        rc, text = self.command([], "--issue")
        self.assertEqual(rc, 0, text)
        self.assertIn("Local draft", text)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.calls, [])
        self.root_done()
        rc, text = self.command([], "--issue")
        self.assertEqual(rc, 0, text)
        self.assertIn("Completed stage `secure`", text)
        self.assertNotIn(IP, text)
        self.assertNotIn(DOMAIN, text)
        self.assertNotIn(str(self.admin), text)
        self.assertEqual(self.calls, ["setup", "apply", "secure"])

    def test_full_route_and_no_second_install(self):
        self.assertEqual(self.query()["next_action"], "COLLECT_INPUTS")
        self.assertFalse(self.state.exists())
        self.root_done()
        cfg = yaml.safe_load((self.admin / host.DATA / "config/config.yml").read_bytes())
        self.assertEqual(cfg["admin"]["human_ssh_public_key"], key(b"h"))
        self.assertEqual(cfg["coolify"]["sentinel_url"], "https://" + DOMAIN)
        self.assertEqual(self.query()["next_action"], "CONFIRM_BROWSER_READY")
        rc, text = self.command(["COOLIFY", "VERIFY"])
        self.assertEqual(rc, 0, text)
        self.assertIn("Dashboard ready", text)
        self.assertIn("Off-site backup", text)
        self.assertNotIn("Review warnings", text)
        self.assertEqual(self.calls[3:], ["verify-ssh", "platform", "verify-coolify", "verify", "audit"])
        self.dash.assert_called_once_with(DOMAIN, IP)
        self.assertEqual(self.query()["next_action"], "OPEN_DASHBOARD")
        self.assertEqual(self.query()["last_verification"]["reason_code"], "OK")
        self.assertEqual(self.command(["VERIFY"])[0], 0)
        self.assertEqual(self.calls[8:], ["verify-ssh", "verify-coolify", "verify", "audit"])
        self.assertEqual(guard.read_state(self.path, self.uid), "empty")
        self.assertEqual(self.path.with_name("setup.json").stat().st_mode & 0o777, 0o600)

    def test_noninteractive_and_decline_never_dispatch(self):
        self.assertIn("INTERACTIVE_REQUIRED", self.command(tty=False)[1])
        self.assertIn("PAUSED", self.command(INPUTS[:-1] + [""])[1])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.state.exists())

    def test_legacy_source_and_existing_host_are_preserved(self):
        self.coolify.mkdir(parents=True)
        self.assertEqual(self.query()["reason_code"], "EXISTING_PLATFORM")
        self.coolify.rmdir()
        self.data.mkdir(parents=True)
        self.assertEqual(self.query()["reason_code"], "EXISTING_STATE")
        self.assertFalse(self.state.exists())

    def test_existing_docker_stops_setup_before_dispatch(self):
        for marker in DOCKER_PATHS:
            with self.subTest(marker=marker):
                path = self.base / marker.relative_to("/")
                path.parent.mkdir(parents=True, exist_ok=True)
                if marker.name == "docker" and marker.parent in (Path("/var/lib"), Path("/etc")):
                    path.mkdir()
                else:
                    path.touch()
                self.assertEqual(self.query()["reason_code"], "EXISTING_STATE")
                rc, text = self.command(INPUTS)
                self.assertEqual(rc, 2)
                self.assertIn("EXISTING_STATE", text)
                self.assertEqual(self.calls, [])
                self.assertFalse(self.state.exists())
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink()
        self.assertEqual(self.query()["next_action"], "COLLECT_INPUTS")

    def test_both_proofs_are_fresh_and_required(self):
        self.version = "24.04"
        self.assertIn("PAUSED", self.command(INPUTS + ["RECOVERY", ""])[1])
        self.assertEqual(self.query()["next_action"], "PROVE_WORKSTATION_LOGIN")
        self.assertIn("PAUSED", self.command(["SECURE"])[1])
        self.assertEqual(self.calls, ["setup", "apply"])
        self.assertEqual(self.command(PROOFS)[0], 0)
        self.assertEqual(self.calls, ["setup", "apply", "secure"])

    def test_failed_mutation_stays_reserved_even_if_ssh_lost(self):
        self.fail = "apply"
        self.assertIn("REVIEW_OPERATION", self.command(INPUTS)[1])
        before = self.path.read_bytes()
        self.assertEqual(self.query()["reason_code"], "REVIEW_OPERATION")
        self.assertIn("REVIEW_OPERATION", self.command()[1])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.calls, ["setup", "apply"])

    def test_controller_capacity_race_leaves_retryable_empty_slot(self):
        with patch.object(host, "check_capacity", side_effect=[None, host.Stop("DISK")]):
            self.assertIn("DISK", self.command(INPUTS)[1])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.query()["next_action"], "COLLECT_INPUTS")
        self.root_done()

    def test_capacity_rechecked_after_tool_install(self):
        with patch.object(host, "check_capacity", side_effect=[None, None, host.Stop("DISK")]):
            self.assertIn("DISK", self.command(INPUTS)[1])
        self.assertEqual(self.calls, ["setup"])
        self.assertEqual(self.query()["completed"], "setup")
        self.assertEqual(self.command(["INSTALL", *PROOFS])[0], 0)
        self.assertEqual(self.calls, ["setup", "apply", "secure"])

    def test_interrupted_platform_is_not_a_prompt_pause(self):
        self.root_done()
        self.interrupt = "platform"
        rc, text = self.command(["COOLIFY"])
        self.assertEqual(rc, 2)
        self.assertIn("REVIEW_OPERATION", text)
        self.assertNotIn("PAUSED", text)
        self.assertIn("systemctl status solo-vps-setup-", text)
        info = self.query()
        self.assertEqual(info["pending_phase"], "platform")
        self.assertEqual(info["completed"], "secure")
        self.assertNotIn("scope_id", info)
        self.assertEqual(self.command([])[0], 2)
        self.assertEqual(self.calls.count("platform"), 1)

    def test_source_and_handoff_must_match(self):
        self.root_done()
        path = self.admin / "solo-vps/Makefile"
        original = path.read_bytes()
        path.write_bytes(b"changed")
        self.assertEqual(self.query()["reason_code"], "SOURCE_CHANGED")
        path.write_bytes(original)
        (self.admin / host.DATA / "config/hosts.yml").write_text("SECRET")
        self.assertEqual(self.query()["reason_code"], "STATE_CHANGED")

    def test_existing_guard_prevents_any_writer(self):
        self.path.parent.mkdir(mode=0o700, parents=True)
        self.path.write_text("SECRET")
        self.assertEqual(self.query()["reason_code"], "REVIEW_OPERATION")
        self.assertEqual(self.path.read_text(), "SECRET")

    def test_changed_journal_schema_and_injected_result_are_never_published(self):
        self.root_done()
        record = self.path.with_name("setup.json")
        state = json.loads(record.read_bytes())
        for change in ({"schema_version": 2}, {"verification": {"reason_code": "SECRET"}}):
            record.write_text(json.dumps({**state, **change}))
            before = record.read_bytes()
            self.assertEqual(self.query()["reason_code"], "REVIEW_OPERATION")
            self.assertEqual(record.read_bytes(), before)

    def test_first_proxy_handoff_keeps_interrupted_reservation(self):
        self.root_done()
        self.command(["COOLIFY", ""])
        previous = self.fence.inspect()
        self.assertEqual(previous["completed"], "platform")
        with self.fence.dashboard_change(previous) as unit:
            with self.assertRaises(guard.GuardBusy):
                self.fence.proxy_session()
            with patch.object(Path, "read_text", return_value="0::/system.slice/" + unit):
                self.assertEqual(self.fence.proxy_session(), previous["session"])
        self.assertEqual(self.fence.inspect(), previous)
        with self.assertRaises(KeyboardInterrupt):
            with self.fence.dashboard_change(previous):
                raise KeyboardInterrupt()
        self.assertTrue(self.path.exists())
        with self.assertRaises(setup.PendingInstall) as lost:
            self.fence.inspect()
        self.assertEqual(lost.exception.stage, "proxy")
        with self.assertRaises(guard.GuardBusy):
            with self.fence.dashboard_change(previous):
                self.fail("must not replay a lost proxy receipt")

    def test_verification_changes_only_history_and_records_a_later_failure(self):
        self.root_done()
        self.assertEqual(self.command(["COOLIFY", "VERIFY"])[0], 0)
        self.fail = "audit"
        self.assertEqual(self.command(["VERIFY"])[0], 2)
        record = self.path.with_name("setup.json")
        before = record.read_bytes()
        report = self.query()
        self.assertEqual(report["completed"], "platform")
        self.assertEqual(report["last_verification"]["reason_code"], "CHECK_AUDIT")
        self.assertEqual(before, record.read_bytes())
        self.assertEqual(self.calls.count("platform"), 1)

    def test_browser_pause_dns_delay_and_retries_never_reinstall(self):
        self.root_done()
        self.assertIn("PAUSED", self.command([""])[1])
        self.assertNotIn("platform", self.calls)
        self.assertIn("PAUSED", self.command(["COOLIFY", ""])[1])
        self.assertEqual(self.query()["next_action"], "VERIFY_DASHBOARD")
        self.dash.side_effect = host.Stop("DNS_PENDING")
        self.assertIn("DNS_PENDING", self.command(["VERIFY"])[1])
        self.assertEqual(self.query()["last_verification"]["reason_code"], "DNS_PENDING")
        self.dash.side_effect = None
        for target in ("verify-ssh", "verify-coolify", "verify", "audit"):
            self.fail = target
            rc, text = self.command(["VERIFY"])
            self.assertEqual(rc, 2, text)
            self.assertNotIn("Dashboard ready", text)
            self.assertEqual(self.calls[-1], target)
            self.assertEqual(self.query()["next_action"], "RETRY_VERIFICATION")
        self.fail = None
        self.assertEqual(self.command(["VERIFY"])[0], 0)
        self.assertEqual(self.calls.count("platform"), 1)

    def test_changed_admin_or_pending_platform_cannot_proceed(self):
        self.root_done()
        self.caller = "unrelated"
        self.assertEqual(self.query()["reason_code"], "WRONG_ACCOUNT")
        self.caller = "ops"
        self.coolify.mkdir(parents=True)
        self.assertEqual(self.query()["reason_code"], "EXISTING_PLATFORM")
        self.assertNotIn("platform", self.calls)


class InputTests(unittest.TestCase):
    def test_rotation_probe_uses_debug_only_and_suppresses_private_paths(self):
        with patch.object(host, "present", return_value=False) as exists, patch.object(host.subprocess, "run") as run:
            host.check_logrotate()
            run.assert_not_called()
            exists.return_value = True
            run.return_value.returncode = 0
            host.check_logrotate()
            run.assert_called_once_with(
                ["/usr/sbin/logrotate", "--debug", "--state", "/dev/null", "/etc/logrotate.conf"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            run.return_value.returncode = 1
            for failure in (None, OSError("private"), subprocess.TimeoutExpired("probe", 30)):
                run.side_effect = failure
                with self.assertRaisesRegex(host.Stop, "^CHECK_LOGROTATE$"):
                    host.check_logrotate()

    def test_failed_unit_list_must_be_readable_and_empty(self):
        with patch.object(host.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b""
            host.check_units()
            self.assertIn("--failed", run.call_args.args[0])
            run.return_value.stdout = b"private-name.service failed"
            with self.assertRaisesRegex(host.Stop, "^FAILED_HOST_UNITS$"):
                host.check_units()
            run.return_value.stdout = b""
            run.return_value.returncode = 1
            with self.assertRaisesRegex(host.Stop, "PREREQUISITES"):
                host.check_units()
            run.side_effect = OSError()
            with self.assertRaisesRegex(host.Stop, "PREREQUISITES"):
                host.check_units()

    def test_issue_before_pyyaml_is_installed(self):
        run = subprocess.run(["/usr/bin/python3", "-I", "-S", str(ROOT / "bin/solo-vps"), "setup", "--issue"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 2)
        self.assertIn("PREREQUISITES", run.stdout)
        self.assertEqual(run.stderr, "")

    def test_reject_unsupported_platform_before_guard(self):
        with patch.object(host, "SOURCE", ROOT), patch.object(os, "geteuid", return_value=0), \
                patch.object(host.platform, "freedesktop_os_release", return_value={
                    "ID": "ubuntu", "VERSION_ID": "22.04", "VERSION_CODENAME": "jammy",
                }):
            with self.assertRaisesRegex(host.Stop, "UNSUPPORTED_HOST"):
                host.SetupHost(ROOT, None).inspect()

    def test_reject_mixed_debian_architecture_before_first_claim(self):
        release = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
        with patch.object(host, "SOURCE", ROOT), patch.object(os, "geteuid", return_value=0), \
                patch.object(host.platform, "freedesktop_os_release", return_value=release), \
                patch.object(host.platform, "machine", return_value="x86_64"), \
                patch.object(host.setup_guard, "debian_amd64", return_value=False):
            with self.assertRaisesRegex(host.Stop, "UNSUPPORTED_HOST"):
                host.SetupHost(ROOT, None).inspect()

    def test_https_only_succeeds_with_the_health_response(self):
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (IP, 443))]
        with patch.object(socket, "getaddrinfo", return_value=addresses), \
                patch.object(socket, "create_connection"), patch.object(ssl, "create_default_context") as context, \
                patch.object(host.http.client, "HTTPResponse") as response:
            channel = context.return_value.wrap_socket.return_value.__enter__.return_value
            reply = response.return_value.__enter__.return_value
            reply.status = 302
            with self.assertRaisesRegex(host.Stop, "HTTPS_PENDING"):
                host.check_dashboard(DOMAIN, IP)
            reply.status = 200
            host.check_dashboard(DOMAIN, IP)
            self.assertIn(b"GET /api/health HTTP/1.1", channel.sendall.call_args.args[0])

    def test_only_global_v4_can_be_offered(self):
        addresses = map(ipaddress.ip_address, [
            "127.0.0.1", "10.0.0.1", "100.64.0.1", "224.0.0.1", "::1", "192.0.2.1"
        ])
        with patch.object(host, "local_addresses", return_value=set(addresses)):
            self.assertEqual(host.usable_addresses(), [])

    def test_dashboard_requires_exact_dns_and_matching_certificate(self):
        def answer(address):
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 443))]
        with patch.object(socket, "getaddrinfo", return_value=answer(IP) + answer("10.0.0.1")) as lookup, \
                patch.object(socket, "create_connection") as connect, patch.object(ssl, "create_default_context") as ctx:
            with self.assertRaisesRegex(host.Stop, "DNS_PENDING"):
                host.check_dashboard(DOMAIN, IP)
            connect.assert_not_called()
            lookup.return_value = answer(IP)
            ctx.return_value.wrap_socket.side_effect = ssl.SSLCertVerificationError()
            with self.assertRaisesRegex(host.Stop, "HTTPS_PENDING"):
                host.check_dashboard(DOMAIN, IP)
            self.assertEqual(ctx.return_value.wrap_socket.call_args.kwargs["server_hostname"], DOMAIN)
            connect.assert_called_once_with((IP, 443), timeout=10)

    def test_untrusted_input(self):
        for name in ("localhost", "https://domain.example", "*.domain.test", "x.test/other", "a.b:443",
                     "1.2.3.4", "a.{{bad}}", "me@a.b", "a.\n"):
            self.assertFalse(host.valid_domain(name))
        for line in ("PRIVATE KEY", key(b"a") + "\n" + key(b"b"), "ssh-ed25519 " + "a"*68):
            with self.assertRaisesRegex(host.Stop, "PUBLIC_KEY"):
                host.public_key(line)
        self.assertFalse(host.new_admin("root"))
        self.assertFalse(host.new_admin("bad;cmd"))

    def test_capacity_checks(self):
        with patch.object(os, "cpu_count", return_value=1), \
                patch.object(Path, "read_text", return_value="MemTotal: 4096000 kB"), \
                patch.object(shutil, "disk_usage", return_value=SimpleNamespace(free=1024)):
            with self.assertRaisesRegex(host.Stop, "CAPACITY"):
                host.check_capacity()
            with patch.object(os, "cpu_count", return_value=2):
                with self.assertRaisesRegex(host.Stop, "DISK"):
                    host.check_capacity()
