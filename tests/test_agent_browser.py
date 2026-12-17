"""Opt-in Chromium smoke test. Only the local fixture receives synthetic inputs."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import threading
import unittest
from urllib.parse import parse_qs

from tests.test_agent_setup import config, example, install, onboarding

SERVER = "/server/fixture"


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path in ("/register", "/login"):
            action = "/outside" if self.server.invalid else self.path
            html = f'<form method="POST" action="{action}">'
            if self.path == "/register":
                html += '<input name="name"><input type="password" name="password_confirmation">'
            html += '<input name="email"><input type="password" name="password"><button type="submit">Go</button></form>'
        elif self.path == "/onboarding":
            html = '<button wire:click="skipBoarding" onclick="location.href=\'/\'">Skip Setup</button>'
        elif self.path in ("/settings", SERVER + "/sentinel"):
            setting = "fqdn" if self.path == "/settings" else "sentinelCustomUrl"
            html = f"""<input id="{setting}-one" oninput="bar.className='is-dirty'">
            <div id="bar"><button onclick="localStorage.setItem('{setting}', field.value);bar.className=''">
            Save changes</button></div><script>
            const field = document.querySelector('input');
            field.value = localStorage.getItem('{setting}') || '';
            </script><div>In sync</div>"""
        else:
            html = f'<a href="{SERVER}">solo-vps-01</a>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_POST(self):
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.server.actions.append((self.path, sorted(data)))
        self.send_response(307 if self.path == "/redirect" else 303)
        target = "/onboarding" if self.path == "/register" else "/"
        self.send_header("Location", "/outside" if self.path == "/redirect" else target)
        self.end_headers()


@unittest.skipUnless(importlib.util.find_spec("playwright"), "optional Playwright environment")
class BrowserTests(unittest.TestCase):
    def test_owner_forms_settings_and_sentinel(self):
        cfg = {**example(), "DASHBOARD_DOMAIN": "panel.invalid", "VPS_IP": "127.0.0.1"}
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            server.actions, server.invalid = [], False
            threading.Thread(target=server.serve_forever, daemon=True).start()
            # The hostname has no public DNS. POST must use Chromium's host pin too.
            origin = "http://panel.invalid:" + str(server.server_port)
            url = "https://" + cfg["DASHBOARD_DOMAIN"]
            try:
                with install.browser_session(cfg) as browser:
                    with onboarding.private_page(browser, origin) as page:
                        onboarding.sign_in(page, origin, cfg, register=True)
                        self.assertEqual(onboarding.dashboard_server(page, origin), SERVER)
                        onboarding.visit(page, origin, "/settings")
                        onboarding.save_url(page, "fqdn", url, {""})
                        with self.assertRaisesRegex(config.Stop, "EXISTING_URL"):
                            onboarding.save_url(page, "fqdn", "https://other.example.org", {""})
                    with onboarding.private_page(browser, origin) as page:
                        onboarding.sign_in(page, origin, cfg)
                        onboarding.sentinel(page, origin, SERVER, url)
                        self.assertTrue(page.evaluate("""async () => {
                            try { await fetch('/redirect', {method: 'POST', body: 'test=fixture'}); }
                            catch { return true; }
                            return false;
                        }"""))
                        server.invalid = True
                        with self.assertRaisesRegex(config.Stop, "OWNER_FORM"):
                            onboarding.sign_in(page, origin, cfg)
                self.assertEqual(server.actions, [
                    ("/register", ["email", "name", "password", "password_confirmation"]),
                    ("/login", ["email", "password"]), ("/redirect", ["test"])
                ])
            finally:
                server.shutdown()
