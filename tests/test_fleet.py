"""No credentials, sockets or real resource descriptors."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import operator_fleet as fleet
from scripts.existing_common import Stop, encode, save
from scripts.fleet_evidence import adapt, evaluate, route_summary

ROOT = Path(__file__).resolve().parents[1]


example = fleet.example


class External(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.state = self.folder / "solo-observer"
        self.state.mkdir(mode=0o700)
        self.file = self.folder / "summary"

    def feed(self, groups):
        for k, v in groups.items():
            save(self.folder/(k+".json"), encode(v))
        return adapt(self.folder)

    def test_contract(self):
        result = subprocess.run([ROOT/"bin/solo-vps", "fleet", "demo"], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["reason_code"], "SIMULATED")
        self.assertNotIn(b"example.org", result.stdout)
        self.assertFalse(result.stderr)
        data = self.feed(example())
        self.assertNotIn(b"/events", encode(data))
        self.assertNotIn(b".org", encode(data))
        self.assertNotIn(b"b"*64, encode(data))
        self.assertFalse(evaluate(data)["gaps"])

    def test_recovered_system_is_part_of_the_accepted_baseline(self):
        data = self.feed(example())
        fingerprints = set()
        for system in ("ubuntu24", "ubuntu26", "debian13"):
            data["inventory"]["platform"] = system + "-amd64-recovered-stable"
            facts = evaluate(data)
            self.assertFalse(facts["gaps"])
            fingerprints.add(facts["baseline"])
        self.assertEqual(len(fingerprints), 3)
        for unknown in ("debian12-amd64-recovered-stable", "ubuntu26-arm64-recovered-stable", "debian13"):
            data["inventory"]["platform"] = unknown
            with self.assertRaisesRegex(Stop, "PROFILE_UNSUPPORTED"):
                evaluate(data)

    def test_scope(self):
        rows = example()["routes"]["routes"]
        for index, overrides in ((0, dict(host="192.0.2.1")), (0, dict(proxy_v2=True)),
                                 (1, dict(proxy_v2=False)), (1, dict(host="guest.hub.example.org")),
                                 (4, dict(transport="reverse_ssh")), (5, dict(access="public")),
                                 (5, dict(path="/")), (6, dict(path="/a/../b")), (6, dict(path="/a%2Fb"))):
            clone = copy.deepcopy(rows)
            clone[index].update(overrides)
            with self.assertRaises(Stop):
                route_summary(clone)
        with self.assertRaises(Stop):
            route_summary(rows+[rows[0]])

    def test_public_preview_and_ticket_windows(self):
        groups = example()
        routes = groups["routes"]["routes"]
        preview = dict(routes[2], host="*.demo.example.org", access="one_label_public")
        declared = routes + [preview]
        expected = route_summary(declared)
        self.assertEqual(expected["counts"]["wildcard"], 2)
        groups["inventory"].update(expected_routes=expected["counts"], policy=expected["policy"])
        groups["routes"]["routes"] = copy.deepcopy(declared)
        summary = self.feed(groups)
        self.assertFalse(evaluate(summary)["gaps"])
        switched = copy.deepcopy(declared)
        switched[2]["access"], switched[-1]["access"] = switched[-1]["access"], switched[2]["access"]
        summary["routes"]["routes"] = route_summary(switched)
        self.assertIn("routes.inventory.FAIL", evaluate(summary)["gaps"])
        for index, policy in ((2, "public"), (0, "one_label_public"), (4, "one_label_public")):
            invalid = copy.deepcopy(declared)
            invalid[index]["access"] = policy
            with self.assertRaisesRegex(Stop, "ACCESS_POLICY"):
                route_summary(invalid)

    def test_backup_proof(self):
        group = example()
        group["backups"]["copies"]["management"]["external"] = "a"*64
        group["backups"]["copies"]["roles"]["isolated"] = None
        group["backups"]["copies"]["files"]["captured"] = 1
        self.assertEqual(evaluate(self.feed(group))["gaps"],
                         ["backups.files.stale", "backups.management.FAIL", "backups.roles.UNKNOWN"])

    def test_incomplete(self):
        for coverage in ("QUOTA", "DENIED", "UNKNOWN", "PARTIAL"):
            data = fleet.demo()
            data["backups"]["coverage"] = coverage
            self.assertEqual(fleet.inspect(data)[0]["reason_code"], "INCOMPLETE")
        for skew in (-901, 1):
            data = fleet.demo()
            now = data["inventory"]["observed"]
            data["inventory"]["observed"] += skew
            self.assertTrue(evaluate(data, now)["gaps"])
        for field, value in (("generation", "0"*64), ("source", "REPORTED"), ("unknown", True), ("observed", True)):
            data = fleet.demo()
            data["inventory"][field] = value
            with self.assertRaises(Stop):
                evaluate(data)
        data = fleet.demo()
        data["operations"]["checks"]["legacy_cli"] = "FAIL"
        self.assertEqual(fleet.inspect(data)[0]["reason_code"], "DRIFT")

    def test_lifecycle(self):
        data = self.feed(example())
        save(self.file, encode(data))

        def run(action, plan=None):
            return fleet.observe(argparse.Namespace(state=self.state, summary=self.file, action=action,
                                                    approve_plan=plan))
        plan = run("plan")["plan_id"]
        with self.assertRaises(Stop):
            run("accept", "0"*64)
        self.assertFalse(list(self.state.iterdir()))
        self.assertEqual(run("accept", plan)["changes"], 1)
        marker = self.state / fleet.MARK
        stat = marker.stat()
        self.assertEqual(run("accept", plan)["changes"], 0)
        self.assertEqual(stat.st_ino, marker.stat().st_ino)
        self.assertEqual(run("status")["authority"], "NONE")
        data["routes"]["routes"]["policy"] = "1"*64
        save(self.file, encode(data), previous=self.file.read_bytes())
        self.assertEqual(run("status")["reason_code"], "BASELINE_DRIFT")
        with self.assertRaises(Stop):
            run("forget", "0"*64)
        with self.assertRaises(Stop):
            run("forget", plan)
        run("forget", run("forget-plan")["plan_id"])
        self.assertFalse(marker.exists())

    def test_missing_route(self):
        groups = example()
        groups["routes"]["routes"].pop()
        self.assertIn("routes.inventory.FAIL", evaluate(self.feed(groups))["gaps"])

    def test_replay(self):
        groups = fleet.demo()
        registration = fleet.inspect(groups)[1]
        for row in groups.values():
            row["generation"] = "8"*64
        self.assertFalse(fleet.inspect(groups, registration)[0]["gaps"])
        groups["inventory"]["observed"] -= 5
        self.assertEqual(fleet.inspect(groups, registration)[0]["reason_code"], "STALE")

    def test_distinct_export_scope_and_policy(self):
        source, out = self.folder/"solo-inputs", self.folder/"solo-exports"
        source.mkdir(mode=0o700)
        out.mkdir(mode=0o700)
        fleet.observe(argparse.Namespace(action="sample", into=source))
        args = argparse.Namespace(action="export", inputs=source, out=self.state/"observer.json")
        with self.assertRaises(Stop):
            fleet.observe(args)
        args.out = out/"test.json"
        self.assertEqual(fleet.observe(args)["reason_code"], "SIMULATED")
        with self.assertRaises(Stop):
            fleet.observe(args)
        path = source/"routes.json"
        raw = path.read_bytes()
        save(path, raw.replace(
            b"cdn.example.org", b"other.example.org"), previous=raw)
        self.assertIn("routes.inventory.FAIL", evaluate(adapt(source))["gaps"])

    def test_foreign_state(self):
        save(self.file, encode(fleet.demo()))
        (self.state/fleet.MARK).symlink_to(self.file)
        with self.assertRaises((Stop, OSError)):
            fleet.receipt(self.state)
        self.assertTrue(self.file.exists())

    def test_missing_system_yaml(self):
        for argv in (["fleet", "demo"], ["fleet", "accept", "--help"], ["reader", "--help"], ["custody", "--help"]):
            proc = subprocess.run(["/usr/bin/python3", "-ISB", ROOT/"bin/solo-vps", *argv],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["reason_code"], "PREREQUISITES")
            self.assertIn(b"python3-yaml", proc.stderr)
