"""Real signatures, durable state, protocol and closed-world Coolify fault tests."""
from contextlib import contextmanager
import io
import json
from pathlib import Path
import secrets
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

from scripts import mcp_host, mcp_providers, mcp_tools as app, mcp_panel, operator_mcp as cli
from scripts.mcp_store import NAMESPACE, Store, Refused, decode, encode

REF = "ghcr.io/example/bot@sha256:"
A, B = REF+"a"*64, REF+"b"*64
TOKEN = "fixture-only-"+secrets.token_hex(18)
PROFILE = dict(project="project1", environment="env00000", server="server01", destination="local000",
               region="XX", regions=["XX"], role="application", mode="poll", name="test-bot",
               image=A, ssh="lab", variable="BOT_TOKEN", exclusive=True, triggers=1, migration=False)


class Panel:
    version = "4.7.13"
    token = TOKEN
    ca = None
    panel = dict(origin="https://panel.example.test")
    uuid = None
    image = None
    key = False
    job = None
    generation = 0
    boot = "boot1"
    running = 0
    capacity = True
    permissions = ("read", "write", "deploy")
    can = True
    queue = 0
    runtime = True
    status = "finished"
    lose = None

    def __init__(self):
        self.calls = []

    def observe(self, *args):
        return dict(uuid=self.uuid, secret=self.key, running=self.running, runtime=self.image, team="0", actor="1",
                    capacity=self.capacity, abilities=list(self.permissions), write=self.can, deploy=self.can,
                    create=self.can, generation=self.generation, queue=self.queue, control=True,
                    latest=self.job, verified=self.runtime, panel=self.boot, instance=self.job if self.running else None)

    def supports(self, *args):
        return True

    def environment(self, profile):
        if self.uuid:
            return dict(uuid=self.uuid, secret_key=self.key, image=self.image)

    def deployment(self, uuid, job):
        return self.status

    def call(self, tool, **params):
        self.calls.append(tool)
        reply = {}
        if tool == "create_application":
            data = params["data"]
            assert not data["instant_deploy"] and not data["autogenerate_domain"] and not data["is_auto_deploy_enabled"]
            self.image = data["docker_registry_image_name"]
            self.uuid = "app00001"
            reply = dict(uuid=self.uuid)
        else:
            assert self.uuid and params["uuid"] == self.uuid
            if tool == "manage_env":
                assert params["data"]["value"] == TOKEN
                self.key = True
            if tool == "manage_application":
                self.image = mcp_panel.image(params["data"])
            if tool == "deploy":
                assert params == {"uuid": self.uuid} and not self.running
                self.job = secrets.token_hex(10)
                self.running = int(self.status == "finished")
                reply = dict(ok=True, application_uuid=self.uuid, deployment_uuid=self.job)
            if tool == "control":
                assert params == dict(resource="application", action="stop", confirm=True, uuid=self.uuid)
                self.running = 0
                reply = dict(ok=True, action="stop", uuid=self.uuid)
        self.generation += 1
        if self.lose == tool:
            raise TimeoutError(TOKEN)
        return reply


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.store = Store(root/"state")
        self.signer = root/"outside"
        sp.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.signer], check=True)
        with self.store.lock(create=True):
            self.store.put("owner.pub", self.signer.with_suffix(".pub").read_bytes())
            self.store.put("profile.json", PROFILE)
            self.store.put("variable", TOKEN.encode())
            self.store.put("panel.json", Panel.panel)
        self.panel = Panel()
        self.enterContext(patch.object(app, "Panel", return_value=self.panel))
        self.enterContext(patch.object(mcp_host, "observe", self.panel.observe))

    def call(self, name, **kwargs):
        reply = cli.safe(self.store, "solo_"+name, kwargs)
        self.assertNotIn(TOKEN, json.dumps(reply))
        return reply

    def sign(self, op, suffix=".json"):
        with self.store.lock():
            raw = self.store.read(op+suffix)
            sig = sp.run(["ssh-keygen","-Y","sign","-q","-f",self.signer,"-n",NAMESPACE],
                         input=raw, capture_output=True, check=True).stdout
            self.store.put(op+suffix+".sig", sig)
            return sig

    def do(self, **args):
        doc = self.call("plan", **args)
        self.assertTrue(doc["ok"], doc)
        op = doc["operation"]
        self.sign(op)
        reply = self.call("apply", operation=op)
        self.assertTrue(reply["ok"], reply)
        return self.call("operation", operation=op)

    def test_setup_shows_only_relevant_connections(self):
        for goal, providers in (("ci", ["GitHub"]), ("setup", ["DNS"]), ("poll", ["Coolify"]),
                                ("website", ["DNS"]), ("nat-link", [])):
            info = self.call("start", goal=goal)
            self.assertEqual([x["provider"] for x in info["connections"]], providers)
            self.assertFalse(info["live_probe"])
            self.assertEqual(info["binding"]["server"], PROFILE["server"])

    def test_bad_credential_keeps_working_profile(self):
        from argparse import Namespace
        with self.store.lock():
            self.store.put("coolify.token", b"unchanged")
        args = Namespace(command="connect", panel=Panel.panel["origin"], ca=None)
        with patch.object(cli, "ask", return_value=b"4|" + b"a"*18), \
                patch.object(cli, "Panel", side_effect=Refused("ACCESS_DENIED")):
            with self.assertRaises(Refused):
                cli.cmd(self.store, args)
        self.assertEqual(self.store.read("coolify.token"), b"unchanged")

    def test_runtime_uuid_legacy_and_conflicting_names(self):
        rows = (b'first app00001-one "app00001" ""\nsecond unrelated "" "7"\n'
                b'third app00001-stale "" ""\nfourth other "other" "70"\n')
        with patch.object(mcp_host, "docker", return_value=rows):
            self.assertEqual(list(mcp_host.candidates("app00001", 7)), ["first","second","third"])

    def test_create_resume_noop_upgrade_and_return(self):
        result = self.do()
        self.assertEqual(result["reason_code"], "RUNNING")
        self.assertEqual(result["receipt"]["delivery"], "UNVERIFIED")
        op = result["receipt"]["operation"]
        self.assertTrue(self.call("apply", operation=op)["historical"])
        self.assertEqual(self.call("start")["last_operation"], op)
        self.assertEqual(self.call("plan")["reason_code"], "NO_CHANGE")
        self.assertEqual(self.call("plan", image=B)["reason_code"], "STOP_FIRST")
        self.assertEqual(self.panel.calls, ["create_application", "manage_env", "deploy"])
        self.assertEqual(self.do(action="stop")["reason_code"], "STOPPED")
        self.assertEqual(self.do(image=B)["reason_code"], "RUNNING")
        self.do(action="stop")
        self.assertEqual(self.do(action="rollback")["observation"]["image"], A)

    def test_binding_an_idle_image_does_not_make_it_a_recovery_point(self):
        from types import SimpleNamespace
        p = self.panel
        p.overview = {"projects": [{"uuid": PROFILE["project"]}], "servers": [{"uuid": PROFILE["server"]}]}
        p.uuid, p.image, p.key = "app00001", A, True
        args = SimpleNamespace(**PROFILE, app=p.uuid, ssh_config=None, owner_key=self.signer.with_suffix(".pub"))
        project = {"environments": [{"uuid": PROFILE["environment"]}]}
        with self.store.lock(), patch.object(cli, "Panel", return_value=p), patch.object(p, "call", return_value=project):
            (self.store.path/"profile.json").unlink()
            cli.bind(self.store, args)
            self.assertEqual(self.store.get("binding"), {"uuid": p.uuid})
        p.status = "failed"
        self.assertEqual(self.do(image=B)["reason_code"], "FAILED")
        self.assertEqual(self.call("plan", action="rollback")["reason_code"], "NO_PREVIOUS_IMAGE")

    def test_pending_job_stays_pending_if_the_panel_or_scope_changes(self):
        for action in ("launch", "stop"):
            op = self.call("plan", action=action)["operation"]
            self.sign(op)
            self.assertEqual(self.call("apply", operation=op)["receipt"]["phase"], "WATCH")
            files = [self.store.path/name for name in ("binding", op+".receipt", "active")]
            before = [f.read_bytes() for f in files]
            calls = list(self.panel.calls)
            for attr, value in [("boot","replacement"), ("permissions", ["read"]), ("image",B)]:
                with patch.object(self.panel, attr, value):
                    self.assertEqual(self.call("operation", operation=op)["reason_code"], "CHECK_BINDING")
                    self.assertEqual(self.call("apply", operation=op)["reason_code"], "CHECK_BINDING")
                    self.assertEqual(before, [f.read_bytes() for f in files])
                    self.assertEqual(calls, self.panel.calls)
            self.assertIn(self.call("operation", operation=op)["reason_code"], ["RUNNING", "STOPPED"])

    def test_failed_upgrade_targets_last_known_good(self):
        self.do()
        self.do(action="stop")
        self.panel.status = "failed"
        self.assertEqual(self.do(image=B)["reason_code"], "FAILED")
        self.assertEqual(self.call("plan", action="rollback")["target"], A)

    def test_read_only_denial_subject_capacity_and_queue(self):
        for attr, value, code in [
            ("permissions", ["read"], "CHECK_PROJECT_RIGHTS"), ("can", False, "CHECK_PROJECT_RIGHTS"),
            ("capacity", False, "CHECK_CAPACITY"), ("queue", 1, "WATCH_OPERATION"),
            ("running", 2, "CHECK_RUNTIME")]:
            with patch.object(self.panel, attr, value):
                self.assertEqual(self.call("plan")["reason_code"], code)
        self.assertEqual(self.panel.calls, [])

    def test_absence_role_trigger_and_migration(self):
        for key, value in [("triggers", True), ("triggers", 2), ("role", "ingress"), ("mode","webhook"),
                           ("exclusive", False), ("regions", []), ("migration", True), ("migration", None)]:
            with self.assertRaises(Refused):
                app.validate(dict(PROFILE, **{key: value}))
        self.assertFalse(self.call("plan", image="ghcr.io/example/bot:latest")["ok"])
        self.assertFalse(self.call("plan", image="ghcr.io/other/bot@sha256:"+"e"*64)["ok"])

    def test_no_authority_from_agent_or_older_approval(self):
        first = self.call("plan")["operation"]
        self.assertFalse(self.call("apply", operation=first, approved=True)["ok"])
        self.assertEqual(self.call("apply", operation=first)["reason_code"], "OWNER_SIGNATURE_REQUIRED")
        self.sign(first)
        new = self.call("plan")["operation"]
        self.assertEqual(self.call("apply", operation=first)["reason_code"], "REVOKED")
        with self.store.lock():
            self.store.put(new+".json.sig", self.store.read(first+".json.sig"))
        self.assertEqual(self.call("apply", operation=new)["reason_code"], "INVALID_SIGNATURE")
        self.sign(new)
        with patch("scripts.mcp_store.now", return_value=self.store.plan(new)["expires"]):
            self.assertEqual(self.call("apply", operation=new)["reason_code"], "EXPIRED")
        self.panel.generation += 1
        self.assertEqual(self.call("apply", operation=new)["reason_code"], "REPLAN")
        with self.store.lock():
            self.store.put(new+".revoked", {})
        self.assertEqual(self.call("apply", operation=new)["reason_code"], "REVOKED")
        self.assertEqual(self.panel.calls, [])

    def test_every_lost_reply_is_read_only_on_replay(self):
        for tool in ("create_application","manage_env","deploy","control","manage_application"):
            with self.subTest(tool=tool), tempfile.TemporaryDirectory() as path:
                old = self.store
                self.store = Store(Path(path).resolve()/"state")
                with self.store.lock(create=True):
                    for key in ("owner.pub","profile.json","variable","panel.json"):
                        self.store.put(key, old.read(key))
                self.panel.__init__()
                for field in ("uuid","image","key","job","running","generation","lose"):
                    setattr(self.panel, field, getattr(Panel,field))
                if tool in ("control","manage_application"):
                    self.do()
                if tool == "manage_application":
                    self.do(action="stop")
                self.panel.lose = tool
                result = self.do(action="stop" if tool == "control" else "launch", image=B) if tool != "control" else self.do(action="stop")
                self.assertEqual(result["reason_code"], "RECONCILE_ONLY")
                op = result["receipt"]["operation"]
                calls = self.panel.calls.copy()
                self.assertFalse(self.call("plan")["ok"])
                self.assertEqual(self.call("apply", operation=op)["reason_code"], "RECONCILE_ONLY")
                self.assertEqual(self.panel.calls, calls)
                self.panel.running = 0
                with self.store.lock():
                    app.review_partial(self.store, op)
                sig = self.sign(op, ".close.json")
                with self.store.lock():
                    self.assertEqual(app.review_partial(self.store,op,sig)["reason_code"], "REVIEWED")
                self.assertEqual(self.panel.calls, calls)
                self.assertTrue(self.call("plan")["ok"])
                self.store = old

    def test_expiry_during_manual_close_and_runtime_drift(self):
        op = self.call("plan")["operation"]
        self.sign(op)
        self.call("apply", operation=op)
        self.panel.runtime = False
        writes = list(self.panel.calls)
        for action in ("apply", "operation"):
            self.assertEqual(self.call(action, operation=op)["reason_code"], "CHECK_RUNTIME")
        self.panel.running = 0  # manual intervention
        with self.store.lock():
            review = app.review_partial(self.store, op)
        sig = self.sign(op, ".close.json")
        verify = self.store.verify
        with self.store.lock(), patch.object(app, "now", return_value=review["issued"]) as clock:
            def slow_verify(card, value):
                verify(card, value)
                clock.return_value = review["expires"]
            with patch.object(self.store, "verify", slow_verify), self.assertRaisesRegex(Refused, "EXPIRED"):
                app.review_partial(self.store, op, sig)
            self.assertEqual(self.store.active()["phase"], "WATCH")
            self.assertFalse(self.store.exists(op+".revoked"))
        self.assertEqual(self.panel.calls, writes)

    def test_expiry_during_durable_intent_does_not_dispatch(self):
        op = self.call("plan")["operation"]
        card = self.store.plan(op)
        self.sign(op)
        persist = app.persist
        with patch("scripts.mcp_store.now", return_value=card["issued"]) as clock:
            def slow_sync(store, row, phase, **fields):
                persist(store, row, phase, **fields)
                clock.return_value = card["expires"]
            with patch.object(app, "persist", slow_sync):
                self.assertEqual(self.call("apply", operation=op)["reason_code"], "RECONCILE_ONLY")
        self.assertEqual(self.call("apply", operation=op)["reason_code"], "RECONCILE_ONLY")
        self.assertFalse(self.panel.calls)

    def test_lock_crash_after_final_receipt(self):
        with self.store.lock():
            self.assertEqual(self.call("plan")["reason_code"], "OPERATION_ACTIVE")
        op = self.call("plan")["operation"]
        self.sign(op)
        self.call("apply", operation=op)
        original = self.store.put
        def put(name, value):
            if name == "active":
                raise OSError()
            original(name, value)
        with patch.object(self.store, "put", put):
            self.assertFalse(self.call("operation", operation=op)["ok"])
        self.assertTrue(self.call("apply", operation=op)["historical"])
        self.assertEqual(self.call("plan")["reason_code"], "NO_CHANGE")

    def test_symlink_and_world_readable_refused(self):
        secret = self.store.path / "variable"
        secret.chmod(0o644)
        self.assertFalse(self.call("plan")["ok"])
        secret.unlink()
        secret.symlink_to(self.signer)
        self.assertFalse(self.call("plan")["ok"])
        self.assertFalse(self.panel.calls)


