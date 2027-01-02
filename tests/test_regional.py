"""Signed regional placement and separate controller/remote observations."""
import argparse
import base64
import json
from unittest import TestCase
from unittest.mock import patch

from scripts import mcp_host, operator_mcp, regional
from scripts.mcp_store import Refused, now
from tests import test_mcp as base


def key(i):
    raw = bytes.fromhex("0000000b") + b"ssh-ed25519" + bytes.fromhex("00000020") + bytes([i]) * 32
    return "ssh-ed25519 " + base64.b64encode(raw).decode()


def sample():
    return dict(schema=regional.SCHEMA, team=0, stores={"safe": "AA"}, nodes={
        "edge": dict(role="ingress", region="AA", host_key=key(1)),
        "hub": dict(role="controller", region="AA", server="server01", destination="local000", networks={"local000": dict(name="localnet", id="a"*64)}, host_key=key(2)),
        "west": dict(role="application", region="BB", server="server02", destination="target02",
                     networks={"target02": dict(name="testnet", id="b"*64)}, transport="direct", ip="10.41.0.2", port=22, key="key00002", key_sha256="b"*64, login="root", host_key=key(3)),
        "east": dict(role="application", region="AA", server="server03", destination="target03",
                     networks={"target03": dict(name="appnet", id="c"*64)}, transport="nat",
                     relay=dict(login="solo-peer-east", interface="br-hub", panel_ip="10.41.0.5"), ip="10.41.0.3", port=31000, key="key00003", key_sha256="c"*64, login="root", host_key=key(4))},
        policies={"test-bot": dict(mode="poll", nodes=["hub", "west", "east"], regions=["AA", "BB"],
                                   store="safe", backup_regions=["AA"])})


class Catalog(TestCase):
    def test_explicit_coolify_role(self):
        from scripts.mcp_store import digest
        c = sample()
        original = digest(c)
        self.assertEqual(digest(regional.validate(c)), original)
        for role in ("deployment", "both"):
            with patch.dict(c["nodes"]["west"], server_role=role):
                self.assertNotEqual(digest(regional.validate(c)), original)
        for name, role in (("hub", "both"), ("edge", "deployment"), ("west", "build"),
                           ("east", None), ("east", "BOTH"), ("west", True), ("west", [])):
            with self.subTest(name=name, role=role), patch.dict(c["nodes"][name], server_role=role), self.assertRaises(Refused):
                regional.validate(c)
        self.assertEqual(digest(c), original)

    def test_denials(self):
        for path, value in [
                ("nodes.east.host_key", key(2)), ("nodes.west.role", "ingress"),
                ("nodes.west.server", "server03"), ("nodes.west.ip", "192.0.2.1"),
                ("nodes.west.key", "key00003"), ("nodes.west.key_sha256", "c"*64), ("nodes.west.port", True), ("team", False),
                ("stores.safe", "BB"), ("policies.test-bot.nodes", ["edge"]),
                ("policies.test-bot.regions", ["AA"]), ("policies.test-bot.nodes", ["west", "west"])]:
            c = sample()
            row = c
            *fields, field = path.split(".")
            for part in fields:
                row = row[part]
            row[field] = value
            with self.subTest(path=path), self.assertRaises((Refused, KeyError)):
                regional.validate(c)

    def test_runtime_network_attachment(self):
        net = dict(name="testnet", id="b"*64)
        raw = dict(Name=net["name"], Id=net["id"], Driver="bridge", Containers={"app": {}})
        link = dict(NetworkID=net["id"])
        attached = {"testnet": link}
        item = dict(Id="app", NetworkSettings=dict(Networks=attached))
        with patch.object(mcp_host, "docker", return_value=json.dumps([raw]).encode()):
            mcp_host.check_network(net, item)
            attached["other"] = link
            with self.assertRaises(ValueError):
                mcp_host.check_network(net, item)
            del attached["other"]
            link["NetworkID"] = "c"*64
            with self.assertRaises(ValueError):
                mcp_host.check_network(net, item)

    def test_partial(self):
        def read(alias, n, profile):
            if alias == "edge":
                raise TimeoutError("do not echo")
            return dict(time=now() - (61 if alias == "east" else 0))
        with patch.object(mcp_host, "sample", side_effect=read):
            report = regional.report(sample(), True, "test-bot")
            self.assertEqual(report["reason_code"], "PARTIAL")
            self.assertEqual([x["status"] for x in report["nodes"]],
                             ["UNAVAILABLE", "OBSERVED", "OBSERVED", "STALE"])
            self.assertNotIn("do not echo", json.dumps(report))
            self.assertFalse(report["placement"]["backup_verified"])

    def test_distinct_probes(self):
        c = sample()
        p = dict(base.PROFILE, **regional.selection(c, "test-bot", "west"), cluster=c)
        panel = base.Panel()
        panel.instance = "control"
        panel.token = "1|"+base.TOKEN
        observations = []

        def probe(alias, profile, function, q, host_key):
            observations.append((alias, host_key))
            if function == "panel_query":
                return dict(time=now(), version=panel.version, panel=panel.instance, uuid="app00001", id=11, abilities=["read"])
            self.assertEqual(function, "runtime")
            self.assertEqual(q, dict(uuid="app00001", id=11, variable="BOT_TOKEN", network=dict(name="testnet", id="b"*64)))
            return dict(time=now(), id=11, uuid="app00001", running=0, runtime=None,
                        instance=None, verified=False, capacity=True)
        with patch.object(mcp_host, "probe", side_effect=probe):
            facts = mcp_host.observe(panel, p)
            self.assertEqual(observations, [("hub", key(2)), ("west", key(3)), ("hub", key(2))])
            self.assertTrue(facts["capacity"])

    def test_real_counters(self):
        stats = mcp_host.sample_host(dict(path="/"))
        self.assertIn(stats["cpu_busy_bp"], range(10001))
        self.assertGreaterEqual(stats["ram_total_mib"], stats["ram_free_mib"])


