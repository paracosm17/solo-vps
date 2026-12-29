"""Real WAL snapshots with synthetic CPU/RAM data. Never touch the installed runtime."""
from contextlib import ExitStack
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import chart_history as charts
from scripts import restic_runtime as rt
from tests.test_restic_runtime import CONFIG, CREDS, FakeRunner, snapshot


class Charts(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        self.ctx = ctx
        self.root = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.source = self.root / "core"
        self.live = self.source / "sentinel/metrics.sqlite"
        self.stage = self.root / "export/host.sqlite"
        self.live.parent.mkdir(mode=0o700, parents=True)
        self.stage.parent.mkdir(mode=0o700)
        self.live.touch(mode=0o600)
        self.db = sqlite3.connect(self.live)
        ctx.callback(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.stamp = time.time_ns() // 1_000_000
        with self.db as db:
            db.execute("CREATE TABLE private (name TEXT)")
            db.execute("INSERT INTO private VALUES ('private-test-container')")
            for table in charts.COLUMNS:
                db.execute(charts.schema(table))
            for step in (80, 40, 10, 0):
                t = self.stamp - 1000 * step
                db.execute("INSERT INTO cpu_usage VALUES (?,?)", (t, step))
                db.execute("INSERT INTO memory_usage VALUES (?,1000,500,500,50,400)", (t,))
        ctx.enter_context(patch.object(charts, "LIVE", self.live))
        ctx.enter_context(patch.object(charts, "ARCHIVE", self.stage))
        ctx.enter_context(patch.object(rt, "RUNTIME_SECRET_ROOT", self.root))
        ctx.enter_context(patch.object(rt, "_require_private_cache"))
        # Never enumerate or contact a controller's own viewer registry.
        self.inventory = ctx.enter_context(patch.object(rt.edges, "inventory", return_value={}))
        self.config = replace(CONFIG, history=True, sources=(str(self.source),),
                              cache_dir=str(self.root / "cache"), repository=str(self.root / "repo"))
        (self.source / "original").write_bytes(b"required")
        self.uid = os.geteuid()

    def project(self):
        return charts.project(self.live, self.stage, self.uid)

    def test_untouched_wal_and_exact_committed_rows(self):
        before = charts.live_files(self.live, self.uid)
        self.db.execute("DELETE FROM memory_usage")
        summary = self.project()
        self.assertEqual(before, charts.live_files(self.live, self.uid))
        self.assertEqual((4, 4, 4, self.stamp), (summary.cpu, summary.ram, summary.pairs, summary.last))
        self.assertEqual(summary, charts.verify(self.stage, self.stamp))
        self.assertEqual(0o600, self.stage.stat().st_mode & 0o777)
        self.assertNotIn(b"private-test-container", self.stage.read_bytes())
        self.assertEqual(hashlib.sha256(self.stage.read_bytes()).hexdigest(), summary.checksum)
        self.db.rollback()
        with sqlite3.connect(":memory:") as clean:
            clean.deserialize(self.stage.read_bytes())
            for table in charts.COLUMNS:
                sql = f"SELECT * FROM {table} ORDER BY time"
                self.assertEqual(self.db.execute(sql).fetchall(), clean.execute(sql).fetchall())
        clean.close()

    def test_schema_and_data_drift(self):
        for sql in ("ALTER TABLE memory_usage ADD new_column INT", "DROP TABLE cpu_usage",
                    "UPDATE cpu_usage SET percent=101", "UPDATE memory_usage SET available=2000",
                    "DELETE FROM cpu_usage WHERE percent<=10", "UPDATE cpu_usage SET time=time-1",
                    "UPDATE cpu_usage SET time=time+35000"):
            with self.subTest(sql=sql):
                self.db.execute("BEGIN")
                self.db.execute(sql)
                self.db.commit()
                with self.assertRaises(charts.ChartError):
                    self.project()
                self.assertFalse(self.stage.exists())
                self.doCleanups()
                self.setUp()

    def test_stale_and_incomplete(self):
        with patch.object(charts.time, "time_ns", return_value=(self.stamp + 180_001) * 1_000_000):
            with self.assertRaisesRegex(charts.ChartError, "STALE"):
                self.project()
        self.db.close()
        with self.assertRaises(OSError):
            self.project()
        self.assertFalse(Path(str(self.live) + "-wal").exists())

    def test_no_sym_hard_links_or_foreign_stage(self):
        other = self.root / "other"
        other.symlink_to(self.live)
        with self.assertRaises(charts.ChartError):
            charts.project(other, self.stage, self.uid)
        os.link(self.live, self.root / "alias")
        with self.assertRaises(charts.ChartError):
            self.project()
        (self.root / "alias").unlink()
        self.stage.write_bytes(b"keep")
        with self.assertRaisesRegex(charts.ChartError, "CHECK_CHART_STAGE"):
            self.project()
        self.assertEqual(self.stage.read_bytes(), b"keep")

    def test_verify_rejects_extra_objects_with_same_name(self):
        self.project()
        with sqlite3.connect(self.stage) as db:
            db.execute("CREATE TRIGGER cpu_usage AFTER DELETE ON cpu_usage BEGIN SELECT 1; END")
        db.close()
        with self.assertRaises(charts.ChartError):
            charts.verify(self.stage)

    def test_legacy_and_opt_out_policy(self):
        public = dict(version=2, **asdict(CONFIG))
        for key in ("sources", "excludes"):
            public[key] = list(public[key])
        for enable in [True, False, None, 0, "yes"]:
            with patch.object(rt, "_read_regular_private_file",
                              return_value=json.dumps(dict(public, history=enable)).encode()):
                if type(enable) is bool:
                    config = rt.load_runtime_config()
                    self.assertIs(config.history, enable)
                    args = rt._backup_args(config)
                    self.assertIn(str(self.live.parent), args)
                    self.assertNotIn(str(self.stage), args)
                else:
                    with self.assertRaises(rt.ResticRuntimeError):
                        rt.load_runtime_config()
        self.assertNotIn(str(self.live.parent), rt._backup_args(CONFIG))

    def test_chart_policy_is_sticky_and_defaults_to_existing_off(self):
        config = self.root / "runtime.json"
        with patch.object(charts, "DEFAULT_POLICY", self.root / "marker"):
            self.assertEqual(rt.chart_default(config), "off")
            charts.DEFAULT_POLICY.touch()
            with patch.object(rt, "_read_regular_private_file", return_value=b"cpu-ram-v1\n"):
                self.assertEqual(rt.chart_default(config), "on")
            with patch.object(rt, "_read_regular_private_file", return_value=b"invalid"):
                with self.assertRaisesRegex(rt.ResticRuntimeError, "CHECK_CHART_POLICY"):
                    rt.chart_default(config)
            config.touch()
            for old, expected in [(None, "legacy"), (True, "on"), (False, "off")]:
                with patch.object(rt, "load_runtime_config", return_value=replace(CONFIG, history=old)):
                    self.assertEqual(rt.chart_default(config), expected)

    def test_receipt_requires_full_new_id(self):
        event = json.dumps(dict(message_type="summary", snapshot_id="a"*64))
        self.assertEqual(rt.created_id('{"message_type":"status"}\n' + event), "a"*64)
        for text in ("", "{}", event + "\n" + event, event[:-10] + '"}', event + "\n{}"):
            with self.assertRaises(rt.ResticRuntimeError):
                rt.created_id(text)

    def test_lock_declines_parallel_attempt(self):
        calls = FakeRunner()
        with patch.object(rt, "RESTIC", Path("/bin/true")), charts.stage(self.stage):
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHART_BACKUP_BUSY"):
                rt.backup_now(self.config, CREDS, runner=calls)
        self.assertEqual([call[1] for call in calls.commands], ["snapshots"])

    def test_pruning_and_snapshot_upload_are_mutually_exclusive(self):
        with charts.stage(self.stage), patch.object(rt, "run_restic") as attempted:
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHART_BACKUP_BUSY"):
                rt.prune(self.config, CREDS)
            attempted.assert_not_called()
        evidence = rt.SnapshotEvidence("e"*64, datetime.now(timezone.utc), 0)

        def contend(*_args, **_kwargs):
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHART_BACKUP_BUSY"):
                rt.backup_now(self.config, CREDS)

        with patch.object(rt, "_snapshot_rows", return_value=[]), patch.object(rt, "readback", side_effect=contend), \
                patch.object(rt, "require_fresh_snapshot", return_value=evidence) as fresh, \
                patch.object(rt, "run_restic", side_effect=contend) as attempted:
            rt.prune(self.config, CREDS)
            self.assertEqual(fresh.call_count, 2)
            self.assertEqual(attempted.call_args.args[0][0], "forget")
            attempted.assert_called_once()
            fresh.side_effect = [evidence, replace(evidence, snapshot_id="f"*64)]
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHART_SNAPSHOT_CHANGED"):
                rt.prune(self.config, CREDS)
            attempted.assert_called_once()

    def test_no_fallback_outside_lease_if_projection_dir_cannot_be_created(self):
        original = os.mkdir

        def fail(path, *args, **kwargs):
            if str(path).startswith("capture-"):
                raise PermissionError()
            return original(path, *args, **kwargs)

        def core(_, __, ___, path):
            self.assertIsNone(path)
            with self.assertRaises(BlockingIOError), charts.exclusive(self.stage):
                self.fail("staging lock lost")

        with patch.object(rt, "_snapshot_rows", return_value=[]), patch.object(os, "mkdir", side_effect=fail), \
                patch.object(rt, "backup_with_charts", side_effect=core) as backup:
            rt.backup_now(self.config, CREDS)
            backup.assert_called_once()

    def test_child_does_not_inherit_privileges_or_site_credentials(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"{}", b"")) as child:
            rt.edges.collect("edge", rt.edges.Slot(60001, b"hash"))
            opt = child.call_args.kwargs
            self.assertEqual((opt["user"], opt["group"], opt["extra_groups"]), (60001, 60001, ()))
            self.assertEqual(set(opt["env"]), {"PATH", "LANG"})
            self.assertEqual(opt["stdin"], subprocess.DEVNULL)
            self.assertEqual(opt["cwd"], "/")

    def test_sensor_input_changes_before_file_publication(self):
        slot = rt.edges.Slot(60001, b"old")
        with patch.object(rt.edges, "slot", side_effect=[slot, rt.edges.Slot(60001, b"new")]), \
                patch.object(rt.edges, "collect", return_value=b"{}"), patch.object(rt.edges, "summary") as verify:
            target = self.root / "edge.json"
            with self.assertRaises(charts.ChartError):
                rt.edges.export(target, slot)
            verify.assert_not_called()
            self.assertFalse(target.exists())

    @unittest.skipUnless(shutil.which("restic"), "restic is optional on the source controller")
    def test_mixed_charts_and_partial_sensor_backup(self):
        original = charts.project
        self.ctx.enter_context(patch.object(rt, "RESTIC", Path(shutil.which("restic"))))
        self.ctx.enter_context(patch.object(charts, "project", lambda a, b: original(a, b, self.uid)))
        slots = {"west": rt.edges.Slot(60001, b"a"), "east": rt.edges.Slot(60002, b"b")}
        self.inventory.return_value = slots
        self.ctx.enter_context(patch.object(rt.edges, "slot", side_effect=lambda p: slots[p.name]))
        files = {node: rt.edges.series.encode(dict(schema=1, node=node, now_ms=self.stamp, points=[
            [self.stamp - 10000*i, 1000*i, slot.uid % 10000, "proc"] for i in (3, 2, 1)]))
                 for node, slot in slots.items()}
        self.ctx.enter_context(patch.object(rt.edges, "collect", side_effect=lambda name, _: files[name]))
        rt.repository_init(self.config, CREDS)
        first = rt.backup_now(self.config, CREDS)
        self.assertEqual({Path(n).stem for n in first.sensors}, set(slots))
        proofs = rt.readback(self.config, CREDS, subprocess.run, first)
        for path in map(Path, first.sensors):
            self.assertEqual(proofs[path], hashlib.sha256(files[path.stem]).hexdigest())
        self.assertEqual(len(proofs), 3)
        files["east"] = files["west"]  # right syntax, wrong machine
        with self.assertRaisesRegex(rt.ResticRuntimeError, "CORE_SAVED_CHARTS_MISSING"):
            rt.backup_now(self.config, CREDS)
        with self.assertRaisesRegex(rt.ResticRuntimeError, "CHARTS_MISSING"):
            rt.require_fresh_snapshot(self.config, CREDS)
        second = rt.require_fresh_snapshot(self.config, CREDS, recovery=True)
        self.assertTrue(second.has_charts)
        self.assertNotEqual(first.snapshot_id, second.snapshot_id)
        self.assertEqual([Path(n).stem for n in second.sensors], ["west"])
        self.assertEqual(len(rt.readback(self.config, CREDS, subprocess.run, second)), 2)
        target = self.root / "charts-only"
        target.mkdir(mode=0o700)
        with patch.object(rt, "_require_recovery_staging_target", return_value=target):
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHART_RESTORE_INPUTS"):
                rt.restore_charts(self.config, CREDS, first.snapshot_id[:12], target)
            back = rt.restore_charts(self.config, CREDS, first.snapshot_id, target)
        self.assertEqual(back.snapshot_id, first.snapshot_id)
        self.assertFalse((target / self.source.relative_to("/")).exists())
        self.assertEqual(rt.verify_charts(target, back), proofs)
        self.assertFalse(list(self.stage.parent.glob("capture-*")))

    def test_newest_cannot_hide_missing_charts(self):
        now = datetime.now(timezone.utc)
        rows = [snapshot(when=now, paths=[str(self.source)]),
                snapshot(when=datetime.fromtimestamp(now.timestamp()-2, timezone.utc), sid="d"*64,
                         paths=[str(self.source), str(self.stage.parent / ("capture-" + "a"*32) / "host.sqlite")])]
        with patch.object(rt, "_snapshot_rows", return_value=rows):
            self.assertTrue(rt.latest_snapshot(self.config, CREDS, exact="d"*64).has_charts)
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHARTS_MISSING"):
                rt.require_fresh_snapshot(self.config, CREDS)
            self.assertFalse(rt.require_fresh_snapshot(self.config, CREDS, recovery=True).has_charts)
            rows.append(rows[1])
            with self.assertRaisesRegex(rt.ResticRuntimeError, "ambiguous"):
                rt.latest_snapshot(self.config, CREDS, exact="d"*64)

    def test_lost_sensor_registry_cannot_make_a_partial_snapshot_complete(self):
        now = datetime.now(timezone.utc)
        prior = self.stage.parent / ("capture-" + "b"*32)
        new = self.stage.parent / ("capture-" + "c"*32)
        current = [str(self.source), str(new / "host.sqlite")]
        old = [str(self.source), str(prior / "host.sqlite"), str(prior / "east.json")]
        rows = [snapshot(when=now, paths=current),
                snapshot(when=datetime.fromtimestamp(now.timestamp()-2, timezone.utc), sid="d"*64, paths=old)]
        with patch.object(rt, "_snapshot_rows", return_value=rows), patch.object(rt.edges, "inventory", return_value={}):
            with self.assertRaisesRegex(rt.ResticRuntimeError, "CHARTS_MISSING"):
                rt.require_fresh_snapshot(self.config, CREDS)
            self.assertTrue(rt.require_fresh_snapshot(self.config, CREDS, recovery=True).missing_prior_sensor)
            self.assertFalse(rt.latest_snapshot(self.config, CREDS, exact="d"*64).missing_prior_sensor)
            rows[1]["hostname"] = "another-host"
            self.assertFalse(rt.require_fresh_snapshot(self.config, CREDS).missing_prior_sensor)

    @unittest.skipUnless(shutil.which("restic"), "restic is optional on the source controller")
    def test_encrypted_roundtrip_and_distinct_failed_attempt(self):
        original = charts.project
        self.ctx.enter_context(patch.object(rt, "RESTIC", Path(shutil.which("restic"))))
        self.ctx.enter_context(patch.object(charts, "project", lambda a, b: original(a, b, self.uid)))
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            return subprocess.run(args, **kwargs)

        rt.repository_init(self.config, CREDS)
        first = rt.backup_now(self.config, CREDS, runner=run)
        self.assertTrue(first.has_charts)
        self.assertFalse(self.stage.exists())
        readback, = [call for call in calls if call[1] == "restore"]
        self.assertEqual(first.snapshot_id, readback[2])
        self.assertIn("--verify", readback)
        self.assertIn("--no-cache", readback)
        self.assertEqual(first.snapshot_id, rt.restore_test(self.config, CREDS).snapshot_id)
        self.stage.write_bytes(b"abandoned")
        self.assertTrue(rt.backup_now(self.config, CREDS).has_charts)
        self.db.close()  # no live WAL sidecars
        with self.assertRaisesRegex(rt.ResticRuntimeError, "CORE_SAVED_CHARTS_MISSING"):
            rt.backup_now(self.config, CREDS)
        self.assertEqual(b"abandoned", self.stage.read_bytes())
        second = rt.latest_snapshot(self.config, CREDS)
        self.assertFalse(second.has_charts)
        self.assertNotEqual(second.snapshot_id, first.snapshot_id)
        target = self.root / "recovery"
        rt.run_restic(["restore", second.snapshot_id, "--target", str(target), "--verify", "--no-cache"],
                      self.config, CREDS)
        self.assertEqual((target / (self.source / "original").relative_to("/")).read_bytes(), b"required")
        self.assertFalse((target / self.live.parent.relative_to("/")).exists())
        self.assertFalse((target / self.stage.relative_to("/")).exists())