class Discovery(unittest.TestCase):
    def test_stdio_protocol_and_new_client(self):
        with tempfile.TemporaryDirectory() as folder:
            stream = cli.Protocol(Store(Path(folder)/"missing"))
            def rpc(method, **params):
                return stream.handle(dict(id=1, method=method, jsonrpc="2.0", params=params))
            self.assertIn("error", rpc("tools/list"))
            rpc("initialize", protocolVersion="2025-11-25")
            stream.handle(dict(method="notifications/initialized", jsonrpc="2.0"))
            self.assertEqual(len(rpc("tools/list")["result"]["tools"]), 6)
            for goal in app.GOALS:
                out = rpc("tools/call", name="solo_start", arguments=dict(goal=goal))
                result = out["result"]["structuredContent"]
                self.assertEqual(result["authority"],"NONE")
                self.assertEqual(result["public_endpoint_required"], goal in ("setup", "webhook", "website"))
            bad = rpc("tools/call",name="solo_apply",arguments=dict(token=TOKEN))
            self.assertTrue(bad["result"]["isError"])
            self.assertNotIn(TOKEN, json.dumps(bad))
            self.assertFalse((Path(folder)/"missing").exists())

    def test_invalid_wire(self):
        for url in ["http://panel.test","https://user@panel.test","https://panel.test/mcp","https://panel.test/?x"]:
            with self.assertRaises(Refused):
                mcp_panel.endpoint(url)
        with self.assertRaises(Refused):
            decode(b'{"id":2,"id":2}')
        with self.assertRaises(Refused):
            decode(b'{"x": NaN}')

    def test_provider_evidence(self):
        p = dict(provider="github",run="3",repo="example/bot",repo_id="1",workflow="9",commit="a"*40,branch="main")
        row = dict(id=3, repository=dict(full_name=p["repo"],id=1),head_repository=dict(id=1),workflow_id=9,
                   head_sha=p["commit"],event="push",head_branch="main",status="completed",conclusion="success")
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            with patch.object(mcp_providers, "request", return_value=({},row)):
                self.assertEqual(mcp_providers.verify(store,p)["result"], "CI_PASSED")
                row["head_repository"]["id"] = 2
                with self.assertRaises(Refused):
                    mcp_providers.verify(store,p)
            dns = dict(provider="cloudflare", zone="0"*32,hostname="bot.example.test",expected="192.0.2.1",proxied=True)
            data = dict(success=True, result_info={"total_count":1},
                        result=[dict(name=dns["hostname"],content=dns["expected"],type="A",proxied=True)])
            with patch.object(mcp_providers,"request",return_value=({},data)), patch.object(store,"exists",return_value=True), \
                 patch.object(store,"read",return_value=TOKEN.encode()):
                self.assertEqual(mcp_providers.verify(store,dns)["result"], "RECORD_MATCH")
                data["result_info"]["total_count"] = 2
                with self.assertRaises(Refused):
                    mcp_providers.verify(store,dns)
