"""Local tests for the optional workstation skill and its setup handoff."""

import base64
from contextlib import nullcontext, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import setup_agent as bridge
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
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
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
        url = f"{transport.UPSTREAM.removesuffix('.git')}/releases/download/{tag}/{SKILL.name}.zip"
        editions = {".ru.md": "README.md", ".md": "README.en.md", ".zh.md": "README.zh-CN.md"}
        for suffix, readme in editions.items():
            with self.subTest(language=suffix):
                self.assertIn(f"]({url})", (root / readme).read_text())
                guide = (root / "docs" / f"agents{suffix}").read_text()
                self.assertIn(f"]({url})", guide)
                self.assertIn(f"]({url}.sha256)", guide)

    def test_stable_release_required(self):
        tag = transport.TAG
        release = dict(tag_name=tag, published_at="published", draft=False, prerelease=False,
                       html_url=transport.UPSTREAM[:-4] + "/releases/tag/" + tag)
        with patch.object(transport, "HTTPSConnection") as client, patch.object(transport, "run") as run:
            result = client.return_value.getresponse.return_value
            result.status = 200
            for change in (dict(draft=True), dict(prerelease=True), dict(tag_name="v0.0.0"), dict(html_url="")):
                result.read.return_value = json.dumps({**release, **change})
                with self.assertRaises(config.Stop):
                    transport.release_commit()
            run.assert_not_called()
            result.read.return_value = json.dumps(release)
            run.return_value = ("a"*40 + " refs/tags/" + tag + "^{}").encode()
            self.assertEqual(transport.release_commit(), "a"*40)

    def test_password_uses_ephemeral_fd(self):
        secret = self.cfg["VPS_PASSWORD"]
        with transport.password_pipe(secret) as (fds, argv):
            self.assertEqual(argv, ["sshpass", "-d", str(fds[0])])
            self.assertEqual(os.read(fds[0], 1024), secret.encode() + b"\n")
        with self.assertRaises(OSError):
            os.fstat(fds[0])


class FlowTests(unittest.TestCase):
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
            conn.prove_admin.side_effect = prove
            return nullcontext(conn)
        def ui(browser, cfg, fresh, restart, announce):
            seen.append("register" if fresh else "login")
            if fresh:
                restart()
        with (patch.object(install, "connect", side_effect=open_connection),
              patch.object(install, "release_commit", return_value="a"*40), patch.object(install, "host_pin"),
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

    def test_refuse_unrelated_target_or_existing_platform(self):
        host = Mock(caller="root")
        cfg = example()
        req = dict(admin="ops", host=cfg["VPS_IP"], domain=cfg["DASHBOARD_DOMAIN"], commit="a"*40,
                   recovery=True, public_key=key(b"a"), stage="prepare", login_proved=False)
        instance = dict(ubuntu="24.04", machine="machine", commit=req["commit"], coolify="4.7.10")
        with patch.object(bridge, "usable_addresses", return_value=[req["host"]]):
            for identity, state in ((instance, {"existing": True}), ({**instance, "commit": "b"*40}, None),
                                    ({**instance, "ubuntu": "26.04"}, None)):
                host.inspect.return_value = identity, state
                with self.assertRaises(bridge.wizard.Stop):
                    bridge.step(host, req)
            host.run.assert_not_called()
            host.inspect.return_value = instance, None
            with patch.object(bridge, "new_admin", return_value=True):
                self.assertEqual(bridge.step(host, req), "APPLIED")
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
