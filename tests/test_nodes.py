"""Synthetic panel. The live rehearsal lives under experiments/topology/lab."""
from argparse import Namespace
from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import coolify_nodes as transport, operator_nodes as cli
from scripts.existing_common import Stop, decode, encode, lock, read, save
from scripts.node_inventory import example, inventory, pin


class Fake:
    def __init__(self, spec):
        self.controller = dict(uuid=spec["controller_uuid"], name="localhost", user="root",
                               ip="host.docker.internal", port=22, is_reachable=True, is_usable=True,
                               description=None, private_key_id=0,
                               settings=dict(ssh_host_key_fingerprints=[]))
        self.servers = [self.controller]
        self.keys = [dict(uuid=spec["nodes"][2]["private_key_uuid"], id=1, is_weak=False, fingerprint="key")]
        self.posts = 0
        self.validations = 0
        self.fail = None
        self.version = "4.7.13"

    def request(self, path, body=None):
        if body is not None and path.endswith("/validate"):
            assert path == "servers/" + self.servers[-1]["uuid"] + "/validate" and body == {"install": False}
            self.validations += 1
            if self.fail == 'validation':
                raise Stop('PANEL_TIMEOUT')
            return {}
        if body is not None:
            assert path == "servers" and body["server_role"] == "deployment" and not body["instant_validate"]
            assert body["proxy_type"] == "NONE" and "private_key" not in body
            self.posts += 1
            if self.fail == "before":
                raise TimeoutError
            doc = {k: body[k] for k in ("name", "ip", "port", "user", "description")}
            doc.update(uuid="testserver000" + str(self.posts), is_reachable=False, is_usable=False,
                       private_key_id=next(k["id"] for k in self.keys if k["uuid"] == body["private_key_uuid"]),
                       proxy=dict(type="NONE"), settings=dict(server_role="deployment", is_ssh_host_key_check_disabled=False,
                       ssh_host_key_fingerprints=[pin(dict(body, role="worker")) + " (ssh-ed25519)"],
                       ssh_host_key_pending_fingerprints=[]))
            self.servers.append(doc)
            if self.fail == "wrong_pin":
                doc["settings"]["ssh_host_key_fingerprints"] = []
            if self.fail == "after":
                raise Stop("PANEL_UNAVAILABLE")
            return dict(uuid=doc["uuid"])
        if path.startswith("servers/"):
            return next(s for s in self.servers if path == "servers/" + s["uuid"])
        return {"security/keys": self.keys, "version": self.version, "servers": self.servers,
                "teams/current": dict(id=0)}[path]