class RegionalWorkflow(TestCase):
    setUp = base.Workflow.setUp
    call = base.Workflow.call
    sign = base.Workflow.sign
    do = base.Workflow.do

    def install(self, mode="poll", server_role=None):
        c = sample()
        if server_role:
            c["nodes"]["west"]["server_role"] = server_role
        c["policies"]["test-bot"]["mode"] = mode
        p = dict(base.PROFILE, **regional.selection(c, "test-bot", "hub"))
        if mode == "site":
            p["variable"] = ""
        with self.store.lock():
            self.store.put("profile.json", p)
            self.store.put("cluster.json", c)
        return c

    def test_remote_roundtrip(self):
        self.install()
        for request, reason in ((dict(region="AA"), "CHOOSE_NODE"), (dict(node="edge"), "BLOCK_PLACEMENT"),
                                (dict(node="west", region="AA"), "BLOCK_PLACEMENT")):
            self.assertEqual(self.call("plan", **request)["reason_code"], reason)
        self.assertEqual(self.call("start")["placement"]["choices"][1], dict(node="west", region="BB"))
        card = self.call("plan", region="BB")
        self.assertEqual(card["binding"]["destination"], "target02")
        self.assertEqual(card["binding"]["server"], "server02")
        self.assertEqual(card["binding"]["backup_region"], "AA")
        self.assertEqual(card["observation"]["server_role"], "deployment")
        self.assertNotIn("host_key", json.dumps(card))
        self.assertFalse(self.call("apply", operation=card["operation"], node="hub")["ok"])
        self.assertFalse(self.panel.calls)
        self.assertEqual(self.do(region="BB")["reason_code"], "RUNNING")
        self.assertEqual(self.call("status")["node"], "west")
        self.assertEqual(self.call("plan", node="east")["reason_code"], "MIGRATION_REQUIRED")
        self.assertEqual(self.do(action="stop")["reason_code"], "STOPPED")
        self.assertEqual(self.call("plan", node="hub")["reason_code"], "MIGRATION_REQUIRED")

    def test_private_site(self):
        self.install("site")
        self.assertTrue(self.call("start", goal="website")["automatic"])
        self.assertEqual(self.do(node="east")["reason_code"], "RUNNING")
        self.assertEqual(self.panel.calls, ["create_application", "deploy"])
        self.assertEqual(self.do(action="stop")["reason_code"], "STOPPED")
        self.assertEqual(self.do(image=base.B)["reason_code"], "RUNNING")
        self.assertEqual(self.do(action="stop")["reason_code"], "STOPPED")
        self.assertEqual(self.do(action="rollback")["reason_code"], "RUNNING")
        self.assertEqual(self.panel.image, base.A)
        self.assertNotIn("manage_env", self.panel.calls)

    def test_catalog_drift_after_signature(self):
        c = self.install()
        op = self.call("plan", node="west")["operation"]
        self.sign(op)
        c["nodes"]["west"]["host_key"] = key(8)
        with self.store.lock():
            self.store.put("cluster.json", c)
        self.assertEqual(self.call("apply", operation=op)["reason_code"], "CATALOG_CHANGED")
        self.assertFalse(self.panel.calls)

    def test_both_is_a_catalog_pin_and_never_a_build_request(self):
        c = self.install("site", "both")
        card = self.call("plan", node="west")
        self.assertEqual(card["observation"]["server_role"], "both")
        self.assertIs(card["observation"]["source_build"], False)
        self.assertEqual(card["steps"], ["CREATE", "DEPLOY"])
        self.sign(card["operation"])
        with patch.object(mcp_host, "observe", side_effect=Refused("CHECK_HOST_PROBE")):
            self.assertEqual(self.call("apply", operation=card["operation"])["reason_code"], "CHECK_HOST_PROBE")
        self.assertFalse(self.panel.calls)
        c["nodes"]["west"]["server_role"] = "deployment"
        with self.store.lock():
            self.store.put("cluster.json", c)
        self.assertEqual(self.call("apply", operation=card["operation"])["reason_code"], "CATALOG_CHANGED")
        self.assertFalse(self.panel.calls)

    def test_refuse_overwrite(self):
        self.install()
        with self.assertRaises(Refused):
            operator_mcp.cmd(self.store, argparse.Namespace(command="cluster", file=self.signer))

    def test_plain_profile_rejects_selector(self):
        self.assertEqual(self.call("plan", region="XX")["reason_code"], "BIND_CLUSTER")
        self.assertFalse(self.panel.calls)


