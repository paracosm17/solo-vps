"""Exercise the public entry point, including a copy of the small controller without site packages."""
from argparse import Namespace
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import agent_guide, operator_bootstrap as bundle, operator_next as guide, operator_queries
from scripts import operator_notes
from tests.test_receipts import PANEL, MOVE

ROOT = Path(__file__).resolve().parents[1]


def run(*args, home=ROOT, data=b"", bare=True):
    params = ["/usr/bin/python3", "-IBS" if bare else "-IB", str(home / "bin/solo-vps"), *args]
    proc = subprocess.run(params, input=data, timeout=15, capture_output=True,
                          env={"LANG":"C", "HOME":"/nonexistent", "PATH":"/usr/bin:/bin"}, cwd="/")
    if proc.returncode not in (0, 2) or proc.stderr or not proc.stdout.endswith(b"\n") or proc.stdout.count(b"\n") != 1:
        raise AssertionError((proc.returncode, len(proc.stdout), len(proc.stderr)))
    result = json.loads(proc.stdout)
    if result["exit_code"] != proc.returncode or result["request_ok"] is not (proc.returncode == 0):
        raise AssertionError("return code mismatch")
    return result


class Orientation(unittest.TestCase):
    def check(self, doc, reason, ok=True):
        self.assertEqual((doc["schema"], doc["reason_code"]), ("solo-vps.orientation.v1", reason))
        self.assertIs(doc["request_ok"], ok)
        self.assertEqual(doc["authority"], "NONE")
        self.assertEqual(doc["changes"], 0)
        self.assertTrue(doc["requires_owner"] and doc["read_only"])
        self.assertFalse(doc["executable"] or doc["live_probe"])
        self.assertEqual(doc["runtime"], "UNKNOWN")
        self.assertLess(len(json.dumps(doc)), 1024)
        if doc.get("help_argv"):
            self.assertEqual(doc["help_argv"][-1], "--help")
        return doc

    def offer(self, src, *, fail=False, home=ROOT):
        result = run("agent", "--result", "-", data=src if isinstance(src, bytes) else json.dumps(src).encode(), home=home)
        return self.check(result, "CHECK_RECEIPT" if fail else "SNAPSHOT_ONLY", not fail)

    def verify_help(self, home, info):
        command = info["help_argv"]
        self.assertEqual((command[0], command[-1]), ("solo-vps", "--help"))
        self.assertTrue(all(arg.isalpha() or arg == "nat-link" for arg in command[1:-1]))
        result = subprocess.run(["/usr/bin/python3", "-IBS",
                                 str(home / "bin/solo-vps"), *command[1:]],
                                env={"LANG": "C", "HOME": "/nonexistent", "PATH": "/usr/bin:/bin"},
                                capture_output=True, cwd="/", timeout=15)
        self.assertEqual((result.returncode, result.stderr), (0, b""), command)
        self.assertIn("Вызов:", result.stdout.decode(), command)
        self.assertIn("Проект студии смысла.нет", result.stdout.decode(), command)

    def test_help_languages_and_machine_contract(self):
        def invoke(lang, *args):
            env = {"LANG": "C", "HOME": "/nonexistent", "PATH": "/usr/bin:/bin"}
            if lang:
                env["SOLO_VPS_LANG"] = lang
            return subprocess.run(["/usr/bin/python3", "-IBS", str(ROOT / "bin/solo-vps"), *args],
                                  env=env, capture_output=True, cwd="/", timeout=15)

        saved = invoke(None, "agent", "--task", "worker")
        self.assertEqual(saved.returncode, 0)
        self.assertEqual(saved.stderr, b"")
        languages = (
            ("ru", "Проект студии смысла.нет", "Автономная справка", "Проверьте параметры"),
            ("en", "A project by smisla.net studio", "Offline guide", "Invalid move arguments"),
            ("zh-CN", "smisla.net 工作室出品", "离线指引", "迁移参数无效"),
        )
        for lang, credit, label, message in languages:
            with self.subTest(lang=lang):
                for args in (("--help",), ("agent", "--help"), ("autopilot", "maintenance", "--help"),
                             ("charts", "apply", "--help")):
                    cli = invoke(lang, *args)
                    self.assertEqual((cli.returncode, cli.stderr), (0, b""))
                    help_text = " ".join(cli.stdout.decode().split())
                    self.assertIn(credit, help_text)
                    self.assertIn("https://smisla.net/", help_text)
                    if args[0] == "charts":
                        self.assertIn("--confirm-absent", help_text)
                        self.assertIn({"ru": "владелец подтвердил отсутствие", "en": "owner confirms",
                                       "zh-CN": "所有者已确认"}[lang], help_text)
                    if args[0] == "agent":
                        self.assertIn(label, help_text)
                        self.assertIn("--result", help_text)
                invalid = invoke(lang, "move", "--private-placeholder")
                self.assertEqual((invalid.returncode, invalid.stdout), (2, b""))
                self.assertIn(message, invalid.stderr.decode())
                self.assertNotIn(b"private-placeholder", invalid.stderr)
                self.assertEqual(invoke(lang, "agent", "--task", "worker").stdout, saved.stdout)
                invalid = invoke(lang, "agent", "--private-placeholder")
                self.assertEqual((invalid.returncode, invalid.stderr), (2, b""))
                self.assertEqual(json.loads(invalid.stdout)["reason_code"], "BAD_ARGUMENTS")
                self.assertNotIn(b"private-placeholder", invalid.stdout)
        self.assertEqual(invoke("unknown", "agent", "--help").stdout, invoke(None, "agent", "--help").stdout)

    def test_no_account_or_yaml(self):
        doc = self.check(run("agent"), "OFFLINE")
        self.assertEqual(doc["layout"], "SOURCE")
        self.assertEqual(doc["release"], "v2.4.1")
        self.assertEqual(doc["tasks"], list(guide.TOPICS))
        self.assertEqual(doc["infrastructure"], "/etc/solo-vps/INFRA.md")
        self.assertEqual(doc, run("agent", "--json"))
        for name in doc["tasks"]:
            info = self.check(run("agent", "--task", name), "TASK_GUIDE")
            self.assertEqual(info["task"], name)
            self.assertEqual(info["full_source_required"], name in doc["full_source_tasks"])
            self.assertIsInstance(info["help_argv"], list)
            self.verify_help(ROOT, info)

    def test_charts_reading_is_never_backup_or_live_proof(self):
        common = dict(schema="solo-vps.charts.v1", exit_code=0, request_ok=True, changes=0,
                      live_probe=True, offsite="UNCHECKED")
        peer = dict(common, node="private-label", latest_ms=1800000000000)
        site = dict(peer, recent=4, plan_id="f"*64)
        for doc in (
            dict(common, reason_code="LOCAL_CHARTS", first=20, second=22, matched=22,
                 archive_pairs=30, step_seconds=10, history_days=7),
            dict(peer, reason_code="CHARTS_VERIFIED", first=21, second=25),
            dict(site, reason_code="RECEIVING", starred=True),
            dict(site, reason_code="SENDING", inbound_ports=0),
        ):
            hint = self.offer(doc)
            self.assertEqual(hint["check"], "VERIFY_CHART_BACKUP")
            self.assertEqual(hint["task"], "charts")
            self.assertEqual(hint["freshness"], "UNKNOWN")
            self.assertNotIn("private-label", json.dumps(hint))
            self.assertNotIn("f"*64, json.dumps(hint))
            self.assertIsNone(hint["simulated"])
            self.offer(dict(doc, offsite="VERIFIED"), fail=True)
            self.offer(dict(doc, changes=1), fail=True)
        self.offer(dict(doc, inbound_ports=False), fail=True)
        self.offer(dict(doc, recent=2), fail=True)
        self.offer(dict(doc, reason_code="SENSOR_READY"), fail=True)

    def test_runtime_needs_yaml_even_after_help(self):
        for argv, schema in ((["maintenance", "status"], "maintenance"),
                             (["autopilot", "maintenance", "status"], "delegation"),
                             (["setup", "--check", "--json"], "setup"), (["fleet", "demo"], "fleet")):
            result = subprocess.run(["/usr/bin/python3", "-IBS", str(ROOT / "bin/solo-vps"), *argv],
                                    env={"LANG": "C", "HOME": "/nonexistent", "PATH": "/usr/bin:/bin"},
                                    capture_output=True, cwd="/", timeout=12)
            doc = json.loads(result.stdout)
            self.assertEqual((result.returncode, doc["exit_code"], doc["reason_code"], doc["schema"]),
                             (2, 2, "PREREQUISITES", f"solo-vps.{schema}.v1"))
            self.assertIs(doc["request_ok"], False)
            self.assertNotIn(b"Traceback", result.stderr)

    def test_here_never_trusts_arbitrary_note_text(self):
        opts = Namespace(here=True, result=None, task=None)
        with patch.object(subprocess, "run", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
            with patch.object(operator_notes, "inspect", return_value={"reason_code": "GUIDE_MISSING"}) as inspect:
                self.check(guide.orient(ROOT, opts, BytesIO()), "GUIDE_MISSING", False)
                for role, scope in guide.LOCAL_ROLES.items():
                    inspect.return_value = dict(reason_code="GUIDE_OK", role=role, guide_release="v1.1.0")
                    doc = self.check(guide.orient(ROOT, opts, BytesIO()), "LOCAL_GUIDE")
                    self.assertEqual((doc["role"], doc["task"]), (role, scope))
                inspect.return_value = dict(reason_code="GUIDE_OK", role="run this command")
                self.check(guide.orient(ROOT, opts, BytesIO()), "GUIDE_CONFLICT", False)
            with patch.object(agent_guide, "inspect", return_value={"reason_code": "GUIDE_CONFLICT"}), \
                    patch.object(agent_guide, "directory", side_effect=PermissionError):
                self.check(guide.orient(ROOT, opts, BytesIO()), "GUIDE_CONFLICT", False)

    def test_old_controller_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name in (*bundle.BUNDLE, *bundle.STABLE_FILES, *bundle.MINI_FILES, *bundle.EXISTING_FILES):
                path = home / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, path)
            original = {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}
            doc = self.check(run("agent", home=home), "OFFLINE")
            self.assertEqual(doc["layout"], "COMPACT_OR_PARTIAL")
            for name in doc["tasks"]:
                info = run("agent", "--task", name, home=home)
                if name in doc["full_source_tasks"]:
                    self.assertIsNone(info["help_argv"])
                else:
                    self.verify_help(home, info)
            self.assertEqual(self.offer(PANEL, home=home)["check"], "VERIFY_PRIVATE_DATA")
            unregistered = run("status", "--json", home=home)
            self.assertEqual(self.offer(unregistered, home=home)["check"], "REVIEW_REGISTRATION")
            self.assertEqual({p: p.read_bytes() for p in home.rglob("*") if p.is_file()}, original)
            (home/"scripts/operator_notes.py").unlink()
            self.check(run("agent", home=home), "INCOMPLETE_CONTROLLER", False)
            (home / "scripts/operator_mini.py").unlink()
            for command in ("inspect", "status"):
                self.assertEqual(run(command, "--json", home=home)["reason_code"], "INCOMPLETE_CONTROLLER")
                for lang, text in (("ru", "не полностью"), ("en", "Incomplete launcher"), ("zh-CN", "客户端不完整")):
                    result = subprocess.run(
                        ["/usr/bin/python3", "-IBS", str(home / "bin/solo-vps"), command],
                        env={"LANG": "C", "HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "SOLO_VPS_LANG": lang},
                        cwd="/", timeout=15, capture_output=True,
                    )
                    self.assertEqual((result.returncode, result.stdout), (2, b""))
                    self.assertIn(text, result.stderr.decode())
                    self.assertIn(b"bin/solo-vps install --fetch --tag v2.4.1 --commit SHA", result.stderr)
                    self.assertNotIn(b"v1 checkout", result.stderr)


    def test_role_and_snapshot(self):
        doc = self.offer(PANEL)
        self.assertNotIn(PANEL["operation"], json.dumps(doc))
        self.assertEqual(doc["task"], "rebuild")
        self.assertIsNone(doc["simulated"])
        self.assertEqual(doc["freshness"], "UNKNOWN")
        self.assertIs(self.offer(MOVE)["simulated"], True)
        self.offer(dict(PANEL, public_handoff=True), fail=True)
        for code in ("OK", "PENDING_OPERATION", "AUDIT_FAILED", "NOT_REGISTERED", "RESERVATION_UNKNOWN"):
            brief = guide.agent_brief(guide.diagnosis(operator_queries.response("next", code, ok=code == "OK")))
            answer = self.offer(brief)
            self.assertEqual(answer["task"], "single")
            self.assertIsNone(answer["simulated"])
            self.assertEqual(answer["source_reason"], code)
            self.assertIs(answer["source_request_ok"], code == "OK")
            self.assertNotIn("read_argv", answer)
            self.offer(dict(brief, read_argv=["solo-vps", "update", "--approve-plan"]), fail=True)

    def test_existing_fleet_and_placement(self):
        for command, name in (("fleet", "existing"), ("advisor", "advisor")):
            example = run(command, "demo", bare=False)
            doc = self.offer(example)
            self.assertEqual((doc["task"], doc["check"], doc["simulated"]), (name, "REVIEW_SAMPLE", True))
            self.offer(dict(example, authority="STAFF"), fail=True)
            self.offer(dict(example, live_probe=True), fail=True)
            self.offer(dict(example, snapshot_only=False), fail=True)
        from scripts.operator_fleet import demo, inspect
        packet = demo()
        for row in packet.values():
            row["source"] = "REPORTED"
        _, saved = inspect(packet)
        fields, _ = inspect(packet, saved)
        report = dict(schema="solo-vps.fleet.v1", request_ok=True, registration_plan=saved["accepted"], **fields)
        self.assertEqual(self.offer(report)["check"], "REFRESH_OWNER_REPORTS")
        self.offer(dict(report, backup_checks=0), fail=True)
        self.offer(dict(report, projects=0), fail=True)
        self.offer(dict(report, applications=100001), fail=True)
        for panel in (True, "UNKNOWN", "4.7.11", "owner"):
            self.offer(dict(report, versions=dict(report["versions"], coolify=panel)), fail=True)
        report["age_seconds"]["routes"] = 901
        self.offer(report, fail=True)
        expired = dict(report, request_ok=False, exit_code=2, gaps=["routes.stale"], reason_code="STALE",
                       next_action="REFRESH_EVIDENCE")
        self.assertFalse(self.offer(expired)["source_request_ok"])
        actual = dict(example, source="OWNER")
        actual["reason_code"] = actual.pop("outcome")
        self.assertEqual(self.offer(actual)["check"], "REFRESH_MEASUREMENTS")
        self.offer(dict(actual, recommended="front"), fail=True)
        self.offer(dict(actual, changes=1), fail=True)
        self.offer(dict(actual, currency=22), fail=True)
        self.offer(dict(actual, measured=0), fail=True)
        winner = next(n for n in actual["nodes"] if n["eligible"])
        for key, value in (("attempts", 0), ("errors", 1), ("monthly", True), ("remaining", {}), ("p95_ms", 0)):
            with patch.dict(winner, {key: value}):
                self.offer(actual, fail=True)
        del winner["transfer"]
        self.offer(actual, fail=True)

    def test_untrusted_fields_are_not_echoed(self):
        for raw in (b"{", b"\xff", b"", b"[]", b'{"schema":"a","schema":2}', b"5.0", b"NaN",
                    b" "*65537, b"["*2500+b"]"*2500, b"{}\n{}", b'{"secret":"do-not-write"}'):
            self.assertNotIn("do-not-write", str(self.offer(raw, fail=True)))
        for args in (["--task", "do-not-write"], ["--task", "single", "--here"],
                     ["--result", "/do-not-write"], ["--her"], ["--apply"]):
            self.assertNotIn("do-not-write", str(self.check(run("agent", *args), "BAD_ARGUMENTS", False)))


    def test_role_counts_never_grant_panel_access(self):
        example = run("nodes", "demo", bare=False)
        sample = self.offer(example)
        expected = dict(groups=2, controller=1, ingress=1, worker=1, planned=1, pending=None, registered_workers=None, absent_workers=None,
                        panel_unavailable=None)
        self.assertEqual((sample["inventory"], sample["task"], sample["check"]), (expected, "nodes", "REVIEW_SAMPLE"))
        declared = dict(example, reason_code="DECLARED", pending=True)
        self.assertIs(sample["simulated"], True)
        self.assertIsNone(self.offer(declared)["simulated"])
        self.assertEqual(self.offer(declared)["check"], "REVIEW_PENDING_REGISTRATION")
        self.assertIsNone(self.offer(declared)["inventory"]["registered_workers"])
        self.offer(dict(declared, pending=1), fail=True)
        self.offer(dict(declared, nodes=example["nodes"] * 2), fail=True)
        self.offer(dict(declared, live_probe=True), fail=True)
        live = dict(example, reason_code="OBSERVED", live_probe=True)
        by_role = {n["role"]: n for n in live["nodes"]}
        by_role["controller"].update(panel="CONTROLLER", usable=True, reachable=True)
        worker = by_role["worker"]
        worker.update(panel="ABSENT")
        self.assertEqual(self.offer(live)["inventory"]["registered_workers"], 0)
        self.assertEqual(self.offer(live)["inventory"]["absent_workers"], 1)
        self.assertEqual(self.offer(live)["check"], "CHECK_WORKER_REGISTRATION")
        worker.update(panel="REGISTERED", usable=False, reachable=True, name="private-name", cluster="private-group")
        answer = self.offer(live)
        self.assertIsNone(answer["simulated"])
        self.assertEqual(answer["inventory"], dict(expected, groups=3, pending=False, registered_workers=1, absent_workers=0,
                                                   panel_unavailable=1))
        self.assertEqual(answer["check"], "REVIEW_UNAVAILABLE_SERVERS")
        self.assertNotIn("private", json.dumps(answer))
        self.assertEqual(answer["runtime"], "UNKNOWN")
        worker.update(panel="RECEIPT_PENDING")
        self.offer(live, fail=True)
        pending = dict(live, reason_code="RECEIPT_PENDING", request_ok=False, exit_code=2)
        review = self.offer(pending)
        self.assertIsNone(review["simulated"])
        self.assertEqual(review["check"], "REVIEW_PENDING_REGISTRATION")
        self.assertFalse(review["source_request_ok"])
        self.assertEqual(review["inventory"]["registered_workers"], 0)
        self.assertEqual(review["inventory"]["absent_workers"], 0)
        self.offer(dict(pending, nodes=pending["nodes"] + [dict(worker, name="second")]), fail=True)
        worker.update(ip="private")
        self.offer(pending, fail=True)
        del worker["ip"]
        by_role["ingress"].update(panel="REGISTERED", usable=True, reachable=True)
        self.offer(pending, fail=True)

    def test_lost_registration_and_missing_receipt(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from scripts.existing_common import reply
        from tests.test_nodes import Nodes
        fixture = Nodes("test_missing_result")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.api.fail = "before"
        for command in (fixture.apply, lambda: fixture.call("status")):
            output = StringIO()
            with redirect_stdout(output):
                reply("nodes", command)
            failure = json.loads(output.getvalue())
            result = self.offer(failure)
            self.assertFalse(result["source_request_ok"])
            self.assertIsNone(result["inventory"])
            self.assertEqual(result["source_reason"], "OUTCOME_UNKNOWN")
            self.assertEqual(result["check"], "REVIEW_PENDING_REGISTRATION")
        self.assertEqual(fixture.api.posts, 1)
        for code in ("JOURNAL_MISSING", "JOURNAL_INVALID", "PANEL_UNAVAILABLE", "PANEL_REFUSED",
                     "PANEL_TIMEOUT", "OPERATION_ACTIVE"):
            self.assertIsNone(self.offer(dict(failure, reason_code=code))["inventory"])
        for reason in ("MEMBERSHIP_DRIFT", "SERVER_DRIFT", "PANEL_CHANGED", "UNMANAGED_SERVERS",
                       "UNOWNED_SERVER", "WORKER_HOST_CHANGED", "CONTROLLER_HOST_CHANGED"):
            row = self.offer(dict(failure, reason_code=reason))
            self.assertEqual(row["check"], "REVIEW_MEMBERSHIP")
            self.assertIsNone(row["inventory"])
            self.assertFalse(row["source_request_ok"])
        for fields in (dict(request_ok=True, exit_code=0), dict(reason_code="raw-input"), dict(nodes=[])):
            self.offer(dict(failure, **fields), fail=True)

    def test_single_from_registered_status_and_actual_unregistered_client(self):
        from scripts.operator_observation import unavailable_observation
        from tests.test_operator_versions import fixture, NOW
        from datetime import timedelta
        sample = run("status", "--json")
        self.assertEqual(self.offer(sample)["source_reason"], "NOT_REGISTERED")
        self.assertFalse(self.offer(sample)["source_request_ok"])
        self.offer(dict(sample, node_guide=dict(sample["node_guide"], guide_version=True)), fail=True)
        self.offer(dict(sample, reason_code="OK", request_ok=True, exit_code=0, next_action="NONE"), fail=True)
        release, manifest, _, live = fixture(9)
        live["checks"] = dict(passed=["managed_marker", "target_operation_guard",
                                      "coolify_container", "traefik_container"], failed=[], skipped=["audit"])
        live["target_operation"] = {"state": "empty"}

        def actual(info=live, phase=None, now=NOW):
            result = operator_queries.status_response(release, manifest, info, phase, allow_stable=True, now=now)
            result["node_guide"] = agent_guide.reference()
            return json.loads(operator_queries.query_output(result, issue=False))

        ok = actual()
        history = operator_queries.history_response(("legacy.md", None))
        previous = guide.agent_brief(guide.diagnosis(guide.next_response(ok, history), ok))
        review = self.offer(previous)
        self.assertEqual((review["source_reason"], review["check"]), ("MARKDOWN_ONLY", "READ_MARKDOWN"))
        self.assertFalse(review["source_request_ok"])
        answer = self.offer(ok)
        self.assertEqual((answer["check"], answer["source_reason"]), ("RECHECK_CURRENT_HOST", "OK"))
        self.assertNotIn(release["commit"], json.dumps(answer))
        self.assertEqual(self.offer(actual(phase="checkpoint"))["check"], "REVIEW_OPERATION")
        self.assertEqual(self.offer(actual(now=NOW + timedelta(days=1)))["source_reason"], "STALE_OBSERVATION")
        self.assertEqual(self.offer(actual(unavailable_observation("Target observation timed out.")))["source_reason"], "OBSERVATION_UNAVAILABLE")
        live.update(stable="verified", managed_version="4.7.13")
        live["runtime"].update(observed_coolify="4.7.13")
        stable = actual()
        self.assertEqual(stable["channel"], "stable")
        self.assertTrue(self.offer(stable)["source_request_ok"])
        from scripts.operator_versions import OBSERVED_PROXIES
        for version, (index, config) in OBSERVED_PROXIES.items():
            with patch.dict(live["runtime"]["traefik"], observed_version=version, digest=index, image_id=config):
                observed = actual()
                self.assertEqual(observed["traefik"]["observed"], version)
                self.assertTrue(self.offer(observed)["source_request_ok"])
        for change in ({"expected": "3.7.15"}, {"observed": "3.9.0"}, {"observed": "1.2.3", "expected": "1.2.3"}):
            self.offer(dict(stable, traefik=dict(stable["traefik"], **change)), fail=True)
        with patch.dict(release, tag="1.2.3"):
            self.assertTrue(self.offer(actual())["source_request_ok"])
        stale = actual(now=NOW + timedelta(days=1))
        self.offer(dict(stale, coolify=dict(stale["coolify"], observed=None)), fail=True)
        for invalid in (dict(observed_at="2026-02-30T12:00:00Z"), dict(source=dict(stable["source"], tag="v1.01.0")),
                        dict(reservation="active"), dict(drift=["traefik"]), dict(next_action="custom"),
                        dict(checks=dict(stable["checks"], skipped=["audit", "target_operation_guard"])),
                        dict(coolify=dict(stable["coolify"], health="unknown")), dict(pending_phase="checkpoint"),
                        dict(source=dict(stable["source"], verified=False)), dict(warnings=["hidden"])):
            self.offer(dict(stable, **invalid), fail=True)

    def test_worker_producer_phases(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from scripts import existing_common, worker_target
        from tests.test_worker import JournalTests

        identity = worker_target.identity
        fixture = JournalTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()

        def status():
            out = StringIO()
            with redirect_stdout(out):
                existing_common.reply("worker", lambda: fixture.request(stage="status"))
            return json.loads(out.getvalue())

        def managed(profile, phase, connection):
            access = {"READY": "PRIVATE_LISTENER", "PAUSED": "PAUSED", "RETIRED": "REVOKED"}[phase]
            return dict(docker="29.4", compose="v5", panel_access=access, panel_registration="UNKNOWN",
                        backup="UNKNOWN", containers=0, reboot_required=False, pointer_warning=True)

        self.assertEqual(self.offer(status())["worker"]["phase"], "FRESH")
        release = {"ID": "ubuntu", "VERSION_ID": "24.04"}
        with patch.object(worker_target, "identity", identity), patch.object(worker_target.os, "geteuid", return_value=0), \
                patch.object(worker_target.platform, "freedesktop_os_release", return_value=release), \
                patch.object(worker_target.platform, "machine", return_value="x86_64"), \
                patch.object(Path, "read_text", side_effect=["a"*32, "b"*36, fixture.args["profile"]["ssh_host_key"]]) as read:
            self.assertEqual(self.offer(status())["source_reason"], "UNSUPPORTED_HOST")
            read.assert_not_called()
            release["VERSION_CODENAME"] = "noble"
            failed = status()
        rejected = self.offer(failed)
        self.assertEqual(rejected["source_reason"], "ACCESS_PORT")
        self.assertIsNone(rejected["worker"])
        self.assertFalse(rejected["source_request_ok"])
        worker_target.managed.side_effect = managed
        for action in ("prepare", "secure", "pause", "unpause", "retire"):
            fixture.args["stage"] = action
            fixture.claim()
            row = status()
            seen = self.offer(row)
            self.assertIsNone(seen["simulated"])
            self.assertFalse(seen["source_request_ok"])
            self.assertEqual(seen["check"], "REVIEW_WORKER_OPERATION")
            self.assertEqual(seen["worker"]["pending"], action)
            self.assertNotIn("restart_needed", seen["worker"])
            self.offer(dict(row, pending="other"), fail=True)
            fixture.request("finish")
            live = status()
            result = self.offer(live)
            self.assertNotIn(live["cluster"], json.dumps(result))
            self.assertEqual(result["worker"]["phase"], live["phase"])
            self.assertEqual(result["worker"]["panel_registration"], "UNKNOWN")
            self.offer(dict(live, changes=1), fail=True)
        for failure in ("FILTER_DRIFT", "CONFIG_DRIFT", "HOST_IDENTITY", "SSH_DRIFT"):
            worker_target.managed.side_effect = existing_common.Stop(failure)
            halted = self.offer(status())
            self.assertEqual(halted["source_reason"], failure)
            self.assertFalse(halted["source_request_ok"])
            self.assertIsNone(halted["worker"])
        self.assertTrue(result["worker"]["pointer_warning"])
        self.assertEqual(result["check"], "VERIFY_REVOKED_ACCESS")
        for extra in ({"panel_access": "PRIVATE_LISTENER"}, {"containers": 1}, {"panel_registration": "OK"},
                      {"backup": "OK"}, {"cluster": "foreign/path"}, {"node": "unsafe\n"},
                      {"pointer_warning": 1}, {"pending": "unpause"}, {"guide_version": True}):
            self.offer(dict(live, **extra), fail=True)

    def test_mini_producer_and_partial_member(self):
        from contextlib import contextmanager, redirect_stdout
        from io import StringIO
        from scripts import operator_mini as mini
        from tests.test_mini import ReplayTests

        fixture = ReplayTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        args = Namespace(action="status", profile=None, operation=None, approve_plan=None)

        def read():
            out = StringIO()
            with redirect_stdout(out):
                mini.command(args)
            return json.loads(out.getvalue())

        def cut(position, when):
            if (position, when) == (5, "committed"):
                raise InterruptedError()

        original = mini.connection

        @contextmanager
        def partial(role, *rest):
            if role == "ingress":
                raise mini.Blocked(failure)
            with original(role, *rest) as session:
                yield session

        first = self.offer(read())
        self.assertFalse(first["source_request_ok"])
        self.assertEqual(first["mini"]["completed"], 0)
        with self.assertRaises(InterruptedError):
            mini.execute(None, "apply", fixture.plan, hook=cut)
        stopped = read()
        self.assertEqual(self.offer(stopped)["check"], "REVIEW_MINI_OPERATION")
        self.offer(dict(stopped, changes=0), fail=True)
        self.offer(dict(stopped, read_only=False), fail=True)
        with patch.object(mini, "connection", partial):
            for failure in ("GUIDE_CONFLICT", "GUARD_CONFLICT", "DEPENDENCY_DRIFT", "PLATFORM_HEALTH",
                            "NODE_TIMEOUT", "NODE_UNAVAILABLE"):
                row = read()
                rec = self.offer(row)
                self.assertTrue(rec["mini"]["prod_only"])
                self.assertEqual(rec["source_reason"], failure)
            projected = self.offer(row)
            self.assertEqual(projected["check"], "RECHECK_BOTH_MEMBERS")
            self.assertTrue(projected["mini"]["prod_only"])
            self.assertIsNone(projected["mini"]["pointer_warning"])
            self.assertNotIn(row["operation"], json.dumps(projected))
            self.offer(dict(row, completed=8), fail=True)
            self.offer(dict(row, next_action="RESUME"), fail=True)
        fixture.leaf = "renewed"
        renewed = read()
        self.assertEqual(self.offer(renewed)["source_reason"], "REAPPROVE_CERT")
        mini.execute(None, "reapprove", stopped["operation"], reapprove=renewed["plan_id"])
        mini.execute(None, "resume", stopped["operation"])
        complete = read()
        self.assertEqual(self.offer(complete)["mini"]["completed"], 8)
        with patch.object(mini, "connection", partial):
            for failure in ("NODE_UNAVAILABLE", "NODE_TIMEOUT", "PLATFORM_HEALTH"):
                halted = read()
                recheck = self.offer(halted)
                self.assertIsNone(recheck["mini"])
                self.assertEqual(recheck["source_reason"], failure)
                self.assertEqual(recheck["check"], "RECHECK_BOTH_MEMBERS")
                self.offer(dict(halted, reason_code="UNKNOWN"), fail=True)
                self.offer(dict(halted, next_action="RESUME"), fail=True)
        self.assertTrue(self.offer(dict(complete, warnings=["POINTER_CONFLICT"],
                                             preserved_home_on=["prod"]))["mini"]["pointer_warning"])
        for bad in (dict(warnings=["unsafe"]), dict(membership=None), dict(generation=True),
                    dict(coverage="PROD_ONLY"), dict(next_action="CONTINUE"), dict(completed=7)):
            self.offer(dict(complete, **bad), fail=True)
