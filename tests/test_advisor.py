"""Offline V2 placement and bounded Linux sampling fixtures."""
from argparse import Namespace
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import advisor_schema as schema, advisor_model as model, advisor_sample as local
from scripts import operator_advisor as cli, solo_vps_cli
from scripts.existing_common import Stop, encode, save


class Compare(unittest.TestCase):
    def setUp(self):
        self.spec, self.req, self.data, self.key, self.now = cli.example_round()
        self.hosts = self.req["hosts"]
        self.p = self.req["policy"]

    def evaluate(self):
        return model.compare(self.spec, self.req, self.data, self.key, self.now)

    @staticmethod
    def result(doc, name="apps"):
        return next(v for v in doc["nodes"] if v["name"] == name)

    def test_storage_is_the_workload_device(self):
        # The root has plenty of room. The app and database share a separate, full filesystem.
        storage = {"/": (10, 24000), "/data": (20, 64)}
        def volume(path):
            device, free = storage[path]
            return (device, 1, b"mount"), Namespace(f_flag=0, f_frsize=1 << 20, f_bavail=free, f_blocks=32768)
        with patch.object(local, "volume", side_effect=volume):
            with self.assertRaisesRegex(Stop, "SEPARATE_FILESYSTEMS"):
                local.storage(["/", "/data"])
            dirs, disk = local.storage(["/data"])
            self.assertEqual(disk.f_bavail, 64)
            with self.assertRaisesRegex(Stop, "STORAGE_CHANGED"):
                local.storage(["/"], dirs)
            actual = self.data["apps"]
            actual["available"]["disk_mib"] = disk.f_bavail
            result = self.evaluate()
            self.assertIn("DISK_MARGIN", self.result(result)["reasons"])
            self.assertEqual(result["reason_code"], "STAY")
            actual["scope"] = "SYSTEM_ROOT"
            with self.assertRaisesRegex(Stop, "PARTIAL_SAMPLE"):
                self.evaluate()

    def test_cost_with_common_background_and_exact_integer_limit(self):
        self.hosts["primary"]["included_gib"] = 1000 - 700
        self.p["transfer_gib"] = 200
        result = self.evaluate()
        self.assertEqual(self.result(result, "primary")["transfer"], 0)
        self.assertEqual(result["reason_code"], "STAY")
        self.hosts["primary"].update(overage=900719925474, included_gib=0)
        self.p["transfer_gib"] = 10000
        with self.assertRaisesRegex(Stop, "COST_RANGE"):
            self.evaluate()

    def test_start_after_creation_and_overlapping_samples(self):
        interval = self.hosts["apps"]["timing"]
        for instant, error in [(self.req["created"] - 1, "STALE_READING"),
                               (self.now - 11, "PATH_WINDOW")]:
            interval["started"] = instant
            with self.assertRaisesRegex(Stop, error):
                self.evaluate()
        interval.update(started=self.now - 70, observed=self.now - 45)
        with self.assertRaisesRegex(Stop, "PATH_WINDOW"):
            self.evaluate()

    def test_integrated_and_no_access(self):
        with patch("subprocess.run", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
            report = self.evaluate()
            first = deepcopy(report)
            self.req["hosts"] = dict(reversed(self.hosts.items()))
            self.assertEqual(first, self.evaluate())
        self.assertEqual(report["reason_code"], "REVIEW_MOVE")
        self.assertEqual(report["recommended"], "apps")
        self.assertEqual(report["fixed_monthly"], 3200)
        self.assertEqual(report["possible_saving"], 600)
        self.assertEqual(report["shortlist"], ["apps", "primary"])
        self.assertEqual(self.result(report)["p95_ms"], 57)
        self.assertEqual(self.result(report, "future")["monthly"], 4000)
        self.assertTrue(self.result(report, "future")["forecast_fits"])
        self.assertEqual(self.result(report, "front")["reasons"], ["INGRESS_ONLY"])
        self.assertEqual(report["authority"], "NONE")
        self.assertTrue(report["snapshot_only"])
        self.assertEqual(report["changes"], 0)
        self.assertFalse(report["live_probe"])
        for value in (self.spec["nodes"][2]["ip"], self.spec["nodes"][2]["ssh_host_key"],
                      self.spec["controller_uuid"], self.key):
            self.assertNotIn(value, json.dumps(report))

    def test_existing_demand_is_not_charged_twice(self):
        self.assertEqual(self.p["resident_in_sample"], schema.zero())
        self.assertEqual(self.result(self.evaluate(), "primary")["remaining"]["cpu_m"], 600)
        self.p["resident_in_sample"] = self.p["workload"].copy()
        report = self.evaluate()
        self.assertEqual(self.result(report, "primary")["remaining"]["cpu_m"], 1000)
        self.assertEqual(self.result(report)["remaining"]["cpu_m"], 600)
        self.p["current"] = None
        with self.assertRaisesRegex(Stop, "RESIDENT_DEMAND"):
            self.evaluate()
        self.p["resident_in_sample"] = schema.zero()
        self.p["allow_controller"] = True
        report = self.evaluate()
        self.assertEqual(report["reason_code"], "REVIEW_PLACEMENT")
        self.assertEqual(self.result(report, "primary")["remaining"]["cpu_m"], 600)

    def test_peak_and_background_must_fit_together(self):
        primary = self.data["primary"]
        primary["total"]["cpu_m"] = 1000
        primary["available"]["cpu_m"] = 400  # 500 used elsewhere, 100 by this service
        self.p["workload"]["cpu_m"] = 450
        self.p["growth"]["cpu_m"] = 10
        self.p["reserve"]["cpu_m"] = 100
        self.p["resident_in_sample"]["cpu_m"] = 100
        self.hosts["primary"]["overage"] = 0
        report = self.evaluate()
        self.assertEqual(self.result(report, "primary")["remaining"]["cpu_m"], -60)
        self.assertEqual(self.result(report)["remaining"]["cpu_m"], 740)
        self.assertEqual(report["reason_code"], "REVIEW_MOVE")
        self.p["resident_in_sample"]["cpu_m"] = 451
        with self.assertRaisesRegex(Stop, "RESIDENT_DEMAND"):
            self.evaluate()
        self.p["resident_in_sample"]["cpu_m"] = 100
        primary["available"]["cpu_m"] = 901
        report = self.evaluate()
        self.assertIn("SOURCE_CAPACITY_CONFLICT", report["issues"])
        self.assertIsNone(report["recommended"])

    def test_resident_demand_cannot_exceed_the_measured_machine(self):
        for field, reason in zip(schema.DIM, model.EXHAUSTED):
            with self.subTest(resource=field):
                prior = self.p["workload"][field]
                total = self.data["primary"]["total"][field]
                self.p["workload"][field] = total + 1
                report = self.evaluate()
                self.assertEqual(report["reason_code"], "REVIEW_EVIDENCE")
                self.assertIn("SOURCE_CAPACITY_CONFLICT", report["issues"])
                self.assertIn(reason, self.result(report, "primary")["reasons"])
                self.assertIsNone(report["recommended"])
                self.assertIsNone(report["possible_saving"])
                self.p["workload"][field] = prior

    def test_idle_source_still_needs_room_for_the_declared_peak(self):
        total = self.data["primary"]["total"]["ram_mib"]
        self.p["workload"]["ram_mib"] = total - self.p["reserve"]["ram_mib"] - self.p["growth"]["ram_mib"]
        self.p["resident_in_sample"]["ram_mib"] = self.p["workload"]["ram_mib"]
        self.data["primary"]["available"]["ram_mib"] = total - self.p["workload"]["ram_mib"]
        before = self.result(self.evaluate(), "primary")
        self.assertTrue(before["eligible"])
        self.assertEqual(before["remaining"]["ram_mib"], 0)
        self.p["growth"]["ram_mib"] += 1
        report = self.evaluate()
        self.assertIn("RAM_MARGIN", self.result(report, "primary")["reasons"])
        self.assertEqual(report["reason_code"], "NO_FIT")
        self.data["apps"]["total"]["ram_mib"] = total * 2
        self.data["apps"]["available"]["ram_mib"] = total + 1
        report = self.evaluate()
        self.assertEqual(report["reason_code"], "REVIEW_MOVE")
        self.assertEqual(report["recommended"], "apps")

    def test_one_unit_over_and_exact_boundaries(self):
        for field, code in zip(schema.DIM, model.EXHAUSTED):
            free = self.data["apps"]["available"]
            prior = free[field]
            free[field] = sum(self.p[name][field] for name in ("reserve", "growth", "workload"))
            self.assertTrue(self.result(self.evaluate())["eligible"])
            free[field] -= 1
            report = self.evaluate()
            self.assertIn(code, self.result(report)["reasons"])
            self.assertEqual(report["reason_code"], "STAY")
            free[field] = prior

    def test_hysteresis_and_budget(self):
        self.p["minimum_saving"] = 601
        self.assertEqual(self.evaluate()["recommended"], "primary")
        self.p["minimum_saving"] = 600
        self.p["budget"] = 3200
        self.assertEqual(self.evaluate()["recommended"], "apps")
        self.p["budget"] -= 1
        self.assertEqual(self.evaluate()["reason_code"], "NO_FIT")
        self.p["budget"] = 5000
        self.hosts["primary"]["overage"] = 0
        self.p["minimum_saving"] = 0
        self.assertEqual(self.evaluate()["reason_code"], "STAY")

    def test_unknown_base_and_absent_sample_never_mean_free(self):
        for alias in ("primary", "apps", "front"):
            saved = self.hosts[alias]["fixed"]
            self.hosts[alias]["fixed"] = None
            result = self.evaluate()
            self.assertIsNone(result["recommended"])
            self.assertIn("NO_BASE_PRICE", result["issues"])
            self.hosts[alias]["fixed"] = saved
        self.hosts["apps"]["overage"] = None
        self.assertIn("NO_RATE", self.result(self.evaluate())["reasons"])
        self.hosts["apps"]["overage"] = 0
        del self.data["apps"]
        result = self.evaluate()
        self.assertEqual(result["exit_code"], 2)
        self.assertIsNone(result["recommended"])
        self.assertIn("MISSING_SAMPLE", self.result(result)["reasons"])

    def test_policy_never_turns_prospects_or_ingress_into_live_targets(self):
        self.p.update(current=None, clusters=["green"])
        report = self.evaluate()
        self.assertEqual(report["reason_code"], "NO_FIT")
        self.assertIsNone(report["recommended"])
        self.assertTrue(self.result(report, "future")["forecast_fits"])
        self.assertIn("GROUP_POLICY", self.result(report)["reasons"])
        self.assertIn("CONTROLLER_RESERVED", self.result(report, "primary")["reasons"])
        self.data["future"] = self.data["apps"]
        with self.assertRaisesRegex(Stop, "EXTRA_SAMPLE"):
            self.evaluate()

    def test_panel_and_owner_controls(self):
        for value in ("PAUSED", "UNKNOWN", "DRIFT", "RETIRED", "PENDING"):
            self.hosts["apps"]["review"] = value
            result = self.evaluate()
            self.assertFalse(self.result(result)["eligible"])
            if value in ("PENDING", "DRIFT", "UNKNOWN"):
                self.assertIsNone(result["recommended"])
        self.hosts["apps"]["review"] = "READY"
        panel = self.req["panel"]["states"]
        panel["apps"] = "ABSENT"
        self.assertEqual(self.evaluate()["recommended"], "primary")
        panel["apps"] = "PENDING"
        self.assertIn("PANEL_PENDING", self.evaluate()["issues"])
        panel["apps"] = "REGISTERED"
        panel["primary"] = "UNAVAILABLE"
        self.assertIn("CONTROLLER_UNVERIFIED", self.evaluate()["issues"])
        self.assertIsNone(self.evaluate()["recommended"])
        del panel["apps"]
        with self.assertRaisesRegex(Stop, "MISSING_HOST"):
            self.evaluate()

    def test_failed_probes_and_comparison_window(self):
        timing = self.hosts["apps"]["timing"]
        timing["values"][-2] = None
        result = self.result(self.evaluate())
        self.assertEqual(result["errors"], 1)
        self.assertIn("PATH_FAILURE", result["reasons"])
        timing["values"] = [None] * 20
        self.assertIsNone(self.result(self.evaluate())["p95_ms"])
        timing["values"] = [180] * 18 + [181] * 2
        self.assertIn("LATENCY_LIMIT", self.result(self.evaluate())["reasons"])
        timing["values"].pop()
        with self.assertRaisesRegex(Stop, "TIMING_COUNT"):
            self.evaluate()
        timing["vantage"] = "elsewhere"
        with self.assertRaisesRegex(Stop, "PATH_MISMATCH"):
            self.evaluate()

    def test_round_and_reading_lifetime(self):
        for row, field in ((self.req["panel"], "observed"), (self.hosts["apps"], "reviewed"),
                           (self.hosts["primary"]["timing"], "observed"), (self.data["apps"], "observed")):
            saved = row[field]
            for when, code in ((self.req["created"] - 1, "STALE_READING"), (self.now + 1, "FUTURE_READING")):
                row[field] = when
                with self.assertRaisesRegex(Stop, code):
                    self.evaluate()
            row[field] = saved
        self.now += schema.LIFETIME
        with self.assertRaisesRegex(Stop, "STALE_READING"):
            self.evaluate()

    def test_expiry_and_invalid_policy(self):
        self.now = self.req["created"] + schema.LIFETIME - 1
        self.assertEqual(self.evaluate()["expires"], self.now + 1)
        self.now += 1
        with self.assertRaisesRegex(Stop, "STALE_READING"):
            self.evaluate()
        self.now -= 1
        for key, value, code in (("clusters", [["blue"]], "CLUSTER_POLICY"), ("vantage", None, "PATH_POLICY"),
                                 ("currency", None, "CURRENCY"), ("current", {}, "CURRENT_HOST")):
            old, self.p[key] = self.p[key], value
            with self.assertRaisesRegex(Stop, code):
                self.evaluate()
            self.p[key] = old

    def test_placement_tie_uses_slack_then_name_instead_of_export_order(self):
        self.p.update(current=None, allow_controller=True)
        self.hosts["primary"].update(overage=0)
        self.hosts["primary"]["timing"]["values"] = self.hosts["apps"]["timing"]["values"].copy()
        self.assertEqual(self.evaluate()["recommended"], "apps")
        self.data["apps"]["available"]["cpu_m"] = 710
        self.assertEqual(self.evaluate()["recommended"], "primary")
        self.req["hosts"] = dict(reversed(self.hosts.items()))
        self.assertEqual(self.evaluate()["recommended"], "primary")

    def test_wrong_generation_role_and_pin(self):
        for row, field, value, reason in (
                (self.data["apps"], "round", "f" * 64, "MIXED_ROUND"),
                (self.hosts["primary"], "role", "worker", "INVENTORY_DRIFT"),
                (self.data["apps"], "host", self.data["primary"]["host"], "WRONG_HOST"),
                (self.spec["nodes"][2], "port", 2222, "MIXED_ROUND"),
                (self.req["panel"], "inventory", "e" * 64, "MIXED_ROUND"),
                (self.data["apps"], "samples", 0, "PARTIAL_SAMPLE")):
            saved, row[field] = row[field], value
            with self.assertRaisesRegex(Stop, reason):
                self.evaluate()
            row[field] = saved
        self.data["apps"]["raw_address"] = "unknown"
        with self.assertRaisesRegex(Stop, "INVALID_SAMPLE"):
            self.evaluate()

    def test_numbers_are_bounded_integers(self):
        for bad in (-1, 1 << 60, True, 3.4, "100", float("nan")):
            for obj, field in ((self.hosts["front"], "fixed"), (self.p["growth"], "cpu_m"),
                               (self.data["primary"]["total"], "ram_mib"), (self.p, "transfer_gib")):
                old, obj[field] = obj[field], bad
                with self.assertRaises(Stop):
                    self.evaluate()
                obj[field] = old
        self.data["apps"]["available"]["cpu_m"] = 3000
        with self.assertRaisesRegex(Stop, "INVALID_CAPACITY"):
            self.evaluate()

    def test_two_groups_and_a_snapshot_from_coolify(self):
        from scripts.node_inventory import inventory
        self.spec["nodes"][2]["cluster"] = "green"
        self.hosts["apps"]["cluster"] = "green"
        self.req["inventory"] = schema.identity(self.spec, self.key)
        nodes = inventory(self.spec)
        view = [dict(name=n, cluster=d["cluster"], role=d["role"],
                     panel=self.req["panel"]["states"].get(n), usable=True, reachable=True)
                for n, d in nodes.items()]
        self.req["panel"] = schema.projection(self.spec, nodes, view, self.key, self.now)
        self.assertEqual(self.evaluate()["source"], "COOLIFY")
        self.p["clusters"] = ["blue"]
        self.assertEqual(self.evaluate()["recommended"], "primary")
        for item in view:
            if item["name"] == "apps":
                item["panel"] = "RECEIPT_PENDING"
        with self.assertRaisesRegex(Stop, "PANEL_PENDING"):
            schema.projection(self.spec, nodes, view, self.key, self.now)

    def test_read_only_command_does_not_contact_service_or_modify_files(self):
        def invoke(*args):
            out = io.StringIO()
            with redirect_stdout(out), patch("time.time", return_value=self.now), \
                    patch("subprocess.run", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
                status = solo_vps_cli.main(["advisor", *args, "--json"])
            result = json.loads(out.getvalue())
            self.assertEqual(result["exit_code"], status)
            self.assertEqual(result["schema"], "solo-vps.advisor.v1")
            return result

        self.assertEqual(invoke("demo")["reason_code"], "SIMULATED")
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            registry = base / "registry.json"
            save(registry, encode(self.spec))
            template = invoke("prepare", "--registry", str(registry))
            self.assertEqual(template["request"]["panel"]["states"]["apps"], "UNKNOWN")
            self.assertNotIn("private_key_uuid", str(template))
            data = base / "solo-advisor"
            data.mkdir(mode=0o700)
            path = data / "request.json"
            save(path, encode(self.req))
            for name, row in self.data.items():
                save(data / ("sample-" + name + ".json"), encode(row))
            args = ["compare", "--registry", str(registry), "--state", str(data), "--round", self.key]
            def snapshot():
                return {f.name: (f.read_bytes(), f.stat().st_ctime_ns) for f in data.iterdir()}
            before = snapshot()
            result = invoke(*args)
            self.assertEqual(result["recommended"], "apps")
            self.assertEqual(invoke(*args), result)
            self.assertEqual(snapshot(), before)
            path.write_bytes(b'{"secret":"private-content","secret":2}')
            invalid = invoke(*args)
            self.assertEqual(invalid["exit_code"], 2)
            self.assertNotIn("private-content", str(invalid))
            path.write_bytes(encode(self.req))
            path.chmod(0o640)
            self.assertEqual(invoke(*args)["reason_code"], "UNSAFE_FILE")
            path.unlink()
            path.symlink_to(registry)
            self.assertEqual(invoke(*args)["exit_code"], 2)
            save(data / "unknown", b"do not read")
            self.assertEqual(invoke(*args)["reason_code"], "ROUND_FILES")


class Sampling(unittest.TestCase):
    def test_directory_identity_and_mount_type(self):
        for path in ("", ".", "relative", "/dev/../data", "/tmp//data", "/tmp/", "/proc/self"):
            with self.assertRaises(Stop):
                local.volume(path)
        for paths in ([], ["/", "/"], [str(i) for i in range(9)]):
            with self.assertRaisesRegex(Stop, "STORAGE_PATH"):
                local.storage(paths)
        # This fixture itself can be on an overlay. Stub only the filesystem classification.
        raw = Path("/proc/self/mountinfo").read_bytes()
        table = b"\n".join(row.split(b" - ")[0] + b" - ext4 test rw" for row in raw.splitlines())
        reader = Path.read_bytes
        get = lambda path: table if str(path) == "/proc/self/mountinfo" else reader(path)
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, "read_bytes", get):
            link = Path(tmp) / "link"
            link.symlink_to(tmp)
            with self.assertRaisesRegex(Stop, "STORAGE_PATH"):
                local.volume(str(link))
            ids, disk = local.storage([tmp])
            self.assertEqual(ids[0][:2], (os.stat(tmp).st_dev, os.stat(tmp).st_ino))
            self.assertEqual(disk.f_blocks, os.statvfs(tmp).f_blocks)

    def test_delta_idle_excludes_wait_and_does_not_double_count_guest(self):
        mem = "MemTotal: 4096 kB\nMemAvailable: 2048 kB\n"
        disk = Namespace(f_frsize=4096, f_bavail=480, f_blocks=1024, f_flag=0)
        value = "cpu 9\ncpu0 20 0 1 30 100 0 0 0 80 0\ncpu1 10 5 1 40 20 0 0 0 80 0\n"
        cpu, totals, free = local.counters(value, mem, disk)
        self.assertEqual(totals, {"cpu_m": 2000, "ram_mib": 4, "disk_mib": 4})
        self.assertEqual(free["disk_mib"], 1)
        other = value.replace("30 100", "90 140").replace("40 20", "60 100")
        after, _, _ = local.counters(other, mem, disk)
        self.assertEqual(local.idle(cpu, after), 800)
        with self.assertRaisesRegex(Stop, "COUNTER_RESET"):
            local.idle(after, cpu)
        del after[1]
        with self.assertRaisesRegex(Stop, "CPU_CHANGED"):
            local.idle(cpu, after)
        disk.f_flag = os.ST_RDONLY
        with self.assertRaisesRegex(Stop, "STORAGE_COUNTERS"):
            local.counters(value, mem, disk)

    def test_sample_minimum_and_host_change(self):
        key = "a" * 64
        point = dict(cpu_m=1000, ram_mib=1024, disk_mib=10000)

        def counter(index):
            return ({0: (0, 0, 0, index * 4, 0, index, 0, 0)}, point,
                    dict(point, ram_mib=40 if index == 1 else 90, disk_mib=30 if index == 4 else 80))
        host = ("a fake fingerprint", b"boot", 1)
        with patch.object(local, "storage", return_value=(("device",), object())), \
                patch.object(local, "system", return_value=host) as system, \
                patch.object(local, "read", side_effect=[counter(i) for i in range(6)] * 2), \
                patch("time.time", side_effect=[1, 6, 1]), patch("time.monotonic", side_effect=[
                    i for _ in range(2) for i in [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5]]), \
                patch("time.clock_gettime", side_effect=[2, 7, 2]), patch("time.sleep"):
            result = local.sample(key, 5, ["/data"])
            self.assertEqual(result["available"], dict(cpu_m=800, ram_mib=40, disk_mib=30))
            self.assertNotIn("fake fingerprint", str(result))
            system.side_effect = [host, (host[0], b"another", 1)]
            with self.assertRaisesRegex(Stop, "HOST_CHANGED"):
                local.sample(key, 5, ["/data"])

    def test_gap_and_interval_bounds(self):
        with patch.object(local, "system") as identity, patch.object(local, "storage", return_value=((), object())):
            for seconds in (False, 0, 4, 121):
                with self.assertRaisesRegex(Stop, "INTERVAL_REQUIRED"):
                    local.sample("a" * 64, seconds, ["/data"])
            identity.assert_not_called()
            with patch.object(local, "read", return_value=({}, {"cpu_m": 1}, {})), \
                    patch("time.monotonic", side_effect=[0, 0, 2]), patch("time.sleep"), \
                    self.assertRaisesRegex(Stop, "SAMPLE_GAP"):
                local.sample("a" * 64, 5, ["/data"])
