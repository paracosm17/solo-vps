"""Pure protocol and fail-closed replay tests for the Mini controller."""
import base64
from contextlib import contextmanager
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import mini_model as model
from scripts import operator_mini as op
from scripts.operator_setup import setup_guard


def sample():
    def node(index):
        key = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes([index])*32
        return dict(host="192.0.2." + str(index), port=22, probe_port=443,
                    admin="admin", key="/private/key", address="10.0.0." + str(index),
                    host_key=base64.b64encode(key).decode())
    return dict(schema=1, policy="DEDICATED_ORIGIN_SSH_PANEL_EXTERNAL_RENEWAL",
                   domain="app.example.org", panel="panel.example.org", path="/ready",
                marker="a"*64, interface="wg0", ca="/private/edge", origin_ca="/private/origin",
                prod=node(1), ingress=node(2))


class MiniTests(unittest.TestCase):
    def test_incomplete_standalone_writers_block_both_mini_roles(self):
        from scripts import mini_target as target
        prod = {"setup.json", "setup.log", ".reservation.json.lock"}
        with patch.object(target.os, "listdir") as names, patch.object(target.os.path, "lexists", return_value=False):
            for role, base in (("prod", prod), ("ingress", {".reservation.json.lock"})):
                for existing in (set(), {"reservation.json"}):
                    names.return_value = base | existing
                    target.check_writers(7, role, setup_guard.guard)
                    for foreign in ("ansible-writer.json", ".reservation.json.0123456789abcdef.tmp",
                                    "stable-job.json", "recovered.json"):
                        names.return_value = base | existing | {foreign}
                        with self.subTest(role=role, file=foreign), self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                            target.check_writers(7, role, setup_guard.guard)
            names.return_value = prod
            with self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                target.check_writers(7, "ingress", setup_guard.guard)

    def test_package_journal_requires_a_known_terminal_result(self):
        from scripts import mini_target as target
        from types import SimpleNamespace
        plan = {"component": "debian"}
        job = dict(schema=1, key=model.digest(model.encode(plan) + b"\n"), plan=plan)
        prod = {"setup.json", "setup.log", ".reservation.json.lock"}
        with patch.object(target.os.path, "lexists", return_value=True), \
                patch.object(target.guide, "directory") as directory, \
                patch.object(target.os, "fstat", return_value=SimpleNamespace(st_mode=0o40700)), \
                patch.object(target.os, "listdir", side_effect=lambda fd: prod if fd == 7 else {"package.json"}), \
                patch.object(target, "protected") as contents:
            directory.return_value.__enter__.return_value = 8
            with self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                target.check_writers(None, "ingress", setup_guard.guard)
            for phase, result in (("VERIFIED", "SUCCESS"), ("CANCELLED", "NOT_STARTED")):
                contents.return_value = model.encode(dict(job, state=phase, installer=result)) + b"\n"
                target.check_writers(7, "prod", setup_guard.guard)
            delegated = dict(job, state="VERIFIED", installer="SUCCESS", permission="a"*64)
            contents.side_effect = [model.encode(delegated) + b"\n", FileNotFoundError()]
            with self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                target.check_writers(7, "prod", setup_guard.guard)
            contents.side_effect = None
            for phase, result in (("ARMED", "NOT_STARTED"), ("INSTALLING", "SUCCESS"),
                                  ("VERIFIED", "UNKNOWN"), ("VERIFIED", "FAILED")):
                contents.return_value = model.encode(dict(job, state=phase, installer=result)) + b"\n"
                with self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                    target.check_writers(7, "prod", setup_guard.guard)
            for invalid in (b"{", b'{"a":1,"a":1}', b"{}", b"null",
                            model.encode(dict(job, state="VERIFIED", installer="SUCCESS", key="wrong")) + b"\n"):
                contents.return_value = invalid
                with self.assertRaisesRegex(model.Blocked, "GUARD_CONFLICT"):
                    target.check_writers(7, "prod", setup_guard.guard)

    def test_role_bound_platforms_and_private_spare(self):
        from scripts import mini_target as target, worker_model
        docs = sample()
        self.assertEqual(model.system(model.validate(docs), "prod"), model.NOBLE)
        with self.assertRaises(model.Blocked):
            model.validate(dict(docs, prod=dict(docs["prod"], system=model.NOBLE)))
        docs["schema"] = 2
        docs["prod"]["system"] = "debian-13-amd64"
        docs["ingress"]["system"] = "ubuntu-26.04-amd64"
        docs["standby"] = dict(ingress=dict(docs["ingress"], system=model.NOBLE, address="10.0.0.3",
                                            host="192.0.2.3", host_key=base64.b64encode(
                                                b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + b"z"*32).decode()),
                               origin="10.0.0.4", ca="/private/other", interface="wg2", peer="a"*43 + "=")
        private = model.isolated_profile(model.validate(docs))
        self.assertEqual(model.system(private, "prod"), docs["prod"]["system"])
        self.assertEqual(model.system(private, "ingress"), model.NOBLE)
        for node in ("prod", "ingress", "standby"):
            for value in (None, {}, "debian-13-arm64", "ubuntu-25.10-amd64"):
                changed = copy.deepcopy(docs)
                item = changed[node] if node != "standby" else changed[node]["ingress"]
                item["system"] = value
                with self.assertRaises(model.Blocked):
                    model.validate(changed)
        with patch.dict(target.sys.modules, {"solo_setup": setup_guard}), \
                patch.object(target.platform, "freedesktop_os_release") as probe, \
                patch.object(target.platform, "machine", return_value="x86_64") as kernel, \
                patch.object(setup_guard, "debian_amd64", return_value=True) as arch:
            for system, (family, version, name) in worker_model.SYSTEMS.items():
                api = dict(ID=family, VERSION_ID=version, VERSION_CODENAME=name)
                probe.return_value = api
                for profile, role in [(docs, "prod"), (docs, "ingress"), (private, "ingress"),
                                      (sample(), "prod")]:
                    if model.system(profile, role) == system:
                        self.assertEqual(target.check_system(profile, role), system)
                        for flag, wrong in ((probe, dict(api, VERSION_CODENAME="unknown")),
                                            (arch, False), (kernel, "aarch64")):
                            original = flag.return_value
                            flag.return_value = wrong
                            with self.assertRaisesRegex(model.Blocked, "UNSUPPORTED_OS"):
                                target.check_system(profile, role)
                            flag.return_value = original
                    else:
                        with self.assertRaisesRegex(model.Blocked, "UNSUPPORTED_OS"):
                            target.check_system(profile, role)

    def test_ingress_series_and_dedicated_resolver(self):
        from scripts import mini_target as target
        with patch.object(target, "run") as call:
            for system, series in model.HAPROXY_SERIES.items():
                call.return_value = f"HAProxy version {series}.13-1+deb13u4 2026-12-29"
                target.check_ingress_series(system)
                for wrong in ("3.3.0", "2.9.4", series + ".1bad", series + "x1"):
                    call.return_value = "HAProxy version " + wrong
                    with self.assertRaisesRegex(model.Blocked, "INGRESS_BASE"):
                        target.check_ingress_series(system)
            call.return_value = "215"
            row = 'LISTEN 0 4096 0.0.0.0:5355 0.0.0.0:* users:(("systemd-resolve",pid=215,fd=13))'
            with patch.object(target.os, "readlink", return_value="/usr/lib/systemd/systemd-resolved") as exe:
                self.assertTrue(target.resolver_listener(row))
                for first, last in [("215", "216"), ("5355", "5356"), ("systemd-resolve", "docker-proxy"),
                                    ("fd=13", "fd=13),(other")]:
                    self.assertFalse(target.resolver_listener(row.replace(first, last)))
                exe.return_value = "/opt/systemd-resolve"
                self.assertFalse(target.resolver_listener(row))

    def test_unrelated_direct_application_ports_are_blocked(self):
        from scripts.mini_target import check_bindings

        def binding(ip, port):
            return [{"HostIp": ip, "HostPort": port}]

        def row(name, configured, current=None):
            return "|".join([name, json.dumps(configured), json.dumps(current if current is not None else configured)])

        ports = {"80/tcp": binding("0.0.0.0", "80"), "443/tcp": binding("::", "443")}
        proxy = row("/coolify-proxy", {"80/tcp": binding("", "80"), "443/tcp": binding("", "443")}, ports)
        check_bindings(["LISTEN 0 1 [::1]:8000 *:*", "LISTEN 0 1 127.0.0.53%lo:53 *:*"],
                       [proxy, row("/coolify", {"8080/tcp": binding("127.0.0.1", "8000")}),
                        row("/app", None, {"80/tcp": None})])
        for ip in ("0.0.0.0", "::", "", "192.0.2.1"):
            with self.assertRaisesRegex(model.Blocked, "EXTRA_LISTENER"):
                check_bindings([], [proxy, row("/app", {"80/tcp": binding(ip, "443")})])
        for invalid in ({"80/udp": ports["80/tcp"], "443/tcp": ports["443/tcp"]},
                        {**ports, "443/udp": ports["443/tcp"]},
                        {**ports, "80/tcp": binding("::", "443")},
                        {**ports, "443/tcp": binding("192.0.2.1", "443")},
                        {"443/tcp": ports["443/tcp"]}):
            for config, live in ((invalid, ports), (ports, invalid)):
                with self.assertRaisesRegex(model.Blocked, "EXTRA_LISTENER"):
                    check_bindings([], [row("/coolify-proxy", config, live)])
        for ip in ("*", "[::]", "0.0.0.0", "192.0.2.1"):
            with self.assertRaisesRegex(model.Blocked, "EXTRA_LISTENER"):
                check_bindings(["LISTEN 0 1 " + ip + ":8443 *:*"], [proxy])

    def test_live_bindings_before_protection_and_at_verification(self):
        from scripts import mini_target as target

        data = sample()
        ports = json.dumps({port + "/tcp": [{"HostIp": "::", "HostPort": port}] for port in ("80", "443")})
        proxy = "/coolify-proxy|" + ports + "|" + ports
        invalid = proxy.replace("80/tcp", "80/udp")
        # First sample is clean. A later publication changes without reconnecting.
        samples = ["", "b"*64, proxy, "", "b"*64, invalid, "", "b"*64, invalid]
        with patch.object(target, "run", side_effect=samples), patch.object(target.guide, "publish") as publish:
            target.check_origin_ports(data)
            with self.assertRaisesRegex(model.Blocked, "EXTRA_LISTENER"):
                target.configure(data, "prod", True)
            publish.assert_not_called()
            with patch.object(target, "reconcile_files"), patch.object(target, "unit_status"), \
                    patch.object(target, "rules"), patch.object(target.guide, "inspect", return_value={"role": "prod"}):
                with self.assertRaisesRegex(model.Blocked, "EXTRA_LISTENER"):
                    target.verify(data, "prod")

    def test_closed_profile_and_bound_host(self):
        profile = sample()
        model.validate(profile)
        for path, invalid in [
            ("domain", ["*.example.net", "app.example.org\nbackend fake", "192.0.2.1", "panel.example.org"]),
            ("path", ["//remote", "/app?secret", "/test\r\nHost: another"]),
            ("interface", ["a;b", "\n", "a/b", '"']),
            ("schema", [True, 2, 1.0]),
        ]:
            for value in invalid:
                with self.subTest(path=path, value=value), self.assertRaises(ValueError):
                    model.validate(dict(profile, **{path: value}))
        for field in ("address", "host_key"):
            with self.assertRaises(model.Blocked):
                model.validate(dict(profile, prod=dict(profile["prod"], **{field: profile["ingress"][field]})))
        with self.assertRaises(model.Blocked):
            model.validate(dict(profile, prod=dict(profile["prod"], probe_port=1443)))
        with self.assertRaises(model.Blocked):
            json.loads('{"a": 1,"a": 1}', object_pairs_hook=model.unique)

    def test_scope_and_ports(self):
        for port in sorted(model.PROTECTED):
            with self.assertRaisesRegex(model.Blocked, "ACCESS_PORT"):
                model.validate(dict(sample(), prod=dict(sample()["prod"], port=port)))
        with self.assertRaisesRegex(model.Blocked, "SCOPE_REQUIRED"):
            model.validate(dict(sample(), policy="implicit"))

    def test_tickets_and_cursor(self):
        transient, final, operation = "b"*64, "c"*64, "d"*64
        prod = op.ticket(final, "prod", 8, None)
        edge = op.ticket(final, "ingress", 7, None)
        self.assertEqual(op.progress(transient, dict(prod=prod, ingress=edge), final), (8, None))
        for change in (dict(cursor=8.0), dict(cursor=True), dict(cursor=0), dict(operation=operation),
                       dict(intent="other"), dict(schema=False), dict(generation=2), dict(plan_id=transient)):
            with self.assertRaises(model.Blocked):
                op.progress(transient, dict(prod=dict(prod, **change), ingress=edge), final)
        first = op.ticket(transient, "prod", 1, operation)
        self.assertEqual(op.progress(transient, dict(prod=first, ingress=None), final), (1, operation))
        with self.assertRaises(model.Blocked):
            op.progress(transient, dict(prod=first, ingress=edge), final)

    def test_reject_public_profile_and_alias(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "profile"
            file.write_text("content")
            file.chmod(0o644)
            with self.assertRaises(model.Blocked):
                op.private(file)
            link = file.with_name("link")
            file.chmod(0o600)
            link.symlink_to(file)
            with self.assertRaises(model.Blocked):
                op.private(link)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.records = dict.fromkeys(model.ROLES)
        self.events = []
        self.version = "1"
        self.leaf = "old"
        self.profile = sample()

        @contextmanager
        def session(role, data, public, source, write):
            def rpc(action, **params):
                self.assertTrue(write or action == "verify")
                if action == "record":
                    self.assertEqual(self.records[role], params["before"])
                    self.records[role] = copy.deepcopy(params["after"])
                self.events.append((action, role))
            other = "ingress" if role == "prod" else "prod"
            yield dict(record=copy.deepcopy(self.records[role]), machine=role, wg=role, peer=other,
                       identity="current-" + role, leaf=self.leaf), rpc

        for target, fn in (
            ("connection", session), ("sources", lambda: (b"", self.version)),
            ("load_profile", lambda p: (self.profile, self.profile, {})),
            ("probe", lambda *args: None), ("check_origin", lambda *args: None),
            ("check_ingress", lambda *args: self.events.append(("probe", "ingress"))),
        ):
            self.enterContext(patch.object(op, target, fn))
        self.plan = op.execute(None, "plan")["plan_id"]

    def test_every_lost_response_and_repeat(self):
        class Stop(Exception):
            pass
        for position in range(8):
            def fail(step, when):
                if (step, when) == (position, "after"):
                    raise Stop()
            before = op.execute(None, "status")
            with self.assertRaises(Stop):
                op.execute(None, "resume" if position else "apply", before.get("operation", self.plan), hook=fail)
            after = op.execute(None, "status")
            self.assertEqual(after["completed"], position)
            if position:
                with self.assertRaises(model.Blocked):
                    op.execute(None, "apply", self.plan)
            else:
                self.assertIsNone(self.records["prod"])
                def after_reserve(step, when):
                    if (step, when) == (1, "before"):
                        raise Stop()
                with self.assertRaises(Stop):
                    op.execute(None, "apply", self.plan, hook=after_reserve)
        op.execute(None, "resume", after["operation"])
        self.assertLess(self.events.index(("probe", "ingress")), self.events.index(("activate", "prod")))
        before = copy.deepcopy(self.records)
        self.assertEqual(op.execute(None, "apply", self.plan)["reason_code"], "NO_OP")
        self.assertEqual(before, self.records)
        self.version, self.leaf = "2", "renewed"
        self.assertEqual(op.execute(None, "plan")["changes"], 0)
        with self.assertRaises(model.Blocked):
            op.execute(None, "apply", self.plan)

    def test_bad_ingress_never_closes_origin_and_pending_is_bound(self):
        with patch.object(op, "check_ingress", side_effect=model.Blocked("TLS")):
            with self.assertRaisesRegex(model.Blocked, "TLS"):
                op.execute(None, "apply", self.plan)
        self.assertNotIn(("activate", "prod"), self.events)
        self.version = "other"
        with self.assertRaisesRegex(model.Blocked, "PLAN_DRIFT"):
            op.execute(None, "resume", self.records["prod"]["operation"])

    def test_explicit_reapproval_is_bound_to_operation_and_only_changes_the_leaf(self):
        def stop(index, when):
            if (index, when) == (5, "committed"):
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            op.execute(None, "apply", self.plan, hook=stop)
        self.leaf = "renewed"
        status = op.execute(None, "status")
        self.assertEqual(status["reason_code"], "REAPPROVE_CERT")
        operation = status["operation"]
        for approve, token in ((self.plan, operation), (status["plan_id"], "f"*64)):
            with self.assertRaises(model.Blocked):
                op.execute(None, "reapprove", token, reapprove=approve)
        self.version = "2"
        with self.assertRaises(model.Blocked):
            op.execute(None, "reapprove", operation, reapprove=status["plan_id"])
        self.version = "1"
        op.execute(None, "reapprove", operation, reapprove=status["plan_id"])
        self.assertEqual(op.execute(None, "resume", operation)["reason_code"], "ACTIVE")
        with self.assertRaisesRegex(model.Blocked, "NO_PENDING_OPERATION"):
            op.execute(None, "resume", operation)

    def test_stale_plan_is_read_only(self):
        self.profile["path"] = "/different"
        with self.assertRaisesRegex(model.Blocked, "PLAN_CHANGED"):
            op.execute(None, "apply", self.plan)
        self.assertFalse(self.events)