class Nodes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "solo-nodes"
        self.state.mkdir(mode=0o700)
        self.spec = example()
        self.worker = self.spec["nodes"][2]
        self.worker["prepared_until"] = int(time.time()) + 600
        self.src = self.state / "registry.json"
        save(self.src, encode(self.spec))
        self.api = Fake(self.spec)
        for attr, value in (("canonical_state", self.state), ("check_controller", None), ("check_worker", None),
                            ("require_strict_mode", None)):
            mock = patch.object(cli, attr, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        service = patch.object(cli, "Panel", return_value=self.api)
        self.addCleanup(service.stop)
        self.api_cls = service.start()

    def call(self, action, approval=None, node="apps"):
        return cli.execute(Namespace(state=self.state, action=action, node=node, approve_plan=approval,
                                     exclusive=True, confirmed_absent=True, validate=False))

    def apply(self, node="apps"):
        return self.call("apply", self.call("plan", node=node)["plan_id"], node)

    def test_advisor_status_is_explicit_read_only_and_bound_to_inventory(self):
        from scripts import advisor_schema as advisor
        self.apply()
        self.assertNotIn("advisor", self.call("status"))
        before = {f: f.read_bytes() for f in self.state.iterdir()}
        args = Namespace(state=self.state, action="status", advisor_round="d" * 64)
        view = cli.execute(args)["advisor"]
        self.assertEqual(view["inventory"], advisor.identity(self.spec, args.advisor_round))
        self.assertEqual(view["source"], "COOLIFY")
        self.assertEqual(view["states"]["primary"], "CONTROLLER")
        self.assertIn(view["states"]["apps"], ("REGISTERED", "UNAVAILABLE"))
        self.assertNotIn("front", view["states"])
        self.assertNotIn(self.worker["ip"], str(view))
        with patch.object(cli, "require_strict_mode", side_effect=Stop("SSH_ENFORCEMENT_REQUIRED")):
            with self.assertRaisesRegex(Stop, "SSH_ENFORCEMENT_REQUIRED"):
                cli.execute(args)
            self.assertNotIn("advisor", self.call("status"))
        self.assertEqual(before, {f: f.read_bytes() for f in self.state.iterdir()})
        args.advisor_round = "invalid"
        self.api_cls.reset_mock()
        with self.assertRaisesRegex(Stop, "ROUND_REQUIRED"):
            cli.execute(args)
        self.api_cls.assert_not_called()
        self.assertEqual(self.api.posts, 1)

    def test_projection_requires_consistent_membership_and_health_through_policy_check(self):
        self.apply()
        args = Namespace(state=self.state, action="status", advisor_round="c" * 64)
        worker = self.api.servers[-1]
        worker.update(is_reachable=True, is_usable=True)
        before = {f: f.read_bytes() for f in self.state.iterdir()}
        for row in (self.api.controller, worker):
            for field in ("is_reachable", "is_usable", "port"):
                with self.subTest(role=row["name"], changed=field):
                    old = row[field]
                    def change(*_):
                        row[field] = 2222 if field == "port" else False
                    with patch.object(cli, "require_strict_mode", side_effect=change):
                        with self.assertRaisesRegex(Stop, "PANEL_CHANGED"):
                            cli.execute(args)
                    row[field] = old
        with patch.object(cli.time, "time", side_effect=[1000, 1010]):
            stable = cli.execute(args)["advisor"]
        self.assertEqual(stable["states"]["apps"], "REGISTERED")
        self.assertEqual(stable["observed"], 1000)
        for after in (999, 1900):
            with patch.object(cli.time, "time", side_effect=[1000, after]):
                with self.assertRaisesRegex(Stop, "STALE_READING"):
                    cli.execute(args)
        self.assertEqual(before, {f: f.read_bytes() for f in self.state.iterdir()})
        self.assertEqual(self.api.posts, 1)
        self.assertEqual(self.api.validations, 0)

    def test_multiple_clusters_no_access_to_edge(self):
        other = dict(self.worker, name="sibling", cluster="green", ip="10.23.0.8", private_key_uuid="examplekey02")
        other["ssh_host_key"] = other["ssh_host_key"][:-8] + "eXl5eXl5"
        self.api.keys.append(dict(uuid="examplekey02", id=2, is_weak=False, fingerprint="other"))
        self.spec["nodes"].append(other)
        self.src.write_bytes(encode(self.spec))
        self.assertEqual(len(self.call("list")["nodes"]), 5)
        for node in ("primary", "front", "future", "unknown"):
            with self.assertRaisesRegex(Stop, "WORKER_ONLY"):
                self.call("apply", "x", node)
        self.api_cls.assert_not_called()
        self.apply()
        self.apply("sibling")
        self.assertEqual(self.apply()["reason_code"], "NO_OP")
        self.assertEqual(self.api.posts, 2)
        view = self.call("status")
        self.assertFalse(view["nodes"][2]["usable"])
        for secret in ("10.23.", "testserver", "ssh-ed25519", "examplekey"):
            self.assertNotIn(secret, json.dumps(view))

    def test_identity(self):
        for k, v in (("name", "front"), ("ip", "127.0.0.1"), ("ip", "203.0.113.5"),
                     ("user", "example"), ("port", True), ("role", "ingress"), ("extra", "")):
            spec = copy.deepcopy(self.spec)
            spec["nodes"][2][k] = v
            with self.assertRaises(ValueError):
                inventory(spec)
        self.spec["nodes"][0]["host_fingerprint"] = pin(self.worker)
        with self.assertRaisesRegex(Stop, "HOST_CONFLICT"):
            inventory(self.spec)

    def test_drift(self):
        plan = self.call("plan")["plan_id"]
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            cli.execute(Namespace(state=self.state, action="apply", node="apps", approve_plan=plan,
                                  exclusive=True, validate=True))
        self.api.keys[0]["fingerprint"] = "changed"
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.call("apply", plan)
        self.api.version = "4.7.14"
        with self.assertRaisesRegex(Stop, "UNQUALIFIED"):
            self.call("plan")
        self.api.version = "4.7.13"
        self.api.controller["uuid"] = "anotherpanel1"
        with self.assertRaisesRegex(Stop, "CONTROLLER"):
            self.call("plan")
        self.assertEqual(self.api.posts, 0)

    def test_lock_and_age(self):
        with lock(self.state), self.assertRaisesRegex(Stop, "OPERATION_ACTIVE"):
            self.call("plan")
        plan = self.call("plan")["plan_id"]
        with patch.object(time, "time", return_value=self.worker["prepared_until"]), self.assertRaisesRegex(
                Stop, "PREPARATION_REQUIRED"):
            self.call("apply", plan)
        self.assertEqual(self.api.posts, 0)

    def test_lost_ack(self):
        self.api.fail = "after"
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            self.apply()
        self.assertEqual(self.call("status")["reason_code"], "RECEIPT_PENDING")
        self.assertEqual(self.apply()["reason_code"], "RECONCILED")
        self.assertEqual(self.apply()["reason_code"], "NO_OP")
        self.assertEqual(self.api.posts, 1)
        self.api.servers[-1]["settings"]["ssh_host_key_fingerprints"] = []
        with self.assertRaisesRegex(Stop, "SERVER_DRIFT"):
            self.call("plan")

    def test_missing_result(self):
        self.api.fail = "before"
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            self.apply()
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            self.apply()
        self.assertEqual(self.api.posts, 1)

        with self.assertRaisesRegex(Stop, "REVIEW_PENDING"):
            self.call("absence-plan")
        with patch.object(time, "time", return_value=self.worker["prepared_until"] + 1):
            plan = self.call("absence-plan")["plan_id"]
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                self.call("resolve-absent", "wrong")
            self.assertEqual(self.call("resolve-absent", plan)["reason_code"], "ABSENCE_RECORDED")
        self.assertEqual(self.api.posts, 1)
        self.assertEqual(len(list(self.state.glob("absent-*.json"))), 1)

    def test_another_workspace_and_key_material(self):
        with patch.object(cli, "canonical_state", return_value=self.state.parent), self.assertRaisesRegex(
                Stop, "CANONICAL_STATE_REQUIRED"):
            self.call("plan")
        self.api.keys.append(dict(self.api.keys[0], uuid="anotherkey000", id=2))
        with self.assertRaisesRegex(Stop, "KEY_REUSED"):
            self.call("plan")

    def test_controller_pin(self):
        from scripts.coolify_nodes import check_controller
        with patch.object(Path, "read_text", return_value=self.worker["ssh_host_key"]), self.assertRaisesRegex(
                Stop, "CONTROLLER_HOST_CHANGED"):
            check_controller(self.spec)

    def test_retirement(self):
        self.apply()
        with patch.object(time, "time", return_value=self.worker["prepared_until"] + 1):
            with self.assertRaisesRegex(Stop, "UNOWNED_SERVER"):
                self.call("absence-plan")
            self.api.servers.pop()
            self.api.keys.clear()
            plan = self.call("absence-plan")
            self.assertTrue(plan["previously_registered"])
            self.call("resolve-absent", plan["plan_id"])
            self.assertFalse(self.call("list")["pending"])
            self.assertEqual(self.call("status")["reason_code"], "OBSERVED")

    def test_validation_waits_for_stored_pin(self):
        args = Namespace(state=self.state, action="plan", node="apps", exclusive=True, validate=True)
        args.approve_plan = cli.execute(args)["plan_id"]
        args.action = "apply"
        self.api.fail = "wrong_pin"
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            cli.execute(args)
        self.assertEqual(self.api.validations, 0)

    def test_no_validation_on_repeat_or_without_strict_mode(self):
        args = Namespace(state=self.state, action="plan", node="apps", exclusive=True, validate=True)
        with patch.object(cli, "require_strict_mode", side_effect=Stop("SSH_ENFORCEMENT_REQUIRED")):
            with self.assertRaisesRegex(Stop, "SSH_ENFORCEMENT_REQUIRED"):
                cli.execute(args)
        self.assertEqual(self.api.posts, 0)
        args.approve_plan = cli.execute(args)["plan_id"]
        args.action = "apply"
        self.assertEqual(cli.execute(args)["reason_code"], "REGISTERED")
        self.assertEqual(cli.execute(args)["reason_code"], "NO_OP")
        self.assertEqual((self.api.posts, self.api.validations), (1, 1))

    def test_foreign(self):
        self.api.servers.append(dict(self.api.controller, name="existing", ip=self.worker["ip"],
                                     uuid="foreignworker"))
        with self.assertRaisesRegex(Stop, "UNOWNED"):
            self.call("plan")
        self.assertEqual(self.api.posts, 0)

    def test_api_boundary(self):
        token = self.state / "api-token"
        save(token, b"11|" + b"q"*32)
        with patch.object(transport, "panel_id", return_value="a"*64), patch("subprocess.run") as run:
            client = transport.Panel(self.state)
            run.return_value = Namespace(returncode=0, stdout=b"302 0\n{}")
            with self.assertRaisesRegex(Stop, "PANEL_REFUSED"):
                client.request("servers")
            self.assertEqual(run.call_count, 1)
            self.assertIn("a"*64, run.call_args.args[0])
            self.assertNotIn("q"*32, str(run.call_args.args))
            self.assertIn(b"q"*32, run.call_args.kwargs["input"])
            run.return_value.stdout = b"200 1\n[]"
            with self.assertRaisesRegex(Stop, "INCOMPLETE_RESPONSE"):
                client.request("servers")
            run.return_value.stdout = b'200 0\n{"name":"x","name":"y"}'
            with self.assertRaises(Stop):
                client.request("servers")
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_ACTION"):
                client.request("servers/anotherpanel1/validate", dict(install=True))
            self.assertEqual(run.call_count, 3)
            client.deadline = time.monotonic() + 2
            run.side_effect = subprocess.TimeoutExpired("docker", 2)
            with self.assertRaisesRegex(Stop, "PANEL_TIMEOUT"):
                client.request("servers")
            self.assertLessEqual(run.call_args.kwargs["timeout"], 2)
        token.chmod(0o644)
        with self.assertRaisesRegex(Stop, "UNSAFE_FILE"):
            transport.Panel(self.state)

    def test_no_bearer_before_panel_is_bound(self):
        save(self.state / "api-token", b"11|" + b"q"*32)
        for mode in ("false bridge", "true host", "true container:other", "true none"):
            info = Namespace(returncode=0, stdout=("a"*64 + " /coolify " + mode + "\n").encode())
            with patch("subprocess.run", return_value=info) as run, self.assertRaisesRegex(Stop, "PANEL_UNAVAILABLE"):
                transport.Panel(self.state)
            self.assertEqual(run.call_count, 1)
            self.assertNotIn("input", run.call_args.kwargs)

    def test_lost_journal_before_visibility(self):
        self.api.fail = "before"
        plan = self.call("plan")["plan_id"]
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            self.call("apply", plan)
        journal = self.state / "registrations.json"
        journal.unlink()
        for contents in (None, b"{}"):
            if contents:
                save(journal, contents)
            with self.assertRaisesRegex(Stop, "JOURNAL_MISSING"):
                self.call("apply", plan)
        self.assertEqual(self.api.posts, 1)

    def test_missing_witness_never_reconciles(self):
        plan = self.call("plan")["plan_id"]
        self.api.fail = "after"
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            self.call("apply", plan)
        journal = self.state / "registrations.json"
        pending = read(journal)
        next(self.state.glob("dispatch-*.json")).unlink()
        for action in ("plan", "apply"):
            with self.assertRaisesRegex(Stop, "JOURNAL_MISSING"):
                self.call(action, plan)
        self.assertEqual(read(journal), pending)
        self.assertEqual(self.api.posts, 1)

    def test_missing_witness_before_post_allows_absence_only(self):
        def interrupt(path, *args, **kwargs):
            if not path.name.startswith("dispatch-"):
                save(path, *args, **kwargs)

        with patch.object(cli, "save", side_effect=interrupt), self.assertRaisesRegex(Stop, "JOURNAL_MISSING"):
            self.apply()
        self.assertEqual(self.api.posts, 0)
        with patch.object(time, "time", return_value=self.worker["prepared_until"]+1):
            plan = self.call("absence-plan")["plan_id"]
            self.assertEqual(self.call("resolve-absent", plan)["reason_code"], "ABSENCE_RECORDED")
        self.assertEqual(self.api.posts, 0)

    def test_expired_while_checking_worker(self):
        with patch.object(time, "time", side_effect=[self.worker["prepared_until"]-5,
                                                    self.worker["prepared_until"]]):
            with self.assertRaisesRegex(Stop, "PREPARATION_REQUIRED"):
                self.call("plan")
        self.assertFalse((self.state / "registrations.json").exists())

    def test_no_repeat_after_failed_or_revoked_validation(self):
        args = Namespace(state=self.state, action="plan", node="apps", exclusive=True, validate=True)
        args.approve_plan = cli.execute(args)["plan_id"]
        args.action = "apply"
        self.api.fail = "validation"
        self.assertEqual(cli.execute(args)["reason_code"], "CHECK_VALIDATION")
        self.assertEqual(cli.execute(args)["reason_code"], "NO_OP")
        self.assertEqual((self.api.posts, self.api.validations), (1, 1))

    def test_readiness_withdrawn_after_commit(self):
        args = Namespace(state=self.state, action="plan", node="apps", exclusive=True, validate=True)
        args.approve_plan = cli.execute(args)["plan_id"]
        args.action = "apply"

        def revoke(*args):
            if self.api.posts:
                self.worker["prepared_until"] = 0
                self.src.write_bytes(encode(self.spec))

        with patch.object(cli, "check_worker", side_effect=revoke):
            self.assertEqual(cli.execute(args)["reason_code"], "CHECK_VALIDATION")
        self.assertEqual(cli.execute(args)["reason_code"], "NO_OP")
        self.assertEqual((self.api.posts, self.api.validations), (1, 0))

    def test_wrong_worker_endpoint(self):
        with patch("subprocess.run", return_value=Namespace(returncode=0, stdout=b"address ssh-ed25519 other")):
            with self.assertRaisesRegex(Stop, "WORKER_HOST_CHANGED"):
                transport.check_worker(self.worker)

    def test_untrusted_files(self):
        self.src.write_bytes(b'{"schema":1,"schema":1}')
        with self.assertRaises(Stop):
            self.call("list")
        self.src.chmod(0o644)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli.command(Namespace(state=self.state, action="list")), 2)
        self.assertEqual(decode(output.getvalue())["reason_code"], "UNSAFE_FILE")
        self.api_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