class Handoff(TestCase):
    def setUp(self):
        from scripts.mcp_store import digest
        from scripts.regional_handoff import SCHEMA
        self.catalog = sample()
        self.catalog["policies"]["test-bot"].update(mode="managed")
        self.before = dict(team=0, version="4.7.13", local="oldpanel", servers=["oldpanel"], time=now(),
                           node="west", instance="b"*64, host=digest(key(3)), resources={
                           "e"*64: dict(server="oldpanel", destination="source01", network="src", shape="f"*64, uuid="oldapp01")})
        self.after = dict(team=0, version="4.7.13", local="server01", servers=["server01","server02","server03"],
                          node="hub", time=now(), instance="a"*64, host=digest(key(2)), resources={
                          "e"*64: dict(server="server03", destination="target03", network="appnet", shape="f"*64, uuid="newapp01")})
        self.files = {"e"*64: "a"*64}
        self.plan = dict(schema=SCHEMA, old_fenced=True, new_writes=False,
                         placements={"e"*64: dict(policy="test-bot", node="east", destination="target03")}, files=digest(self.files))

    def verify(self, restored=None):
        from scripts.mcp_store import digest
        from scripts.regional_handoff import check
        self.plan.update(before=digest(self.before), after=digest(self.after), catalog=digest(self.catalog))
        return check(self.catalog, self.before, self.after, self.plan, self.files,
                     restored if restored is not None else self.files)

    def with_pilot(self):
        from scripts.mcp_store import digest
        from scripts.regional_handoff import PILOT_SCHEMA
        self.catalog["policies"]["demo-site"] = dict(self.catalog["policies"]["test-bot"], mode="site", nodes=["east"])
        key = "c"*64
        self.prior = {k: self.after[k] for k in ("instance", "version", "local", "team", "time")}
        row = dict(self.after["resources"]["e"*64], uuid="pilot001")
        self.prior.update(resources={key: row}, servers=["server01", "server03"])
        self.after["resources"][key] = dict(row)
        self.plan.update(schema=PILOT_SCHEMA, pilot=dict(key=key, node="east", policy="demo-site", sha256=digest(self.prior)))
        return key

    def retained(self, **kw):
        from scripts.mcp_store import digest, encode
        from scripts.regional_handoff import check
        self.plan.update(before=digest(self.before), after=digest(self.after), catalog=digest(self.catalog))
        kw.setdefault("pilot", encode(self.prior))
        kw.setdefault("pilot_sha256", digest(self.prior))
        return check(self.catalog, self.before, self.after, self.plan, self.files, self.files, **kw)

    def test_retained_site_requires_separate_initial_capture_and_exact_pin(self):
        from scripts.mcp_store import digest, encode
        from scripts.regional_handoff import SCHEMA
        self.with_pilot()
        self.plan["new_writes"] = True
        result = self.retained()
        self.assertEqual((result["authority"], result["next"], result["return_authorized"],
                          result["route_change"]), ("NONE", "RECONCILE_WRITES", False, False))
        self.assertEqual(result["plan_sha256"], digest(self.plan))
        with self.assertRaisesRegex(Refused, "CHECK_PILOT_PIN"):
            self.retained(pilot=encode(self.prior) + b" ")
        with self.assertRaisesRegex(Refused, "CHECK_PILOT_PIN"):
            self.retained(pilot_sha256="b"*64)
        self.plan["pilot"]["sha256"] = "b"*64
        with self.assertRaisesRegex(Refused, "CHECK_PILOT_PIN"):
            self.retained()
        with self.assertRaises(Refused):
            self.verify()
        del self.plan["pilot"]
        self.plan.update(schema=SCHEMA)
        with self.assertRaisesRegex(Refused, "RESOURCE_DRIFT"):
            self.verify()

    def test_retained_reject_even_with_recomputed_pins(self):
        from scripts.mcp_store import digest
        key = self.with_pilot()
        for attr, value in (("team", False), ("local", "server09"), ("time", True),
                            ("time", self.before["time"] + 1), ("version", "4.7.12"),
                            ("instance", "f"*64), ("servers", self.after["servers"]),
                            ("servers", ["server02", "server03"]), ("resources", self.after["resources"])):
            with self.subTest(attr=attr), patch.dict(self.prior, {attr: value}):
                with patch.dict(self.plan["pilot"], sha256=digest(self.prior)), self.assertRaises(Refused):
                    self.retained()
        for attr, value in (("server", "server02"), ("shape", "9"*64), ("network", "other"),
                            ("destination", "target02"), ("uuid", "pilot002"), ("extra", True)):
            with self.subTest(attr=attr), patch.dict(self.after["resources"][key], {attr: value}), self.assertRaises(Refused):
                self.retained()
        for mapping, changes in (
            (self.plan["pilot"], dict(key="d"*64)), (self.plan["pilot"], dict(node="west")),
            (self.plan["pilot"], dict(policy="test-bot")), (self.plan, dict(old_fenced=False)),
            (self.before["resources"]["e"*64], dict(uuid="pilot001")),
            (self.after["resources"]["e"*64], dict(uuid="pilot001")),
            (self.before["resources"], {key: self.before["resources"]["e"*64]}),
            (self.after["resources"], {"a"*64: self.after["resources"][key]}),
            (self.plan["placements"], {key: self.plan["placements"]["e"*64]}),
            (self.after, dict(servers=self.prior["servers"])),
            (self.before, dict(local="server02", servers=["server02"]))):
            with self.subTest(fields=list(changes)), patch.dict(mapping, changes), self.assertRaises(Refused):
                self.retained()
        with patch.dict(self.files, {key: "9"*64}), patch.dict(self.plan, files=digest(self.files)), self.assertRaises(Refused):
            self.retained()
        with patch("scripts.regional_handoff.now", return_value=self.after["time"]+901), self.assertRaisesRegex(Refused, "REFRESH_OBSERVATION"):
            self.retained()
        del self.after["resources"][key]
        with self.assertRaisesRegex(Refused, "PILOT_DRIFT"):
            self.retained()

    def test_retained_cli_all_resources_and_retry_are_read_only(self):
        import io
        import tempfile
        from contextlib import redirect_stdout
        from pathlib import Path
        from scripts.mcp_store import Store, digest, encode
        from scripts.regional_handoff import PILOT_FILE

        self.with_pilot()
        for i in range(20):
            k = f"{i:064x}"
            self.files[k] = "d"*64
            self.before["resources"][k] = dict(self.before["resources"]["e"*64], uuid=f"prior{i:03}")
            self.after["resources"][k] = dict(self.after["resources"]["e"*64], uuid=f"moved{i:03}")
            self.plan["placements"][k] = self.plan["placements"]["e"*64]
        self.plan.update(before=digest(self.before), after=digest(self.after),
                         catalog=digest(self.catalog), files=digest(self.files))

        def cli(*args, status=0):
            output = io.StringIO()
            with redirect_stdout(output):
                code = operator_mcp.main(["--state", d, "handoff", *args])
            self.assertEqual(code, status, output.getvalue())
            return json.loads(output.getvalue())

        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d))
            with store.lock():
                store.put("cluster.json", self.catalog)
            with patch.object(mcp_host, "probe", return_value=self.prior) as probe:
                pin = cli("pilot")["sha256"]
                probe.assert_called_once_with("hub", {}, "inventory", dict(team=0), key(2))
                self.assertEqual(pin, digest(self.prior))
                self.assertEqual(store.read(PILOT_FILE), encode(self.prior))
                self.assertEqual(cli("pilot", status=2)["reason_code"], "SNAPSHOT_EXISTS")
                for args in (("before", "--pilot-sha256", pin), ("pilot", "--source", "west"), ("pilot", "--round", "x")):
                    cli(*args, status=2)
                with store.lock():
                    for name, row in (("before", self.before), ("after", self.after), ("after-retry", self.after),
                                      ("source-manifest", self.files), ("restore-manifest-retry", self.files),
                                      ("preserve-retry", self.plan)):
                        store.put(name+".json", row)
                def contents():
                    return {p.name: (p.stat().st_ino, p.read_bytes()) for p in Path(d).iterdir()}
                saved = contents()
                cli("verify", "--round", "retry", status=2)
                cli("verify", "--pilot-sha256", pin, status=2)
                res = cli("verify", "--round", "retry", "--pilot-sha256", pin)
                self.assertEqual(res["reason_code"], "INVENTORIES_MATCH_WITH_PILOT")
                self.assertEqual((res["count"], res["preserved"], res["after_total"]), (21, 1, 22))
                self.assertEqual(res["pilot_sha256"], pin)
                self.assertEqual(contents(), saved)
                self.assertEqual(probe.call_count, 1)

    def test_pilot_record_blocks_downgrade_even_when_v1_looks_complete(self):
        import tempfile
        from pathlib import Path
        from scripts.mcp_store import Store
        from scripts.regional_handoff import PILOT_FILE, action
        self.assertEqual(self.verify()["reason_code"], "INVENTORIES_MATCH")
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d))
            with store.lock():
                for name, row in (("cluster", self.catalog), ("before", self.before), ("after", self.after),
                                  ("source-manifest", self.files), ("restore-manifest", self.files),
                                  ("handoff", self.plan)):
                    store.put(name+".json", row)
                self.assertEqual(action(store, "verify")["reason_code"], "INVENTORIES_MATCH")
                self.with_pilot()
                store.put(PILOT_FILE, self.prior)
                with self.assertRaisesRegex(Refused, "CHECK_PILOT_PIN"):
                    action(store, "verify")

    def test_explicit_network_per_resource(self):
        from scripts.mcp_store import digest
        c = self.catalog
        c["nodes"]["east"]["extra_destinations"] = ["second01"]
        nets = c["nodes"]["east"]["networks"]
        nets["second01"] = dict(name="appnet", id="d"*64)
        with self.assertRaisesRegex(Refused, "DUPLICATE_NETWORK"):
            self.verify()
        nets["second01"]["name"] = "isolated"
        with self.assertRaisesRegex(Refused, "CHOOSE_DESTINATION"):
            self.verify()
        policy = c["policies"]["test-bot"]
        policy["destinations"] = dict(east="target03", west="target02", hub="local000")
        c["policies"]["another"] = dict(policy, destinations=dict(policy["destinations"], east="second01"))
        other = "c"*64
        self.files[other] = "d"*64
        self.plan["files"] = digest(self.files)
        self.before["resources"][other] = dict(self.before["resources"]["e"*64], uuid="oldapp02", destination="source02", network="other")
        self.after["resources"][other] = dict(self.after["resources"]["e"*64], uuid="newapp02", destination="second01", network="isolated")
        route = dict(policy="another", node="east", destination="second01")
        self.plan["placements"][other] = route
        self.assertEqual(self.verify()["count"], 2)
        self.before["resources"][other]["destination"] = "source01"
        with self.assertRaisesRegex(Refused, "NETWORK_DRIFT"):
            self.verify()
        self.before["resources"][other]["destination"] = "source02"
        route.update(policy="test-bot", destination="target03")
        self.after["resources"][other].update(destination="target03", network="appnet")
        with self.assertRaisesRegex(Refused, "NETWORK_DRIFT"):
            self.verify()
        policy["destinations"]["east"] = "local000"
        with self.assertRaisesRegex(Refused, "CHECK_DESTINATION"):
            self.verify()
        nets["target02"] = nets.pop("second01")
        c["nodes"]["east"]["extra_destinations"] = ["target02"]
        with self.assertRaisesRegex(Refused, "DUPLICATE_DESTINATION"):
            self.verify()

    def test_fresh_round_keeps_originals(self):
        import tempfile
        from pathlib import Path
        from scripts.mcp_store import Store
        from scripts.regional_handoff import action

        def fresh(alias, profile, function, request, host_key):
            if function == "networks":
                return dict(observed=request, time=now())
            return dict(self.after)

        with tempfile.TemporaryDirectory() as d, patch.object(mcp_host, "probe", side_effect=fresh):
            store = Store(Path(d))
            with store.lock():
                store.put("cluster.json", self.catalog)
                store.put("before.json", self.before)
                store.put("after.json", dict(self.after, time=1))
                action(store, "after", round_id="rerun")
                self.assertEqual(store.get("after.json")["time"], 1)
                self.assertEqual(store.get("before.json"), self.before)
                self.assertEqual(store.get("after-rerun.json"), self.after)
                with self.assertRaisesRegex(Refused, "SNAPSHOT_EXISTS"):
                    action(store, "after", round_id="rerun")
                with self.assertRaisesRegex(Refused, "CHECK_ROUND"):
                    action(store, "after", round_id="../unsafe")

    def test_return_never_implicit(self):
        self.assertFalse(self.verify()["return_authorized"])
        self.plan["new_writes"] = True
        self.assertEqual(self.verify()["next"], "RECONCILE_WRITES")
        self.plan["old_fenced"] = False
        with self.assertRaisesRegex(Refused, "FENCE_OLD_WRITER"):
            self.verify()

    def test_mismatch_and_old_localhost(self):
        with self.assertRaisesRegex(Refused, "RESTORE_MISMATCH"):
            self.verify({"e"*64: "b"*64})
        self.after["resources"]["e"*64]["server"] = "server01"
        with self.assertRaisesRegex(Refused, "PLACEMENT_DRIFT"):
            self.verify()
        self.after["time"] -= 5000
        with self.assertRaisesRegex(Refused, "REFRESH_OBSERVATION"):
            self.verify()

    def test_missing_resource_and_extra_node(self):
        self.before["resources"]["f"*64] = self.before["resources"]["e"*64]
        with self.assertRaisesRegex(Refused, "RESOURCE_DRIFT"):
            self.verify()
        self.after["servers"].append("drifted")
        with self.assertRaisesRegex(Refused, "CHECK_CONTROLLER"):
            self.verify()


