"""No credentials, DNS, network, real SSH or provider accounts."""
import importlib.util
import os
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import demo as d
import inspect_topology as cli
import providers as p
import transport as t


def discover(profile=None, probe=d.probe, cf=d.cloud, store=d.storage, now=d.NOW):
    return cli.discover(profile or d.profile(), probe, cf, store, now)


class Discovery(unittest.TestCase):
    def setUp(self):
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("external connection"))
            mock = guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(mock.assert_not_called)

    def test_demo(self):
        a = cli.run(["--demo"])
        self.assertEqual(a, cli.run(["--demo"]))
        raw, code = a
        self.assertEqual(code, 0)
        self.assertLess(len(raw), 1024)
        result = json.loads(raw)
        self.assertEqual(result["cf"]["records"], 2)
        self.assertEqual(result["s3"]["objects"], 2)
        self.assertEqual(result["s3"]["restore"], "UNKNOWN")
        self.assertEqual(result["hosts"]["nodes"], 2)
        self.assertTrue(result["simulation"])
        for needle in ("unused", "192.0.", "demo-backup", "example.org", d.TUNNEL):
            self.assertNotIn(needle, raw)

    def test_no_implicit_network(self):
        with patch.object(t, "ssh") as ssh, patch.object(t, "https") as request:
            for args in ([], ["--apply"], ["--demo", "--read-only"], ["--read-only", "relative"]):
                self.assertEqual(cli.run(args)[1], 2)
            ssh.assert_not_called()
            request.assert_not_called()

    def test_single(self):
        profile = d.profile()
        profile["nodes"].pop("edge")
        profile.update(mode="single", routes=[], cf=None, s3=None)
        result = discover(profile)
        self.assertEqual(result["outcome"], "SUCCESS")
        for group in ("cf", "s3"):
            self.assertEqual(result[group]["state"], "SKIPPED")

    def test_host_checks(self):
        for change, reason in [({"machine": "unknown"}, "IDENTITY_CHANGED"),
                               ({"bound": [8000]}, "MANAGEMENT_BIND"),
                               ({"docker": True}, "DOCKER_ROLE"),
                               ({"release": "future"}, "VERSION_UNKNOWN")]:
            result = discover(probe=lambda n: dict(d.probe(n), **change))
            self.assertEqual(result["hosts"]["reason"], reason)
            self.assertEqual(result["reason"], "PARTIAL")
            self.assertEqual(result["s3"]["state"], "OBSERVED")

    def test_entry(self):
        profile = d.profile()
        profile["routes"][0]["address"] = profile["nodes"]["one"]["ip"]
        with self.assertRaisesRegex(t.Stop, "ENTRY_MISMATCH"):
            discover(profile)

    def test_cf_pages(self):
        for key, value in (("page", 1), ("count", 2), ("total_count", 4), ("total_pages", 1)):
            def missing(path, token):
                response = d.cloud(path, token)
                if "?page=2" in path:
                    response["result_info"][key] = value
                return response
            self.assertEqual(discover(cf=missing)["cf"]["reason"], "CF_PARTIAL")

    def test_dual_stack_requires_exact_pair_and_policy(self):
        profile = d.profile()
        ipv6 = "2001:db8::4"
        profile["nodes"]["edge"]["web_ips"] = [ipv6]
        profile["routes"][0]["address6"] = ipv6

        def pair(**changes):
            def cloud(path, token):
                response = d.cloud(path, token)
                if "result_info" in response:
                    response["result_info"]["total_count"] = 3
                    if "page=1&" in path:
                        second = dict(response["result"][0], id="3", type="AAAA", content=ipv6)
                        second.update(changes)
                        response["result"].insert(0, second)
                        response["result_info"]["count"] = 2
                return response
            return cloud

        self.assertEqual(discover(profile, cf=pair())["outcome"], "SUCCESS")
        self.assertEqual(discover(profile)["cf"]["reason"], "DNS_CONFLICT")
        self.assertEqual(discover(cf=pair())["cf"]["reason"], "DNS_CONFLICT")
        for wrong in (dict(content="2001:db8::5"), dict(type="A", content=d.ADDRESS), dict(type="CNAME")):
            self.assertEqual(discover(profile, cf=pair(**wrong))["cf"]["reason"], "DNS_CONFLICT")
        self.assertEqual(discover(profile, cf=pair(proxied=True))["cf"]["reason"], "PROXY_CONFLICT")

    def test_web_alias_ownership(self):
        for ips in ([], [d.ADDRESS], ["192.0.2.2"], ["2001:db8::1"] * 2, ["fe80::1%lo"]):
            profile = d.profile()
            profile["nodes"]["edge"]["web_ips"] = ips
            with self.assertRaises(t.Stop):
                p.validate(profile)

    def test_exact_https_loopback(self):
        profile = d.profile()
        route = profile["routes"][1]
        route["origin"] = "https://127.0.0.1:9446"
        p.validate(profile)
        self.assertEqual(discover(profile)["cf"]["reason"], "ORIGIN_CONFLICT")
        for origin in ("http://127.0.0.1:9446", "https://127.0.0.1:65536", "https://localhost:443",
                       "https://127.0.0.1:443/", "https://127.0.0.1:22", "https://127.0.0.1:0443"):
            route["origin"] = origin
            with self.assertRaises(t.Stop):
                p.validate(profile)

    def test_cf_route(self):
        for value, reason in [
                (dict(id="1"), "CF_PARTIAL"), (dict(proxied=False), "PROXY_CONFLICT"),
                (dict(content="wrong"), "TUNNEL_CONFLICT"),
                (dict(type="TXT", name="test.demo.example.org"), "DNS_OVERLAP"),
                (dict(type="NS", name="demo.example.org"), "DNS_DELEGATED")]:
            def tampered(path, token):
                response = d.cloud(path, token)
                if "?page=2" in path:
                    response["result"][0].update(value)
                return response
            self.assertEqual(discover(cf=tampered)["cf"]["reason"], reason)

    def test_tunnel(self):
        for issue, reason in [("extra", "CONNECTOR_UNKNOWN"), ("early", "TUNNEL_SHADOWED"),
                              ("disable_tls", "ORIGIN_CONFLICT"), ("path", "ORIGIN_CONFLICT"),
                              ("acme_host", "ORIGIN_CONFLICT"), ("missing", "ORIGIN_CONFLICT")]:
            def wrong(path, token):
                response = d.cloud(path, token)
                if path.endswith(d.TUNNEL) and issue == "extra":
                    response["result"]["connections"].append({"client_id": "different"})
                if path.endswith("configurations"):
                    rules = response["result"]["config"]["ingress"]
                    if issue == "early":
                        rules.reverse()
                    if issue == "disable_tls":
                        rules[1]["originRequest"]["noTLSVerify"] = True
                    if issue == "path":
                        rules[0]["path"] = "^/.*"
                    if issue == "acme_host":
                        rules[0]["service"] = "http://localhost:1234"
                    if issue == "missing":
                        rules.pop(0)
                return response
            self.assertEqual(discover(cf=wrong)["cf"]["reason"], reason)

    def test_s3(self):
        self.assertEqual(p.objects(d.profile()["s3"], d.storage, d.NOW)["latest_object"], "RECENT")
        for before, after in [(b"panel/snapshots/new", b"panel/snapshots/old"), (b"panel/snapshots/new", b"other/new"),
                              (b">next<", b">bad<"), (b"KeyCount>1", b"KeyCount>0")]:
            def partial(*args, **kwargs):
                raw, head = d.storage(*args, **kwargs)
                if b"panel/snapshots/new" in raw:
                    raw = raw.replace(before, after)
                return raw, head
            self.assertEqual(discover(store=partial)["s3"]["reason"], "S3_PARTIAL")
        self.assertEqual(discover(now=d.NOW + 4000)["s3"]["state"], "STALE")
        self.assertEqual(discover(now=d.NOW - 4000)["s3"]["reason"], "CLOCK_UNKNOWN")

    def test_tunnel_without_exception(self):
        doc = d.profile()
        doc["routes"][1].pop("acme")
        self.assertEqual(discover(doc)["cf"]["reason"], "ORIGIN_CONFLICT")

        def standard(path, token):
            result = d.cloud(path, token)
            if path.endswith("configurations"):
                result["result"]["config"]["ingress"].pop(0)
            return result
        self.assertEqual(discover(doc, cf=standard)["cf"]["state"], "OBSERVED")

    def test_pagination_budget(self):
        with patch.object(p, "PAGES", 1):
            result = discover()
        self.assertEqual(result["cf"]["reason"], "CF_PARTIAL")
        self.assertEqual(result["s3"]["reason"], "S3_LIMIT")
        self.assertEqual(result["s3"]["restore"], "UNKNOWN")

    def test_no_inferred_restore(self):
        def empty(profile, method, key="", params=None):
            raw, headers = d.storage(profile, method, key, params)
            return raw.replace(b"<Size>10", b"<Size>0"), headers
        self.assertEqual(discover(store=empty)["s3"]["reason"], "S3_EMPTY")
        self.assertEqual(discover(now=d.NOW + 4000)["s3"]["restore"], "UNKNOWN")

    def test_partial_ssh(self):
        for err in (TimeoutError(), ValueError("PRIVATE"), t.Stop("SSH_UNKNOWN")):
            value = discover(probe=Mock(side_effect=err))
            self.assertEqual(value["hosts"]["state"], "UNKNOWN")
            self.assertNotIn("PRIVATE", json.dumps(value))
            self.assertEqual(value["cf"]["state"], "OBSERVED")

    def test_host_limits(self):
        profile = d.profile()
        profile["nodes"]["one"]["machine"] = profile["nodes"]["edge"]["machine"]
        with self.assertRaisesRegex(t.Stop, "ROLE_CONFLICT"):
            discover(profile)
        profile = d.profile()
        profile["nodes"]["one"]["role"] = "prod"
        with self.assertRaisesRegex(t.Stop, "ROLE_CONFLICT"):
            discover(profile)

    def test_head_changed(self):
        def replaced(*args, **kwargs):
            raw, head = d.storage(*args, **kwargs)
            if head:
                head.replace_header("ETag", "different")
            return raw, head
        self.assertEqual(discover(store=replaced)["s3"]["reason"], "S3_CHANGED")

    def test_quota_and_errors(self):
        for exc, reason in [(t.RateLimited(30), "RATE_LIMIT"), (t.Stop("QUOTA"), "QUOTA"),
                            (TimeoutError(), "TIMEOUT"), (RuntimeError("PRIVATE"), "S3_UNAVAILABLE")]:
            store = Mock(side_effect=exc)
            result = discover(store=store)
            self.assertEqual(result["outcome"], "BLOCKED")
            self.assertEqual(result["cf"]["state"], "OBSERVED")
            self.assertEqual(result["s3"]["reason"], reason)
            self.assertNotIn("PRIVATE", json.dumps(result))
            self.assertEqual(store.call_count, 1)
            if reason in ("QUOTA", "RATE_LIMIT"):
                self.assertEqual(result["next"], "WAIT_FOR_QUOTA")

    def test_transport(self):
        for status, body, reason in [(403, b"denied", "PERMISSION_DENIED"),
                                     (403, b"transaction_cap_exceeded", "QUOTA"),
                                     (429, b"", "RATE_LIMIT"), (307, b"", "REDIRECT"),
                                     (200, b'{"success":false}', "CF_PARTIAL")]:
            with patch.object(t.http.client, "HTTPSConnection") as connect:
                con = connect.return_value
                reply = con.getresponse.return_value
                reply.status = status
                reply.read.return_value = body
                reply.getheader.return_value = "42"
                with self.assertRaisesRegex(t.Stop, reason):
                    t.cf_get("/zones/demo", "unused")
                self.assertEqual(con.request.call_count, 1)
                self.assertEqual(con.request.call_args.args[0], "GET")
                con.close.assert_called_once()

    def test_quota_on_head(self):
        with patch.object(t.http.client, "HTTPSConnection") as connect:
            con = connect.return_value
            reply = con.getresponse.return_value
            reply.status = 403
            reply.read.return_value = b""
            with self.assertRaisesRegex(t.Stop, "PERMISSION_DENIED"):
                t.https("objects.example.org", "HEAD", "/key", {})
            self.assertEqual(con.request.call_count, 1)
            for method in ("PUT", "PATCH", "POST", "DELETE"):
                with self.assertRaises(t.Stop):
                    t.https("objects.example.org", method, "/key", {})
            self.assertEqual(con.request.call_count, 1)

    @unittest.skipUnless(importlib.util.find_spec("botocore"),
                         "SDK_REQUIRED: use the venv from discovery/requirements.txt for full coverage")
    def test_sdk_signer_without_credentials_or_network(self):
        calls = []

        def request(host, method, path, headers):
            self.assertEqual(host, "objects.example.org")
            self.assertTrue(headers["Authorization"].startswith("AWS4-HMAC-SHA256 "))
            calls.append((method, path))
            return d.storage({}, method, key="panel/snapshots/new",
                             params={"continuation-token": "next"} if "continuation-token" in path else {})
        with patch.object(t, "https", request):
            self.assertEqual(discover(store=t.s3_request)["s3"]["state"], "OBSERVED")
        self.assertEqual([c[0] for c in calls], ["GET", "GET", "HEAD"])
        self.assertIn("prefix=panel%2F", calls[0][1])
        self.assertIn("continuation-token=next", calls[1][1])
        self.assertEqual(calls[-1][1], "/demo-backup/panel/snapshots/new")

    def test_sdk_missing(self):
        with patch.dict(sys.modules, {"botocore.auth": None}):
            result = discover(store=t.s3_request)
        self.assertEqual(result["s3"]["reason"], "SDK_REQUIRED")
        self.assertEqual(result["outcome"], "BLOCKED")

    def test_stalled_and_oversized_ssh(self):
        child = Mock()
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as child.stdout, os.fdopen(writer, "wb", buffering=0) as output:
            with self.assertRaises(TimeoutError):
                t.read_probe(child, 0.02)
            output.write(b"x"*4097)
            with self.assertRaisesRegex(t.Stop, "SSH_UNKNOWN"):
                t.read_probe(child, 1)

    def test_ssh_transport(self):
        node = d.profile()["nodes"]["one"]
        compile(t.PROBE, "inventory", "exec")
        with patch.object(t, "private") as private, patch.object(t.subprocess, "Popen") as popen:
            key = Path("/trusted/key")
            pin = Mock()
            pin.__str__ = lambda _: "/trusted/pins"
            pin.read_text.return_value = node["ip"] + " ssh-ed25519 AAAA"
            private.side_effect = [key, pin]
            child = popen.return_value.__enter__.return_value
            reader, writer = os.pipe()
            child.stdout = os.fdopen(reader, "rb")
            self.addCleanup(child.stdout.close)
            with os.fdopen(writer, "wb") as output:
                output.write(json.dumps(d.probe(node)).encode())
            child.wait.return_value = 0
            self.assertEqual(t.ssh(node), d.probe(node))
            argv = popen.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=yes", argv)
            self.assertIn("ClearAllForwardings=yes", argv)
            self.assertEqual(argv[-1], "/usr/bin/python3 -IB -")
            self.assertNotIn("sudo", argv)
            child.stdin.write.assert_called_once_with(t.PROBE.encode())

    def test_cli_read_only(self):
        profile = Mock()
        profile.read_bytes.return_value = json.dumps(d.profile()).encode()
        with patch.object(t, "private", return_value=profile), patch.object(t, "ssh", d.probe), \
                patch.object(t, "cf_get", d.cloud), patch.object(t, "s3_request", d.storage), \
                patch.object(cli.time, "time", return_value=d.NOW):
            raw, code = cli.run(["--read-only", "/private"])
            self.assertEqual(code, 0)
            self.assertNotIn("simulation", raw)
            self.assertEqual(json.loads(raw)["mutation"], "NONE")


if __name__ == "__main__":
    unittest.main()
