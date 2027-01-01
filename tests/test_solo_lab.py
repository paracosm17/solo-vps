"""Offline controller tests. No virtualization, network, SSH or Docker required."""
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from experiments.topology.lab import v22_agent, v22_compare, v22_followup, v22_history, v22_measure, v22_updates
from scripts import prove_disposable_clean_target as proof
from scripts import solo_lab as lab
from scripts import solo_lab_browser as browser
from scripts import solo_lab_platform as platform
from tests import lab_guest, lab_guided


class LabTests(unittest.TestCase):
    def test_only_exact_followup_plan_can_run_and_lost_reply_cannot_repeat(self):
        key = "c" * 64
        plan = dict(reason_code="STABLE_PATCH", installed="4.7.11", target="4.7.13", commit=v22_followup.COMMIT,
                    digest=v22_followup.IMAGE, migrations=0, plan_id=key)
        self.assertEqual(v22_followup.exact(plan), key)
        for change in (dict(reason_code="CURRENT"), dict(installed="4.7.10"), dict(target="4.7.14"),
                       dict(commit="a" * 40), dict(digest="sha256:" + "a" * 64),
                       dict(migrations=1), dict(migrations=False), dict(plan_id=key[:-1])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                v22_followup.exact(plan | change)
        guest = Mock(work=self.work, root=self.root, token=self.token, version="13")
        (self.root / "results").mkdir(mode=0o700)
        folder = self.root / "results" / self.token
        folder.mkdir(mode=0o700)
        guest.stable_cli.side_effect = [json.dumps(plan), TimeoutError()]
        with patch.object(v22_followup, "revision", return_value="a" * 40), \
                patch.object(v22_followup, "advance_feed"), patch.object(v22_followup, "check_replacement") as check:
            check.return_value = dict(archive_sha256="0" * 64, history_sha256="f" * 64)
            with self.assertRaises(TimeoutError):
                v22_followup.exercise(guest)
            self.assertEqual(check.call_count, 2)
            recorded = json.loads((self.work / "followup-attempt").read_text())
            self.assertEqual((recorded["plan_id"], recorded["archive_sha256"]), (key, "0" * 64))
            self.assertFalse((folder / "followup.json").exists())
            with self.assertRaisesRegex(ValueError, "recorded attempt"):
                v22_followup.exercise(guest)
        self.assertEqual([call.args for call in guest.stable_cli.call_args_list],
                         [("--plan", "--json"), ("--approve-plan", key)])
        guest.reboot.assert_not_called()

    def test_followup_refuses_a_replaced_archive_and_logs_only_verified_reboot(self):
        sha, key = "c" * 40, "a" * 64
        plan = json.dumps(dict(reason_code="STABLE_PATCH", installed="4.7.11", target="4.7.13",
                               digest=v22_followup.IMAGE, commit=v22_followup.COMMIT, migrations=0, plan_id=key))
        current = json.dumps(dict(reason_code="CURRENT", installed="4.7.13"))
        guest = Mock(work=self.work, root=self.root, token=self.token, version="26.04")
        (self.root / "results").mkdir(mode=0o700)
        folder = self.root / "results" / self.token
        folder.mkdir(mode=0o700)
        original = dict(archive_sha256="0" * 64, history_sha256="1" * 64)
        guest.stable_cli.side_effect = [plan, plan, "Coolify 4.7.13 verified.", current, current]
        with patch.object(v22_followup, "revision", return_value=sha), patch.object(lab, "evidence") as note, \
                patch.object(v22_followup, "advance_feed"), patch.object(v22_followup, "check_replacement") as check:
            check.side_effect = [original, dict(original, archive_sha256="b" * 64)] + [original] * 3
            with self.assertRaisesRegex(ValueError, "Different postcheck"):
                v22_followup.exercise(guest)
            guest.stable_cli.assert_called_once_with("--plan", "--json")
            self.assertFalse((self.work / "followup-attempt").exists())
            note.assert_not_called()
            v22_followup.exercise(guest)
            note.assert_called_once_with(self.root, "recovered-stable-4.7.13")
        guest.reboot.assert_called_once_with()
        actual = json.loads((folder / "followup.json").read_text())
        expectation = dict(original, ubuntu="26.04", guided_commit=sha, plan_id=key, installed="4.7.11",
                           target="4.7.13", commit=v22_followup.COMMIT, digest=v22_followup.IMAGE,
                           added_migration_files=0, before_reboot="CURRENT", after_reboot="CURRENT", audit="PASS")
        self.assertEqual(actual, expectation)

    def test_recovered_followup_checks_guest_sequence_and_backup_before_writing(self):
        sha = "f" * 40
        guest = Mock(root=self.root, work=self.work, token=self.token, version="13")
        (self.work / "commit").write_text(sha)
        (self.work / "stable-verified").write_text("4.7.11\n")
        (self.work / "fingerprint").write_text("test-key")
        for name in ("results", "backups"):
            (self.root / name).mkdir(mode=0o700)
        results = self.root / "results" / self.token
        results.mkdir(mode=0o700)
        journal = results / "lab.jsonl"
        steps = ["boot", "restore-stable", "test-replay", "test-reboot", "test-postcheck"]
        rows = [dict(debian="13", step=step, guided_commit=sha) for step in steps]
        rows[-1]["archive_sha256"] = hashlib.sha256(b"test").hexdigest()
        cases = (rows[:-1], rows[:3] + rows[4:], rows[:1] + [rows[1] | {"ubuntu": "24.04"}] + rows[2:],
                 rows[:2] + [rows[2] | {"guided_commit": "a" * 40}] + rows[3:])
        for bad in cases:
            journal.write_text("\n".join(map(json.dumps, bad)))
            with self.assertRaisesRegex(ValueError, "complete recovered"):
                v22_followup.check_replacement(guest, sha)
        journal.write_text("\n".join(map(json.dumps, rows)))
        backup = self.root / "backups" / (self.token + "-4.7.11")
        backup.mkdir(mode=0o700)
        record = dict(debian="13", version="4.7.11", host_key="test-key", guest=self.token, digest="verified",
                      sha256=hashlib.sha256(b"test").hexdigest())
        with patch.object(lab, "run", return_value=Mock(stdout=b"test")), \
                patch.object(v22_updates, "check_export", return_value="verified"):
            for change in (dict(host_key="other"), dict(guest="other"), dict(sha256="0" * 64), dict(digest="other")):
                (backup / "evidence.json").write_text(json.dumps(record | change))
                with self.assertRaises(ValueError):
                    v22_followup.check_replacement(guest, sha)
            (backup / "evidence.json").write_text(json.dumps(record))
            self.assertEqual(v22_followup.check_replacement(guest, sha)["archive_sha256"], record["sha256"])
            rows[-1]["archive_sha256"] = "b" * 64
            journal.write_text("\n".join(map(json.dumps, rows)))
            with self.assertRaisesRegex(ValueError, "archive changed"):
                v22_followup.check_replacement(guest, sha)
        guest.transfer.assert_not_called()

    def test_archived_worker_check_cannot_refresh_the_panel_token(self):
        with patch.object(sys, "path", list(sys.path)), patch.dict(sys.modules, lab_guest=lab_guest):
            check = runpy.run_path(str(Path(v22_agent.__file__).with_name("nodes_guest.py")))["archived"]
        files = {"registry.json": b'{"nodes":[{},{},{"name":"apps"}],"controller_uuid":"first"}',
                 "registrations.json": b'{}'}
        (self.work / "absent-test.json").touch()
        refresh = Mock(side_effect=AssertionError("unexpected grant"))
        panel = Mock()
        server = {"ip": "host.docker.internal", "uuid": "first"}
        request = panel.return_value.request
        with patch.dict(check.__globals__, Panel=panel, bootstrap=refresh, read=lambda path: files[path.name]):
            request.return_value = [server]
            check(self.work)
            request.assert_called_once_with("servers")
            request.return_value = [dict(server, uuid="different")]
            with self.assertRaisesRegex(RuntimeError, "membership"):
                check(self.work)
            request.side_effect = RuntimeError("expired")
            with self.assertRaisesRegex(RuntimeError, "expired"):
                check(self.work)
        refresh.assert_not_called()

    def test_pair_worker_order_and_old_archive_guard(self):
        from tests.test_worker import sample

        pair = Mock(HOME=self.root, lab=Mock(require=lab.require))
        job = Mock()
        job.state.return_value = self.work
        accept = Mock()
        nodes = Mock()
        modules = dict(pair=pair, nodes_pair=nodes, v11_history=Mock(), v13_accept=accept, v13_worker=job,
                       v22_agent=v22_agent)
        with patch.dict(sys.modules, modules):
            scope = runpy.run_path(str(Path(v22_agent.__file__).with_name("v22_pair.py")))
        sequence = scope["sequence"]
        with patch.dict(sequence.__globals__, boot=Mock(), identity=Mock()):
            for order, original, replacement, controller in (
                    ([], None, "ubuntu-26.04-amd64", "26.04"),
                    (["--resolute-first"], "ubuntu-26.04-amd64", None, "26.04"),
                    (["--debian"], "debian-13-amd64", "debian-13-amd64", "13")):
                profile = dict(sample(), name="apps", connect_host="127.0.0.1", connect_port=28221)
                if original:
                    profile.update(schema="solo-vps.worker.v2", system=original)
                (self.work / "worker.json").write_text(json.dumps(profile))
                with self.assertRaisesRegex(ValueError, "replacement order"):
                    sequence(([] if original else ["--resolute-first"]) + ["replace"])
                accept.replace.assert_not_called()
                job.call.return_value = {"node": "apps", "phase": "READY"}
                with self.assertRaisesRegex(ValueError, "not retired"):
                    sequence(order + ["replace"])
                job.reboot.assert_not_called()
                job.call.return_value["phase"] = "RETIRED"
                empty = Mock(stdout=b"")
                for position in range(4):
                    pair.invoke.side_effect = [empty] * position + [Mock(stdout=b"busy\n")]
                    with self.assertRaisesRegex(ValueError, "occupied"):
                        sequence(order + ["replace"])
                    self.assertEqual(job.reboot.call_count, int(position >= 2))
                    job.reboot.reset_mock()
                pair.invoke.side_effect = None
                pair.invoke.return_value = empty
                nodes.guest.side_effect = [None, ValueError("registration returned")]
                with self.assertRaisesRegex(ValueError, "registration returned"):
                    sequence(order + ["replace"])
                job.reboot.assert_called_once_with()
                job.reboot.reset_mock()
                accept.replace.assert_not_called()
                nodes.guest.reset_mock(side_effect=True)
                sequence(order + ["boot", "original", "replace", "replacement"])
                self.assertEqual([c.args for c in nodes.guest.call_args_list], [("archived",)] * 2)
                job.reboot.assert_called_once_with()
                job.reboot.reset_mock()
                sequence.__globals__["boot"].assert_called_with(original.split("-")[1] if original else "24.04",
                                                               controller)
                accept.replace.assert_called_once_with(replacement.split("-")[1] if replacement else "24.04")
                accept.replace.reset_mock()
                calls = sequence.__globals__["identity"].call_args_list
                self.assertEqual(calls[-2].args, ("apps", profile.get("system")))
                self.assertEqual(calls[-1].args, ("replacement", replacement))
        pair.HOME = self.work
        (self.work / "copy.age").symlink_to(self.work / "missing")
        with self.assertRaisesRegex(ValueError, "pair backup"):
            sequence(["boot"])
        pair.start.assert_not_called()

    def test_scheduled_upgrade_witness_requires_both_fields_in_one_sample(self):
        state = "ActiveState=inactive"
        stamp = "ExecMainStartTimestampMonotonic=0"
        read = v22_updates.inactive_start
        self.assertEqual(read(stamp + "\n" + state), "0")
        self.assertEqual(read(state + "\n" + stamp[:-1] + "348123"), "348123")
        for sample in (state, stamp, "ActiveState=activating\n" + stamp, state + "\n" + stamp[:-1],
                       state + "\n" + stamp + "\n" + stamp, state + "\n" + stamp + "s"):
            with self.assertRaises(ValueError):
                read(sample)

    def test_debian_update_witness_requires_exact_installed_events(self):
        check = v22_updates.logged_installs
        needed = {"sample": "1:2-3", "library:amd64": "4", "docs": "5"}
        lines = ("2026-01-01 10:00:00 status installed sample:amd64 1:2-3\n"
                 "2026-01-01 10:00:01 status installed library:amd64 4\n"
                 "2026-01-01 10:00:02 status installed docs:all 5\n")
        self.assertTrue(check("", {}))
        self.assertTrue(check(lines, needed))
        self.assertFalse(check("", needed))
        for old, new in (("1:2-3", "1:2-30"), ("library:amd64", "library:i386"),
                         ("docs:all", "docs:arm64"), ("status installed", "status unpacked")):
            self.assertFalse(check(lines.replace(old, new), needed))

    def test_debian_updates_require_the_matching_verified_archive(self):
        sha = "a" * 40
        guest = Mock(root=self.root, work=self.work, token=self.token, version="13")
        (self.work / "stable-verified").write_text("4.7.11\n")
        (self.work / "commit").write_text(sha)
        (self.work / "fingerprint").write_text("source")
        backups = self.root / "backups"
        backups.mkdir(mode=0o700)
        target = backups / (self.token + "-4.7.11")
        target.mkdir(mode=0o700)
        record = dict(debian="13", version="4.7.11", host_key="source", guest=self.token, digest="matched",
                      sha256=hashlib.sha256(b"archive").hexdigest())
        (self.root / "results").mkdir(mode=0o700)
        folder = self.root / "results" / self.token
        folder.mkdir(mode=0o700)
        receipt = dict(step="test-postcheck", debian="13", guided_commit=sha, archive_sha256=record["sha256"])
        (folder / "lab.jsonl").write_text(json.dumps(receipt))
        with patch.object(lab, "run", return_value=Mock(stdout=b"archive")) as decrypt, \
                patch.object(v22_updates, "check_export", return_value="matched"):
            for change in ({"host_key": "other"}, {"guest": "svlab-fedcba9876543210"}, {"ubuntu": "24.04"},
                           {"version": "4.7.10"}, {"digest": "changed"}, {"sha256": "0" * 64}):
                (target / "evidence.json").write_text(json.dumps(record | change))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    v22_updates.exercise_updates(guest, sha)
            self.assertEqual(decrypt.call_count, 2)
            guest.ssh.assert_not_called()
            self.assertFalse((self.work / "security-attempt").exists())
            (target / "evidence.json").write_text(json.dumps(record))
            v22_updates.verified_source(guest, sha)

    @patch.object(v22_updates, "verified_source")
    def test_security_job_rechecks_exact_postcheck_after_dry_run(self, verified):
        guest = Mock(work=self.work, token=self.token)
        guest.ssh.return_value = json.dumps(dict(changed={}, announced=[], reboot_requested=False))
        verified.side_effect = ["2" * 64, "3" * 64]
        with self.assertRaisesRegex(ValueError, "Different source"):
            v22_updates.exercise_updates(guest, "9" * 40)
        self.assertEqual(guest.ssh.call_count, 1)
        self.assertTrue(guest.ssh.call_args.kwargs["stdin"].endswith(", True)\n"))
        self.assertFalse((self.work / "security-attempt").exists())

    @patch.object(v22_updates, "verified_source")
    def test_no_retry_of_debian_updater_after_loss_of_ack(self, verified):
        guest = Mock(work=self.work, token=self.token)
        marker = self.work / "security-attempt"
        sha = "b" * 40

        def update(command, *, stdin, timeout):
            self.assertEqual(command, "sudo -n /usr/bin/python3 -IB -")
            compile(stdin, "guest-updater", "exec")
            if stdin.endswith(", True)\n"):
                self.assertFalse(marker.exists())
                return json.dumps(dict(changed={}, announced=[], reboot_requested=False))
            self.assertTrue(stdin.endswith(", False)\n"))
            self.assertEqual(marker.read_text(), sha)
            raise OSError("dropped")

        guest.ssh.side_effect = update
        with self.assertRaises(OSError):
            v22_updates.exercise_updates(guest, sha)
        with self.assertRaises(ValueError):
            v22_updates.exercise_updates(guest, sha)
        self.assertEqual(verified.call_count, 3)
        self.assertEqual(guest.ssh.call_count, 2)
        guest.reboot.assert_not_called()

    def test_unused_page_reporting_is_opt_in_for_the_disposable_lab(self):
        for value in ("", "yes", "1", "0"):
            with patch.dict(os.environ, SOLO_LAB_PAGE_REPORTING=value):
                self.assertEqual(lab.reporting_device(), ("-device", "virtio-balloon-pci,free-page-reporting=on")
                                 if value == "1" else ())

    def test_comparison_requires_identical_sources_workloads_and_complete_windows(self):
        images = {name: "sha256:" + "e" * 64 for name in v22_measure.NAMES}
        idle = dict(requests=0, ram_mib=900, cpu_pct=2, disk_mib=4500, min_available_mib=2010, peak_swap_mib=0)
        load = dict(idle, requests=600, cpu_pct=10, p95_ms=8, max_late_ms=1)
        rounds = [idle, load, idle, dict(load, cpu_pct=16, min_available_mib=1800),
                  idle, dict(load, cpu_pct=12)]
        reports = [dict(system=system, kernel="6.9.0", guest_commit="f"*40, docker="29.10.2", accelerator="kvm",
                        vcpus=4, memory_mib=3072, page_reporting=True, rate=5, seconds=120, settle=120, clients=4,
                        images=images, rounds=rounds)
                   for system in ("24.04", "26.04", "13")]
        comparison = v22_compare.compare(reports)
        self.assertEqual(comparison["accelerator_evidence"], "reported-kvm")
        result = comparison["debian-13"]["load"]
        for bad in ([dict(r, accelerator="tcg") for r in reports],
                    [{k: v for k, v in r.items() if k != "accelerator"} for r in reports]):
            with self.assertRaises(ValueError):
                v22_compare.compare(bad)
            with self.assertRaises(ValueError):
                v22_compare.compare([*reports[:2], bad[2]])
        self.assertEqual(result["requests"], 1800)
        self.assertEqual(result["cpu_pct"], 12)
        self.assertEqual(result["cpu_pct_range"], [10, 16])
        self.assertEqual(result["min_available_mib"], 1800)
        for change in (dict(system="24.04"), dict(guest_commit="a"*40), dict(docker="29.10.1"), dict(page_reporting=False),
                       dict(memory_mib=4096), dict(settle=0), dict(images=dict(images, coolify="sha256:" + "a"*64)),
                       dict(clients=1), dict(rounds=[idle, dict(load, max_late_ms=200)] * 3),
                       dict(rounds=[dict(idle, min_available_mib=3000), load]*3),
                       dict(rounds=rounds[:4]), dict(rounds=rounds[::-1]), dict(rounds=[idle, load]*2 +
                            [idle, dict(load, requests=599)]), dict(rounds=[idle, dict(load, p95_ms=float("nan"))]*3)):
            with self.subTest(change=next(iter(change))), self.assertRaises(ValueError):
                v22_compare.compare([*reports[:2], dict(reports[2], **change)])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"cpu_pct":0,"cpu_pct":1}', object_pairs_hook=v22_compare.unique)

    def test_dispatch_deadline_is_measured_before_starting_the_tls_connection(self):
        with patch.object(v22_measure.time, "monotonic", return_value=1.0), \
                patch.object(v22_measure, "probe", return_value=321) as probe:
            self.assertEqual(v22_measure.scheduled_probe(None, "expected", 0.875), (0.125, 321))
            for invalid in (0.75, 1.1):
                with self.assertRaisesRegex(ValueError, "missed its slot"):
                    v22_measure.scheduled_probe(None, "expected", invalid)
            probe.assert_called_once_with(None, "expected")

    def test_replacement_requires_separate_workstation_source_and_both_backups(self):
        guest = Mock(root=self.root, token="svlab-9876543210abcdef", version="26.04")
        restore = v22_agent.Replacement.restore_selected
        for invalid in (guest.token, "../other", None):
            with self.assertRaisesRegex(ValueError, "Source guest"):
                restore(guest, invalid, True)
        (self.root / "results").mkdir(mode=0o700)
        (self.root / "backups").mkdir(mode=0o700)
        history = self.root / "results" / self.token
        history.mkdir(mode=0o700)
        steps = [{"step": s, "ubuntu": "26.04", "guided_commit": "a" * 40}
                 for s in ("workstation", "test-reboot", "historical-stable-4.7.11", "test-reboot", "test-postcheck")]
        with patch.object(v22_agent, "revision", return_value="a" * 40):
            (history / "lab.jsonl").write_text("\n".join(map(json.dumps, steps[:2])))
            v22_agent.lifecycle(self.root, self.token, "26.04", replacement=False)
            for wrong in (steps[1:], steps[:3] + steps[4:], steps[::-1],
                          [*steps[:4], dict(steps[4], ubuntu="24.04")],
                          [*steps[:4], dict(steps[4], guided_commit="b" * 40)]):
                (history / "lab.jsonl").write_text("\n".join(map(json.dumps, wrong)))
                with self.assertRaisesRegex(ValueError, "Missing matched"):
                    restore(guest, self.token, True)
            guest.read_backup.assert_not_called()
            (history / "lab.jsonl").write_text("\n".join(map(json.dumps, steps)))
            with self.assertRaisesRegex(ValueError, "unexpected order"):
                v22_agent.lifecycle(self.root, self.token, "26.04", replacement=False)
            guest.read_backup.side_effect = [({}, b"data"), ValueError("changed")]
            with self.assertRaisesRegex(ValueError, "changed"):
                restore(guest, self.token, True)
            guest.recover_stable.assert_not_called()
            guest.guided.assert_not_called()
            guest.read_backup.side_effect = None
            restore(guest, self.token, True)
            guest.recover_stable.assert_called_once_with(self.root / "backups" / (self.token + "-4.7.11"))

    def test_uniform_guest_windows_reject_missing_probes_and_counter_regression(self):
        n = v22_measure.SECONDS
        rate = v22_measure.RATE
        rows = [[i, [i, i, 0, 7*i, i, 0, 0, 0], 2**21, 2**20, 10 << 20, 0] for i in range(n + 1)]
        latencies = list(range(1, rate * n + 1))
        sample = v22_measure.stats(rows, n - 0.1, latencies, rate)
        self.assertEqual(sample["cpu_pct"], 20.0)
        self.assertEqual(sample["ram_mib"], 1024)
        self.assertEqual(sample["disk_mib"], 10)
        self.assertEqual(sample["p95_ms"], 570)
        for bad in ((rows, n, latencies), (rows, n - 1, latencies), (rows[1:], n - 0.1, latencies),
                    (rows, n - 0.1, latencies[1:]), (rows, n - 0.1, [0] + latencies[1:])):
            with self.assertRaises(ValueError):
                v22_measure.stats(*bad, rate)
        rows[0][1][1] = n + 1
        with self.assertRaises(ValueError):
            v22_measure.stats(rows, 0, [], 0)

    def test_historical_feed_refuses_foreign_wrapper_before_write(self):
        guest = Mock()
        guest.ssh.return_value = "f" * 64 + "  " + v22_history.TOOL
        with self.assertRaisesRegex(ValueError, "Foreign fixture"):
            v22_history.historical(guest)
        guest.stamp.assert_called_once_with()
        guest.transfer.assert_not_called()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.token = "svlab-0123456789abcdef"
        self.work = self.root / "current"
        self.work.mkdir(mode=0o700)
        (self.work / "owner").write_text(self.token)
        self.record = self.root / ".guest"
        info = self.work.stat()
        self.record.write_text(f"{info.st_dev}:{info.st_ino}:{self.token}")

    def test_rejects_other_vm_before_power_or_delete(self):
        (self.work / "owner").write_text("svlab-0011223344556677")
        with patch.object(lab, "monitor") as monitor, self.assertRaises(ValueError):
            lab.destroy(self.root)
        monitor.assert_not_called()
        self.assertTrue(self.work.exists())

    def test_debian_image_requires_a_single_matching_build_and_independent_source_pin(self):
        cache = self.root / "images" / "13"
        cache.parent.mkdir(mode=0o700)
        cache.mkdir(mode=0o700)
        payload = b"disposable Debian fixture"
        sha512 = hashlib.sha512(payload).hexdigest()
        manifest = cache / "SHA512SUMS"
        disk = cache / lab.DEBIAN_IMAGE
        line = f"{sha512}  {disk.name}\n"
        manifest.write_text(line)
        disk.write_bytes(payload)
        with patch.object(lab, "run") as external:
            with self.assertRaisesRegex(ValueError, "manifest"):
                lab.image(self.root, "13")
            with patch.object(lab, "DEBIAN_SHA512", sha512):
                for invalid in (line * 2, line.replace("generic", "genericcloud")):
                    manifest.write_text(invalid)
                    with self.assertRaisesRegex(ValueError, "manifest"):
                        lab.image(self.root, "13")
                manifest.write_text(line)
                disk.write_bytes(payload + b"!")
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    lab.image(self.root, "13")
                disk.write_bytes(payload)
                alias = cache / "alias"
                alias.hardlink_to(disk)
                with self.assertRaisesRegex(ValueError, "cache"):
                    lab.image(self.root, "13")
                alias.unlink()
                self.assertEqual(lab.image(self.root, "13"), (disk, hashlib.sha256(payload).hexdigest()))
                self.assertEqual(disk.stat().st_mode & 0o777, 0o400)
            external.assert_not_called()
        self.assertNotIn("13", lab.VERSIONS)

    def test_explicit_lab_os_and_memory_only_create_the_requested_guest(self):
        for args, version, memory in (([], "26.04", 6144), (["--ubuntu", "24.04"], "24.04", 6144),
                                      (["--system", "13", "--memory-mib", "3072"], "13", 3072)):
            with self.subTest(args=args), patch.object(sys, "argv", ["lab", "create", *args]), \
                    patch.object(lab, "lab") as home, patch.object(lab, "create") as create:
                home.return_value.__enter__.return_value = self.root
                lab.main()
                create.assert_called_once_with(self.root, version, memory_mib=memory)
        for args in (["create", "--ubuntu", "13"], ["create", "--system", "12"],
                     ["create", "--system", "13", "--ubuntu", "24.04"],
                     ["create", "--memory-mib", "512"], ["test-all", "--system", "13"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["lab", *args]), \
                    patch.object(sys, "stderr", io.StringIO()), patch.object(lab, "lab") as home, \
                    self.assertRaises(SystemExit) as caught:
                lab.main()
            self.assertEqual(caught.exception.code, 2)
            home.assert_not_called()

    def test_lab_backup_matches_exactly_one_distribution(self):
        self.assertEqual(lab.system_field("13"), {"debian": "13"})
        self.assertEqual(lab.system_field("24.04"), {"ubuntu": "24.04"})
        self.assertTrue(lab.matches_system({"debian": "13", "guest": self.token}, "13"))
        for bad in ({}, {"ubuntu": "13"}, {"debian": 13}, {"ubuntu": "26.04", "debian": "13"}):
            for version in lab.PLATFORMS:
                self.assertFalse(lab.matches_system(bad, version))
        with self.assertRaises(ValueError):
            lab.system_field("12")

    def test_refuses_replaced_directory_even_with_copied_owner(self):
        self.work.rename(self.root / "previous")
        self.work.mkdir(mode=0o700)
        (self.work / "owner").write_text(self.token)
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.assertTrue(self.work.exists())

    def test_refuses_symbolic_link_and_running_pid(self):
        (self.work / "qemu.pid").write_text(str(os.getpid()))
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.work.rename(self.root / "other")
        self.work.symlink_to(self.root / "other")
        with self.assertRaises(ValueError):
            lab.destroy(self.root)
        self.assertTrue(self.work.is_symlink())

    def test_stopped_vm_teardown_preserves_siblings(self):
        (self.work / "qemu.pid").write_text("9999999999")
        (self.root / "other").touch()
        lab.destroy(self.root)
        self.assertFalse(self.work.exists())
        self.assertFalse(self.record.exists())
        self.assertTrue((self.root / "other").exists())

    def test_no_overwrite_or_foreign_command_interpolation(self):
        with patch.object(lab, "network") as net, self.assertRaises(ValueError):
            lab.create(self.root, "26.04")
        net.assert_not_called()
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        for name in ("", "relative", str(self.root / "x$y"), str(self.root / "x;z"), str(lab.ROOT)):
            with self.subTest(name=name), patch.dict(os.environ, SOLO_VPS_LAB_ROOT=name), \
                    patch.object(os, "geteuid", return_value=1000), self.assertRaises(ValueError):
                with lab.lab():
                    self.fail("entered invalid directory")

    def test_transport_does_not_inherit_host_access(self):
        bad = dict(CONFIG="elsewhere", INVENTORY="elsewhere", ANSIBLE_SSH_EXECUTABLE="elsewhere",
                   SSH_AUTH_SOCK="elsewhere", MAKEFLAGS="INVENTORY=elsewhere", MAKEFILES="/other",
                   MFLAGS="bad", MAKEOVERRIDES="bad", ANSIBLE_CONFIG="elsewhere",
                   ANSIBLE_SSH_TIMEOUT="800", ANSIBLE_TIMEOUT="800", ANSIBLE_PIPELINING="true",
                   ANSIBLE_SSH_ARGS="-o ForwardAgent=yes", ANSIBLE_PRIVATE_KEY_FILE="/other")
        with patch.dict(os.environ, bad):
            env = proof.make_env(self.work, self.root, self.work / "key", self.work / "hosts")
            slow = proof.make_env(self.work, self.root, self.work / "key", self.work / "hosts", tcg_lab=True)
        self.assertEqual(slow["ANSIBLE_TIMEOUT"], "60")
        self.assertEqual(slow["ANSIBLE_SSH_TIMEOUT"], slow["ANSIBLE_TIMEOUT"])
        self.assertIn("-o ConnectTimeout=60", slow["ANSIBLE_SSH_COMMON_ARGS"])
        self.assertEqual(env["INVENTORY"], str(self.root))
        self.assertEqual(env["CONFIG"], str(self.work))
        self.assertEqual(env["ANSIBLE_PRIVATE_KEY_FILE"], str(self.work / "key"))
        self.assertFalse(set(bad).difference(("INVENTORY", "CONFIG", "ANSIBLE_SSH_ARGS",
                                             "ANSIBLE_PRIVATE_KEY_FILE")).intersection(env))
        args = proof.ssh_command(self.work / "key", self.work / "hosts", "ops", lab.GUEST, "true")
        for required in ("-F /dev/null", "IdentityAgent=none", "ControlPath=none", "ForwardAgent=no",
                         "StrictHostKeyChecking=yes", "GlobalKnownHostsFile=/dev/null"):
            self.assertIn(required, " ".join(args))
            self.assertIn(required, env["ANSIBLE_SSH_ARGS"] + " " + env["ANSIBLE_SSH_COMMON_ARGS"])

    def test_dirty_tree_has_own_identity(self):
        (self.root / ".git").mkdir()
        head = subprocess.CompletedProcess([], 0, stdout="0" * 40)
        dirty = subprocess.CompletedProcess([], 0, stdout=b" M changed")
        with patch.object(subprocess, "run", side_effect=[head, dirty, head, dirty]):
            first = proof.tree_fingerprint(self.root)
            (self.work / "owner").write_text("new")
            self.assertNotEqual(first, proof.tree_fingerprint(self.root))
        self.assertTrue(first.startswith("tree-sha256:"))

    def test_browser_requires_matching_guest_and_isolated_browser_path(self):
        guest = Mock()
        for guest.version in ("25.10", "12", "13.0"):
            with self.assertRaisesRegex(ValueError, "reviewed OS"):
                browser.browser_setup(guest)
            with self.assertRaisesRegex(ValueError, "reviewed OS"):
                platform.Guest.wizard(guest)
        guest.guided_source.assert_not_called()
        for guest.version in ("24.04", "26.04", "13"):
            with patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH="relative"), self.assertRaisesRegex(ValueError, "certutil"):
                browser.browser_setup(guest)
        guest.guided_platform.assert_not_called()

    def test_replay_follows_verified_patch_instead_of_guest_version(self):
        (self.work / "commit").touch()
        finish = platform.Guest.finish_stable_recovery
        for version in ("26.04", "24.04"):
            guest = Mock(version=version, work=self.work)
            with patch.object(platform, "Guest", return_value=guest), patch.object(lab, "evidence"):
                lab.platform_action(self.root, "test-replay", "guided")
                guest.guided_replay.assert_called_once_with()
                guest.stable_replay.assert_not_called()
                guest.stable_cli.return_value = '{"reason_code": "CURRENT", "installed": "4.7.11"}'
                guest.read_backup.return_value = ({}, b"data")
                finish(guest, self.root / "backup")
                lab.platform_action(self.root, "test-replay", "guided")
                guest.stable_replay.assert_called_once_with()
                (self.work / "stable-verified").unlink()

    def test_browser_ca_writes_only_new_profile_databases(self):
        home = self.work / "profile"
        home.mkdir()
        cert = self.work / "ca.crt"
        with patch.object(browser, "run") as execute:
            browser.browser_trust(home, cert)
            self.assertEqual(execute.call_count, 4)
            for call in execute.call_args_list:
                self.assertEqual(call.args[:2], ("certutil", "-d"))
                database = Path(call.args[2].removeprefix("sql:"))
                self.assertTrue(database.resolve().is_relative_to(home))
                self.assertIn(call.args[3], ("-A", "-N"))
            with self.assertRaises(FileExistsError):
                browser.browser_trust(home, cert)
            self.assertEqual(execute.call_count, 4)

    def test_browser_hostname_adapter_only_resolves_the_panel_locally(self):
        with patch.object(browser, "_lookup") as lookup:
            browser.private_lookup(platform.PANEL, 443, type=1)
            lookup.assert_called_once_with(lab.GUEST, 443, type=1)
            browser.private_lookup("unrelated.test", 80)
            lookup.assert_called_with("unrelated.test", 80)

    def test_browser_fixture_cannot_configure_sentinel_for_the_skill(self):
        with (patch.object(lab_guest, "php") as php, patch.object(lab_guest, "docker", return_value=""),
              patch.object(lab_guest.time, "sleep"), self.assertRaisesRegex(RuntimeError, "browser-configured")):
            lab_guest.sentinel(trust_only=True)
        php.assert_not_called()

    def test_browser_adapter_preserves_the_first_proxy_service_and_scope(self):
        unit = ["/usr/bin/systemd-run", "--wait", "--unit=fixture", "/usr/bin/python3", "-IB"]
        cmd = [*unit, lab_guided.SETUP, "--first-proxy"]
        self.assertEqual(lab_guided.proxy_argv(cmd, self.token),
                         [*unit, str(lab_guided.FIXTURE), self.token, "proxy-worker"])
        for other in (cmd[1:], cmd[:-1], [*unit, "another.py", "--first-proxy"], [*cmd, "extra"]):
            self.assertEqual(lab_guided.proxy_argv(other, self.token), other)

    def test_bad_fingerprint_on_reboot_keeps_last_good_pin(self):
        known = self.work / "known_hosts"
        known.write_text("original")
        with patch.object(proof, "run_capture", side_effect=["new", "256 SHA256:different"]), \
                self.assertRaises(proof.ProofError):
            proof.ssh_keyscan(lab.GUEST, "SHA256:expected", known)
        self.assertEqual(known.read_text(), "original")
        with patch.object(proof, "run_capture", side_effect=["new", "256 SHA256:expected"]):
            proof.ssh_keyscan(lab.GUEST, "SHA256:expected", known)
        self.assertEqual(known.read_text(), "new\n")

    def test_replacement_export_selects_one_matching_lts_and_patch(self):
        backups = self.root / "backups"
        backups.mkdir(mode=0o700)

        def export(guest, version, ubuntu):
            folder = backups / f"svlab-{guest}-{version}"
            folder.mkdir(mode=0o700)
            (folder / "evidence.json").write_text(json.dumps(dict(ubuntu=ubuntu)))
            return folder

        export("1" * 16, "4.7.10", "24.04")
        export("2" * 16, "4.7.11", "26.04")
        with self.assertRaises(ValueError):
            lab.replacement_export(self.root, "26.04", "4.7.10")
        target = export("3" * 16, "4.7.10", "26.04")
        self.assertEqual(lab.replacement_export(self.root, "26.04", "4.7.10"), target)
        export("4" * 16, "4.7.10", "26.04")
        with self.assertRaises(ValueError):
            lab.replacement_export(self.root, "26.04", "4.7.10")

    def test_origin_is_not_a_replacement(self):
        backup = self.root / "backups" / (self.token + "-4.7.10")
        backup.mkdir(parents=True, mode=0o700)
        (backup / "evidence.json").write_text(json.dumps(dict(ubuntu="24.04", guest=self.token)))
        guest = Mock(root=self.root, version="24.04", token=self.token)
        with self.assertRaises(ValueError):
            platform.Guest.read_backup(guest, backup, "4.7.10")
        guest.upload.assert_not_called()

    def test_stable_requires_exact_lab_candidate_before_approval(self):
        plan = dict(reason_code="STABLE_PATCH", installed="4.7.10", target="4.7.11",
                    commit=platform.PATCH_COMMIT, digest=platform.PATCH_IMAGE, migrations=4, plan_id="a" * 64)
        self.assertEqual(platform.qualified_plan(plan), plan["plan_id"])
        for key, value in dict(reason_code="CURRENT", target="4.7.12", installed="4.7.9",
                               commit="1" * 40, digest="sha256:" + "0" * 64, migrations=5, plan_id=None).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                platform.qualified_plan({**plan, key: value})

    def test_backup_version_takes_the_tag_before_the_oci_digest(self):
        for tag in ("4.7.8", "4.7.10"):
            self.assertEqual(lab_guest.panel_version("docker.io/coollabsio/coolify:" + tag), tag)
        ref = "docker.io/coollabsio/coolify:4.7.11@" + platform.PATCH_IMAGE
        self.assertEqual(lab_guest.panel_version(ref), "4.7.11")
        for bad in (ref[:-1], ref.replace("docker.io", "registry.invalid"), ref.replace("4.7.11", "latest")):
            with self.assertRaises(RuntimeError):
                lab_guest.panel_version(bad)

    def test_stable_recovery_does_not_restore_to_an_old_or_pending_panel(self):
        guest = Mock()
        for code, version in (("CURRENT", "4.7.10"), ("TRANSACTION_PENDING", "4.7.11")):
            guest.stable_cli.return_value = json.dumps(dict(reason_code=code, installed=version))
            with self.assertRaises(ValueError):
                platform.Guest.finish_stable_recovery(guest, self.root)
        guest.read_backup.assert_not_called()
        guest.upload.assert_not_called()
        guest.restore_export.assert_not_called()

    def test_replacement_cannot_reseed_the_original_owner_or_application(self):
        guest = Mock()
        platform.Guest.guided_dashboard(guest, replacement=True)
        guest.fixture.assert_called_once_with("empty", "proxy", "route", "sentinel")
        guest.guided_stage.assert_called_once_with("verify", "DASHBOARD_READY")
        guest.witness.assert_not_called()

    def test_wizard_preserves_login_proofs_and_pause_checks_on_all_systems(self):
        (self.work / "automation.pub").write_text("public test line")
        for version in ("24.04", "26.04", "13"):
            guest = Mock(version=version, work=self.work, token="svlab-" + "0" * 16)
            guest.ssh.side_effect = [json.dumps({"read_only": True, "next_action": x})
                                     for x in ("PROVE_WORKSTATION_LOGIN", "VERIFY_DASHBOARD", "OPEN_DASHBOARD")]
            with (self.subTest(version=version), patch.object(platform, "wizard_dialogue") as dialogue,
                  patch.object(proof, "ssh_command"), patch.object(proof, "exact_admin_login") as login,
                  patch.object(proof, "require_root_login_denied") as denied):
                platform.Guest.wizard(guest)
                self.assertEqual([x.args[3] for x in dialogue.call_args_list], [2, 0, 2, 0])
                self.assertEqual(login.call_count, 2)
                denied.assert_called_once_with(guest.initial, guest.hosts, lab.GUEST)
                self.assertEqual(guest.ssh.call_count, 3)
                guest.guided_source.assert_called_once_with()
                guest.onboard.assert_called_once_with()
                guest.check_app.assert_called_once_with()

    def test_wizard_waits_for_split_prompts_and_never_confirms_an_unexpected_step(self):
        with (patch.object(platform.subprocess, "Popen") as popen,
              patch.object(platform.select, "select", return_value=([1], [], [])),
              patch.object(platform.os, "read") as read):
            proc = popen.return_value.__enter__.return_value
            proc.stdin = io.BytesIO()
            proc.wait.return_value = 2
            read.side_effect = [b"Welcome\r\nType INS", b"TALL to continue > ", b"Type RECOVERY > ",
                                b"\r\nPAUSED\r\n", b""]
            platform.wizard_dialogue(["ssh", "guest"], [("Type INSTALL ", "INSTALL"),
                                                        ("Type RECOVERY ", "")], "PAUSED", 2)
            self.assertEqual(proc.stdin.getvalue(), b"INSTALL\n\n")
            self.assertEqual(popen.call_args.args[0], ["ssh", "-tt", "guest"])
            for prompt, reply in ((b"Type SECURE > ", "INSTALL"), (b"Type INSTALL > ", "INSTALL\nSECURE")):
                proc.stdin = io.BytesIO()
                read.side_effect = [prompt]
                with self.assertRaisesRegex(ValueError, "Unexpected wizard prompt"):
                    platform.wizard_dialogue(["ssh", "guest"], [("Type INSTALL ", reply)], "PAUSED", 2)
                self.assertEqual(proc.stdin.getvalue(), b"")

    def test_private_tls_chain_passes_strict_verification_for_both_routes(self):
        ca = self.root / "ca.crt"
        with patch.object(lab_guest, "ROOT", self.root), patch.object(lab_guest, "CA", ca):
            cert, key = lab_guest.server_certificate(self.work)
            self.assertTrue(key.is_file())
            self.assertFalse((self.root / "issuer.key").exists())
            for host in (lab_guest.PANEL, lab_guest.APP):
                subprocess.run(["openssl", "verify", "-x509_strict", "-purpose", "sslserver",
                                "-CAfile", ca, "-verify_hostname", host, cert], capture_output=True, check=True)
            original = cert.read_bytes()
            lab_guest.server_certificate(self.work)
            self.assertEqual(cert.read_bytes(), original)

    def test_replacement_refuses_existing_owner_or_workload(self):
        for count, names in (("1", ""), ("0", "solo-lab-app"), ("0", "solo-lab-db")):
            with (self.subTest(count=count, names=names),
                  patch.object(lab_guest, "ROOT", self.root),
                  patch.object(lab_guest, "sql", return_value=count),
                  patch.object(lab_guest, "docker", side_effect=["coollabsio/coolify:4.7.11", names]),
                  self.assertRaisesRegex(RuntimeError, "owner|application data")):
                lab_guest.replacement("4.7.11")

    def test_mutated_guest_cannot_rebaseline_workload(self):
        guest = Mock(work=self.work)
        guest.app_state.return_value = dict(file="1" * 64, containers=["2" * 64, "3" * 64])
        platform.Guest.witness(guest)
        for field, value in (("file", "4" * 64), ("containers", ["5" * 64, "3" * 64])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                guest.app_state.return_value = dict(file="1" * 64, containers=["2" * 64, "3" * 64])
                guest.app_state.return_value[field] = value
                platform.Guest.witness(guest)
                platform.Guest.check_app(guest)
        guest.get.assert_not_called()

    def test_single_guest_recovery_checks_qmp_on_every_boot(self):
        home = self.root / "solo-p2.test"
        home.mkdir(mode=0o700)
        (home / ".own-lab").touch()
        env = dict(LAB=str(home), SOLO_LAB_SMALL_PAIR="1", SOLO_LAB_SMALL_MINI="0", SOLO_LAB_TCG="1")
        path = Path(v22_agent.__file__).with_name("pair.py")
        with (patch.dict(os.environ, env), patch.object(sys, "path", [str(path.parent), *sys.path]),
              patch.object(lab, "seed"), patch.object(proof, "generate_key"),
              patch.object(lab, "monitor") as monitor, patch.object(lab, "stopped", return_value=True),
              patch.object(lab, "run") as run, patch("builtins.print")):
            scope = runpy.run_path(str(path))
            launch, start = scope["launch"], scope["start"]
            for role, extra in (("prod", dict(routing=True)), ("prod", dict(expansion=True)), ("edge", {})):
                with self.assertRaisesRegex(ValueError, "one small"):
                    start(role, home / "disk", **extra)
            for field, value in (("SOLO_LAB_SMALL_PAIR", "0"), ("SOLO_LAB_SMALL_MINI", "1")):
                with patch.dict(os.environ, {field: value}), self.assertRaisesRegex(ValueError, "one small"):
                    start("prod", home / "disk")
            (home / "edge").symlink_to(home / "absent")
            with self.assertRaisesRegex(ValueError, "one small"):
                start("prod", home / "disk")
            (home / "edge").unlink()
            self.assertFalse((home / "prod").exists())
            run.assert_not_called()
            monitor.side_effect = lambda _w, q: {"running": True} if q == "query-status" else {"enabled": False}
            start("prod", home / "disk")
            machine = run.call_args.args
            self.assertIn("q35,accel=tcg", machine)
            self.assertEqual(machine[machine.index("-cpu") + 1], "max")
            self.assertEqual(machine[machine.index("-m") + 1], "3072")
            self.assertEqual(monitor.call_args.args[-1], "query-kvm")
            before = Mock()
            run.reset_mock()
            with (patch.object(lab.os, "access", return_value=True), patch.dict(os.environ, SOLO_LAB_TCG="0"),
                  self.assertRaisesRegex(ValueError, "original lab accelerator")):
                launch("prod", before_start=before)
            before.assert_not_called()
            run.assert_not_called()
            with patch.object(lab.os, "access", return_value=True), patch.dict(os.environ, SOLO_LAB_TCG="0"):
                with self.assertRaisesRegex(ValueError, "KVM primary"):
                    start("edge", home / "disk")
                self.assertFalse((home / "edge").exists())
                run.assert_not_called()
            monitor.side_effect = None
            monitor.return_value = {"running": True, "enabled": True}
            with self.assertRaisesRegex(ValueError, "live accelerator"):
                launch("prod")
            with self.assertRaisesRegex(ValueError, "live accelerator"):
                scope["pin"]("prod")
            (home / "prod" / "current" / "accelerator").unlink()
            with patch.object(lab.os, "access", return_value=True), patch.dict(os.environ, SOLO_LAB_TCG="0"):
                launch("prod")
                with patch.object(lab, "stopped", return_value=False):
                    self.assertEqual(scope["machine"]("edge", False, False), ("kvm", "host"))
                    monitor.return_value = {"enabled": False}
                    with self.assertRaisesRegex(ValueError, "live accelerator"):
                        start("edge", home / "disk")
                    self.assertFalse((home / "edge").exists())
            self.assertIn("q35,accel=kvm", run.call_args.args)
            self.assertIn("host", run.call_args.args)

    def test_only_confirmed_emulation_extends_the_lab_controller_wait(self):
        (self.work / "fingerprint").write_text("test")
        for mode, enabled in (("tcg", False), ("kvm", True)):
            (self.work / "accelerator").write_text(mode)
            with (self.subTest(mode=mode), patch.object(lab, "network"),
                  patch.object(lab, "monitor", return_value={"running": True, "enabled": enabled}),
                  patch.object(lab, "controller_env", return_value={}),
                  patch.object(lab, "run") as run, patch.object(lab, "evidence") as evidence):
                lab.core(self.root)
                self.assertEqual("--tcg-lab" in run.call_args.args, mode == "tcg")
                evidence.assert_called_once_with(self.root, "test-install")
            guest = Mock(work=self.work, data=self.root, token=self.token)
            with (patch.object(lab, "monitor", return_value={"enabled": enabled}),
                  patch.object(platform, "controller_env", return_value={"SOLO_VPS_DATA_DIR": str(self.root)}),
                  patch.object(platform, "run") as run):
                platform.Guest.make(guest, "coolify-evaluation-init")
                kw = run.call_args.kwargs
                self.assertEqual(kw["timeout"], 1800 if enabled else 9000)
                self.assertEqual(kw["env"].get("ANSIBLE_PIPELINING"), None if enabled else "true")
                self.assertEqual(kw["env"].get("ANSIBLE_SSH_TIMEOUT"), None if enabled else "60")
                self.assertEqual(kw["env"].get("ANSIBLE_TIMEOUT"), None if enabled else "60")
                self.assertIn("ConnectTimeout=" + ("15" if enabled else "60"), kw["env"]["ANSIBLE_SSH_COMMON_ARGS"])
                self.assertIn("ControlMaster=no", kw["env"]["ANSIBLE_SSH_ARGS"])
                self.assertIn("StrictHostKeyChecking=yes", kw["env"]["ANSIBLE_SSH_COMMON_ARGS"])
            with (patch.object(lab, "network"), patch.object(lab, "monitor",
                  return_value={"running": True, "enabled": not enabled}),
                  patch.object(lab, "run") as run, self.assertRaisesRegex(ValueError, "accelerator")):
                lab.core(self.root)
            run.assert_not_called()

    def test_emulation_is_explicit_and_never_qualifies_for_resource_comparisons(self):
        with patch.object(lab.os, "access", return_value=False), patch.dict(os.environ, SOLO_LAB_TCG="0"):
            with self.assertRaisesRegex(ValueError, "KVM access"):
                lab.acceleration_options()
            os.environ["SOLO_LAB_TCG"] = "yes"
            with self.assertRaisesRegex(ValueError, "SOLO_LAB_TCG"):
                lab.acceleration_options()
            os.environ["SOLO_LAB_TCG"] = "1"
            self.assertEqual(lab.acceleration_options(), ("tcg", "max", 900))
        (self.work / "version").write_text("26.04")
        (self.work / "image-sha256").write_text("0" * 64)
        (self.work / "accelerator").write_text("tcg")
        for enabled in (True, None, 0):
            with patch.object(lab, "monitor", return_value={"enabled": enabled}):
                with self.assertRaisesRegex(ValueError, "accelerator"):
                    lab.evidence(self.root, "boot")
        target = self.root / "results" / self.token / "lab.jsonl"
        self.assertFalse(target.exists())
        with patch.object(lab, "monitor", return_value={"enabled": False}), \
                patch.object(proof, "tree_fingerprint", return_value="test"):
            lab.evidence(self.root, "boot")
        self.assertEqual(json.loads(target.read_text())["guest"], "QEMU/TCG")
        guest = Mock(work=self.work)
        with patch.object(v22_measure, "monitor", return_value={"enabled": False}):
            with self.assertRaisesRegex(ValueError, "KVM"):
                v22_measure.benchmark(guest)
        guest.stamp.assert_not_called()

    def test_core_provenance_retains_scope_and_hash_without_identifiers(self):
        (self.work / "version").write_text("26.04")
        (self.work / "image-sha256").write_text("0" * 64)
        with patch.object(lab, "monitor", return_value={"enabled": True}), \
                patch.object(proof, "tree_fingerprint", return_value="git:" + "a" * 40):
            lab.evidence(self.root, "boot")
            result = self.root / "results" / self.token
            (result / "clean-target-evidence.json").write_text("{}")
            lab.evidence(self.root, "test-install")
        raw = (result / "lab.jsonl").read_text()
        self.assertNotIn(self.token, raw)
        self.assertNotIn(lab.GUEST, raw)
        self.assertNotIn(str(self.root), raw)
        boot, core = map(json.loads, raw.splitlines())
        self.assertEqual(boot["guest"], "QEMU/KVM")
        self.assertEqual(core["core_sha256"], hashlib.sha256(b"{}").hexdigest())

    def test_postcheck_commits_the_digest_of_the_decrypted_stream_verified_on_the_guest(self):
        (self.work / "version").write_text("13")
        (self.work / "image-sha256").write_text("a" * 64)
        (self.work / "commit").write_text("9" * 40)
        guest = Mock(work=self.work, version="13")
        postcheck = platform.Guest.postcheck
        guest.postcheck.side_effect = lambda: postcheck(guest)
        guest.stable_cli.return_value = '{"reason_code":"CURRENT","installed":"4.7.11"}'
        guest.backup.return_value = self.root
        raw = b"verified-data"
        path = self.root / "results" / self.token / "lab.jsonl"
        with patch.object(platform, "Guest", return_value=guest), \
                patch.object(lab, "monitor", return_value={"enabled": True}), \
                patch.object(platform, "run", return_value=Mock(stdout=raw)), \
                patch.object(platform, "check_export"), patch.object(proof, "tree_fingerprint", return_value="test"):
            guest.fixture.side_effect = RuntimeError("database check failed")
            with self.assertRaisesRegex(RuntimeError, "database check failed"):
                lab.platform_action(self.root, "test-postcheck", "guided")
            self.assertFalse(path.exists())
            guest.fixture.side_effect = None
            lab.platform_action(self.root, "test-postcheck", "guided")
            with self.assertRaisesRegex(ValueError, "digest"):
                lab.evidence(self.root, "test-postcheck")
        self.assertEqual(guest.transfer.call_args.args[1], raw)
        self.assertEqual(json.loads(path.read_text())["archive_sha256"], hashlib.sha256(raw).hexdigest())

    def test_export_rejects_mismatch_duplicates_and_tampering(self):
        files = {"release": b"4.7.10", "counts": b"1|1|42", "canary": b"random",
                 "app.dump": b"PGDMP", "coolify-db.dump": b"PGDMP", "control-plane.tar.gz": b"fixture"}
        hashes = {n: hashlib.sha256(files[n]).hexdigest() for n in platform.EXPORTS[:2]}
        files["checkpoint.json"] = json.dumps({"files": hashes}).encode()

        def archive(extra=None):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as tar:
                for name, data in list(files.items()) + (extra or []):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            return stream.getvalue()

        self.assertEqual(platform.check_export(archive(), "4.7.10"), hashlib.sha256(b"random").hexdigest())
        with self.assertRaises(ValueError):
            platform.check_export(archive(), "4.7.8")
        for name in ("release", "../extra"):
            with self.assertRaises(ValueError):
                platform.check_export(archive([(name, b"x")]), "4.7.10")
        files["coolify-db.dump"] += b"x"
        with self.assertRaises(ValueError):
            platform.check_export(archive(), "4.7.10")

    def test_failed_core_never_advances_to_another_guest(self):
        with patch.object(lab, "create") as create, patch.object(lab, "destroy") as destroy, \
                patch.object(lab, "core", side_effect=ValueError("failed")), self.assertRaises(ValueError):
            lab.suite(self.root, "full")
        create.assert_called_once_with(self.root, "26.04")
        destroy.assert_not_called()

    def test_full_matrix_is_serial_and_restores_to_new_guest(self):
        calls = []
        with ExitStack() as stack:
            for action in ("create", "core", "destroy"):
                stack.enter_context(patch.object(lab, action, side_effect=lambda *args, name=action:
                                                 calls.append((name, *args[1:]))))
            guests = [Mock(token=self.token, work=self.work) for _ in range(17)]
            guests[-1].work = self.root
            (self.root / "commit").touch()
            (self.root / "stable-verified").write_text("4.7.11\n")
            stack.enter_context(patch.object(lab, "evidence"))
            stack.enter_context(patch.object(platform, "Guest", side_effect=guests))
            lab.suite(self.root, "full")
        self.assertEqual(calls, [("create", "26.04"), ("core",), ("destroy",),
                                 ("create", "24.04"), ("core",), ("destroy",),
                                 ("create", "13"), ("core",), ("destroy",),
                                 ("create", "26.04"), ("destroy",),
                                 ("create", "24.04"), ("destroy",), ("create", "24.04"), ("destroy",),
                                 ("create", "24.04"), ("destroy",)])
        guests[2].reviewed.assert_called_once()
        guests[7].stable.assert_called_once()
        guests[9].postcheck.assert_called_once_with()
        guests[11].recover.assert_called_once_with(self.root / "backups" / (self.token + "-4.7.10"))
        guests[13].replay.assert_called_once_with()
        guests[14].recover_stable.assert_called_once_with(self.root / "backups" / (self.token + "-4.7.11"))
        guests[16].stable_replay.assert_called_once_with()