class Transport(TestCase):
    def test_substituted_panel_denied_before_request(self):
        with patch.object(mcp_host, "identity", return_value=[b"clone", b"boot", b"image"]), \
                patch.object(mcp_host, "docker") as docker:
            with self.assertRaises(ValueError):
                mcp_host.local_rpc(dict(instance="a"*64, headers=[], body="{}"))
            docker.assert_not_called()

    def test_region_uses_one_pinned_container(self):
        from scripts.mcp_panel import container_request
        client = argparse.Namespace(cluster=sample(), instance=None, ssh_options={})
        reply = [200, {"content-type": "application/json"}, base64.b64encode(b"{}")]
        with patch.object(mcp_host, "probe", side_effect=[
                dict(instance="a"*64, response=reply), dict(instance="b"*64, response=reply)]) as probe:
            self.assertEqual(container_request(client, {}, b"{}"), ({}, {}))
            with self.assertRaisesRegex(Refused, "PANEL_CHANGED"):
                container_request(client, {}, b"{}")
            self.assertEqual(probe.call_args.args[3]["instance"], "a"*64)

    def test_monitor_uses_owner_config_without_sudo(self):
        import subprocess
        import hashlib
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent)/"ssh_config"
            path.write_bytes(b"")
            profile = dict(ssh_config=str(path), ssh_config_sha256=hashlib.sha256(b"").hexdigest())
            payload = dict(time=now(), cpu_busy_bp=10, ram_total_mib=1, ram_free_mib=0,
                           disk_total_mib=10, disk_free_mib=1)
            with patch.object(mcp_host.subprocess, "run",
                              return_value=subprocess.CompletedProcess([], 0, json.dumps(payload).encode())) as run:
                self.assertEqual(mcp_host.sample("edge", sample()["nodes"]["edge"], profile), payload)
                command = run.call_args.args[0]
                self.assertIn(str(path), command)
                self.assertNotIn("sudo", command[-1])
