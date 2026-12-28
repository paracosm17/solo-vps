"""The four-hour gate reads every result. A header or one final success is insufficient."""
from io import BytesIO
import unittest
from experiments.topology.lab import v19_report as report


REVISION = "1" * 40
WITNESS = dict(revision=REVISION, reader_files=203)


def series():
    yield dict(type="start", schema=report.SCHEMA, interval_ms=report.INTERVAL,
               slots=report.SLOTS, stop=report.STOP, power=report.POWER, **WITNESS)
    for index in range(report.SLOTS + 1):
        due = report.INTERVAL*index
        result = "REFUSED" if report.STOP < index <= report.POWER else "OK"
        yield dict(type="sample", slot=index, controller=dict(start=due+1, end=due+54, result="OK"),
                   worker=dict(start=due+1, end=due+430, result=result))
        if index % report.AUDIT == 0:
            yield dict(type="audit", slot=index, start=due+2, end=due+3000, heartbeat_age=40,
                       usage=5500, charged=8200, available=7000, disk=8000, free=100000, oom=0, leases=True, runtime=True)
        if index in (report.STOP, report.POWER):
            yield dict(type="stop" if index == report.STOP else "power", at=due+540, end=due+590)
    yield dict(type="complete", at=due+12000, verified=True, **WITNESS)


class Coverage(unittest.TestCase):
    def test_metrics(self):
        events = list(series())
        result = report.qualify(events, REVISION, 203)
        self.assertEqual((result["elapsed_ms"], result["audits"]), (14400000, 49))
        self.assertEqual(result["controller"]["successful"], 961)
        route = result["worker"]
        self.assertEqual((route["attempted"], route["successful"], route["categories"]), (961, 956, {"REFUSED": 5}))
        self.assertEqual((route["max_success_gap_ms"], route["consecutive"]), (90000, 5))

    def test_no_return_until_power(self):
        events = list(series())
        row = next(e for e in events if e.get("slot") == report.STOP+2)
        row["worker"]["result"] = "OK"
        with self.assertRaisesRegex(ValueError, "worker still available"):
            report.qualify(events, REVISION, 203)

    def test_revision_and_reader_must_match(self):
        for update in ({"revision": "2" * 40}, {"reader_files": 202}, {"reader_files": True}):
            for idx in (0, -1):
                events = list(series())
                events[idx].update(update)
                with self.assertRaises(ValueError):
                    report.qualify(events, REVISION, 203)
        with self.assertRaises(ValueError):
            report.qualify(list(series()), "2" * 40, 203)

        altered = list(series())
        altered[0]["reader_files"] = altered[-1]["reader_files"] = 1
        with self.assertRaises(ValueError):
            report.qualify(altered, REVISION, 203)

    def test_truncated_or_duplicated_run(self):
        events = list(series())
        for altered in [events[:-1], events[:14]+events[15:], events[:14]+events[13:],
                        [e for e in events if e["type"] != "stop"],
                        [e for e in events if e.get("slot") != report.POWER],
                        [e for e in events if e.get("slot") != report.STOP-1],
                        [e for e in events if e.get("type") != "audit"]]:
            with self.assertRaises(ValueError):
                report.qualify(altered, REVISION, 203)
        for value in (b"{}", b'{"a":1,"a":2}\n', b"\xff\n"):
            with self.assertRaises(ValueError):
                report.read(BytesIO(value))

    def test_bad_witness(self):
        for data in (dict(heartbeat_age=300), dict(runtime=False), dict(disk=25000), dict(oom=1),
                     dict(usage=10400, charged=10400), dict(charged=4000), dict(available=250), dict(leases=False), dict(slot=True), dict(end=130000)):
            events = list(series())
            events[2].update(data)
            with self.assertRaises(ValueError):
                report.qualify(events, REVISION, 203)

    def test_actual_interruption_and_bounded_recovery_required(self):
        for slot, path, data in ((report.POWER, "worker", {"result": "OK"}),
                                  (report.STOP+1, "worker", {"result": "BODY"}),
                                  (report.STOP+1, "worker", {"result": "AUTH"}),
                                  (report.POWER+1, "worker", {"result": "PIN"}),
                                  (report.STOP-1, "worker", {"result": "TIMEOUT"}),
                                  (report.STOP+2, "controller", {"result": "SSH"}),
                                  (report.POWER+2, "worker", {"result": "DOCKER"}),
                                  (report.SLOTS, "controller", {"result": "SKIPPED"}),
                                  (33, "controller", {"start": 0}), (66, "worker", {"end": True})):
            events = list(series())
            row = next(e for e in events if e["type"] == "sample" and e["slot"] == slot)
            row[path].update(data)
            with self.assertRaises(ValueError):
                report.qualify(events, REVISION, 203)
        events = list(series())
        for row in events:
            if row["type"] == "sample" and report.POWER < row["slot"] <= report.STOP + 20:
                row["worker"]["result"] = "BOOT"
        with self.assertRaises(ValueError):
            report.qualify(events, REVISION, 203)


    def test_effect_must_start_in_its_own_slot(self):
        start = report.STOP * report.INTERVAL
        report.effect(report.STOP, start+1, start+2, start)
        late = start + report.INTERVAL
        for a, b in ((late, late), (start, late), (start-1, start)):
            with self.assertRaises(ValueError):
                report.effect(report.STOP, a, b, start)


class Transport(unittest.TestCase):
    def test_ssh(self):
        from experiments.topology.lab.v19_wire import ssh_failure
        for code, error, result in [
            (255, b"Connection reset by peer", "SSH"),
            (255, b"Permission denied (publickey)", "AUTH"),
            (255, b"Host key verification failed. Connection closed.", "PIN"),
            (255, b"WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!", "PIN"),
            (255, b"", "PROBE"), (91, b"", "IDENTITY"), (70, b"", "DOCKER"),
        ]:
            self.assertEqual(ssh_failure(code, error), result)

    def test_framing(self):
        import http.client
        import socket
        from experiments.topology.lab import v19_wire as wire
        for length, content, result in [
            (b"3", b"abc", "OK"), (b"4", b"abc", "BODY"), (b"3", b"xyz", "BODY"),
            (b"3\r\nContent-Length: 3", b"abc", "BODY"),
            (b"3\r\nTransfer-Encoding: chunked", b"abc", "BODY"),
            (b"3", b"ab", None),
        ]:
            first, second = socket.socketpair()
            with first, second:
                first.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + length + b"\r\n\r\n" + content)
                first.shutdown(socket.SHUT_WR)
                if result is None:
                    with self.assertRaises(http.client.IncompleteRead):
                        wire.body(second, b"abc", wire.milliseconds()+500)
                else:
                    self.assertEqual(wire.body(second, b"abc", wire.milliseconds()+500), result)

    def test_deadline_survives_each_read(self):
        from unittest.mock import Mock, patch
        from experiments.topology.lab import v19_wire as wire
        stream = Mock()
        stream.recv_into.return_value = 1
        reader = wire.Reader(stream, 1000)
        with patch.object(wire, "milliseconds", side_effect=[900, 990, 1000]):
            self.assertEqual(reader.readinto(bytearray(1)), 1)
            stream.settimeout.assert_called_with(.1)
            self.assertEqual(reader.readinto(bytearray(1)), 1)
            stream.settimeout.assert_called_with(.01)
            with self.assertRaises(TimeoutError):
                reader.readinto(bytearray(1))
        self.assertEqual(stream.recv_into.call_count, 2)


class ShutdownTiming(unittest.TestCase):
    def test_late_handshake_never_sends_power_command(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from scripts import solo_lab

        with tempfile.TemporaryDirectory() as folder, patch.object(solo_lab.socket, "socket") as factory:
            work = Path(folder).resolve()
            name = "svlab-0123456789abcdef"
            (work / "owner").write_text(name)
            client = factory.return_value.__enter__.return_value
            stream = client.makefile.return_value.__enter__.return_value
            stream.readline.side_effect = [b'{"QMP":{}}', b'{"return":{}}',
                                           b'{"return":{"name":"svlab-0123456789abcdef"}}']

            def miss_slot():
                begin = report.STOP * report.INTERVAL
                report.effect(report.STOP, begin, begin + report.INTERVAL, begin)

            with self.assertRaisesRegex(ValueError, "interruption timing"):
                solo_lab.monitor(work, "system_powerdown", before_command=miss_slot)
            self.assertEqual([call.args[0] for call in client.sendall.call_args_list],
                             [b'{"execute": "qmp_capabilities"}\n', b'{"execute": "query-name"}\n'])


class Driver(unittest.TestCase):
    """Use the actual series, worker checks, action ordering and log format. No guest or wall clock."""
    def exercise(self, *, drift=False, stalled=False):
        from concurrent.futures import Future
        import contextlib
        from io import StringIO
        import sys
        from pathlib import Path
        from types import SimpleNamespace as Fake
        from unittest.mock import patch
        import runpy
        from experiments.topology.lab import v19_wire

        class Inline(contextlib.AbstractContextManager):
            def __init__(self, size):
                self.size = size

            def submit(self, call, *args):
                future = Future()
                future.set_result(call(*args))
                return future

            def __exit__(self, *args):
                pass

        sent = []
        now = [0]

        def step(at):
            now[0] = at

        def monitor(_work, command, *, before_command=None):
            if command == "query-status":
                return dict(running=True)
            if stalled:
                step(now[0] + report.INTERVAL)
            before_command()
            sent.append(command)

        def launch(node, *, before_start):
            before_start()
            sent.append("start " + node)

        def read_worker():
            if len(sent) == 1:
                return "REFUSED", None
            boot = b"new" if sent else b"old"
            body = b"incorrect" if sent and drift else b"ok"
            return "OK", ([b"id", b"image", boot, b"0"], boot, b"lease", body)

        pair = Fake(work=lambda who: who, launch=launch,
                    lab=Fake(stopped=lambda _: True, owned=lambda work: work, monitor=monitor))
        fake = dict(pair=pair, v13_worker=Fake(witness=lambda: b"lease"), v13_network=Fake(),
                    v18_advisor=Fake(), v19_report=report, v19_wire=v19_wire)
        with patch.dict(sys.modules, fake):
            run = runpy.run_path(str(Path(report.__file__).with_name("v19_soak.py")))
        driver = run["run_series"]
        stream = StringIO()
        stream.fileno = lambda: 1
        worker = run["Worker"]

        def start():
            return ("hosts", dict(worker=worker(), controller=Fake(probe=lambda _: "OK")), b"ledger", b"lease", WITNESS)

        with patch.dict(driver.__globals__, preflight=start, identities=lambda: "hosts", exclusive=lambda: "hosts",
                        worker_read=read_worker, controller_witness=lambda: (b"ledger", 5),
                        live=lambda: None, capability=lambda _: None, provenance=lambda: WITNESS,
                        relative=lambda: now[0], snooze=step, ThreadPoolExecutor=Inline,
                        health=lambda: dict(usage=3800, available=5000, charged=4700, disk=7000, free=18000, oom=0),
                        os=Fake(fsync=lambda _: None)), contextlib.redirect_stdout(StringIO()):
            if stalled or drift:
                with self.assertRaisesRegex(ValueError, "interruption timing" if stalled else "unexpected failure"):
                    driver(stream)
                self.assertNotIn('"complete"', stream.getvalue())
            else:
                driver(stream)
        return sent, report.read(BytesIO(stream.getvalue().encode()))

    def test_driver_and_replay_use_same_events(self):
        sent, rows = self.exercise()
        self.assertEqual(sent, ["system_powerdown", "start edge"])
        result = report.qualify(rows, REVISION, 203)
        self.assertEqual(result["audits"], 49)
        self.assertEqual((result["controller"]["successful"], result["worker"]["errors"]), (961, 5))
        self.assertEqual(result["worker"]["categories"], {"REFUSED": 5})

    def test_unexpected_worker_body_blocks_completion(self):
        sent, rows = self.exercise(drift=True)
        self.assertEqual(rows[-1]["worker"]["result"], "BODY")
        with self.assertRaises(ValueError):
            report.qualify(rows, REVISION, 203)

    def test_suspended_during_shutdown_handshake(self):
        sent, rows = self.exercise(stalled=True)
        self.assertEqual(sent, [])
        self.assertEqual(rows[-1]["slot"], report.STOP)


class Reports(unittest.TestCase):
    def test_three_independent_new_reports(self):
        from experiments.topology.lab.v20_reports import bounds
        start, sampled = 500_000_000, 660_000_000
        previous, current = [start-10] * 3, [sampled-1] * 3
        self.assertTrue(bounds(start, previous, sampled, current))
        for index in range(3):
            for value in (0, previous[index], start, sampled-120_000_000):
                rows = current.copy()
                rows[index] = value
                self.assertFalse(bounds(start, previous, sampled, rows))
            rows = current.copy()
            rows[index] = sampled+1
            with self.assertRaises(ValueError):
                bounds(start, previous, sampled, rows)
        with self.assertRaises(ValueError):
            bounds(start, previous, sampled, current[:-1])
        with self.assertRaises(ValueError):
            bounds(start, previous, start-1, previous)
        self.assertFalse(bounds(start, current, sampled, current))

    def test_one_distinct_sensor_per_server(self):
        from experiments.topology.lab.v20_reports import matched
        rows = [[0, "a"*64], [15, "b"*64], [3, "c"*64]]
        seen = [value for _, value in rows]
        keys = [0, 15, 3]
        matched(rows, seen, keys)
        with self.assertRaises(ValueError):
            matched([[0, "a"*64], [3, "b"*64], [15, "c"*64]], seen, keys)
        for invalid in (seen[::-1], [seen[0], seen[2], seen[1]], seen[:-1], [seen[0]]*3):
            with self.assertRaises(ValueError):
                matched(rows, invalid, keys)
        with self.assertRaises(ValueError):
            matched(rows, seen, [0, 3, 16])

    def test_sensor_role_map_and_end_sample(self):
        from experiments.topology.lab.v20_reports import by_role, final_sample
        rows = [(0, 0, 800, 760), (1, 15, 800, 790), (2, 3, 800, 756)]
        before = by_role(rows)
        self.assertEqual(before, ([0, 15, 3], 800, [760, 790, 756]))
        for malformed in (rows[1:], rows[::-1], [*rows[:2], (1, 3, 800, 756)],
                          [*rows[:2], (2, 15, 800, 756)], [*rows[:2], (2, 3, 840, 756)]):
            with self.assertRaises(ValueError):
                by_role(malformed)
        final_sample(*before, before)
        for after in (([0, 3, 15], 810, before[2]), (before[0], 120000800, before[2]),
                      (before[0], 850, [760, 851, 756]), (before[0], 810, [760, 789, 756])):
            with self.assertRaises(ValueError):
                final_sample(*before, after)

    def test_sensor_rechecks_same_process_around_endpoint(self):
        from experiments.topology.lab.v20_reports import sensor
        from types import SimpleNamespace
        from unittest.mock import Mock

        def read(after):
            first = b"a"*64 + b" sha256:" + b"b"*64 + b" 2026-12-28T10:06:08Z 52 0 healthy true\n"
            rows = [first, b"https://panel.solo.test\n", after(first)]
            probe = Mock(side_effect=[SimpleNamespace(returncode=0, stdout=value) for value in rows])
            result = sensor("edge", invoke=probe)
            self.assertEqual(probe.call_count, 3)
            self.assertEqual(probe.call_args_list[0], probe.call_args_list[-1])
            return result

        self.assertTrue(read(lambda value: value))
        for old, new in ((b" 52 ", b" 56 "), (b"08Z", b"09Z"), (b" 0 ", b" 1 "), (b"a"*64, b"c"*64)):
            self.assertIsNone(read(lambda value: value.replace(old, new)))

    def test_protect_test_guest_mounts(self):
        from experiments.topology.lab.v20_reports import plain_paths
        cid = "1" * 64
        own = f"/var/lib/docker/containers/{cid}/hosts"
        plain_paths(cid, own, [{"Destination": "/var/run/docker.sock"}, {"Destination": "/app/db"}])
        with self.assertRaises(ValueError):
            plain_paths(cid, "/etc/hosts", [])
        for dest in ("/", "/etc", "/etc/ssl", "/etc/hosts", "/etc/ssl/certs",
                     "/etc/ssl/certs/ca-certificates.crt", "/tmp/../etc", "//etc/hosts"):
            with self.assertRaises(ValueError):
                plain_paths(cid, own, [{"Destination": dest}])


class DeployedWorker(unittest.TestCase):
    def test_samples_on_both_sides_and_inside_restart(self):
        from experiments.topology.lab.v20_cycle import summarize
        seq = [(i, i + 100, "OK") for i in range(1, 6000, 1000)]
        self.assertEqual(summarize(seq, 500, 4500), dict(samples=6, during=4, errors=0, max_gap_ms=1000))
        for bad in (seq[1:], seq[:-1], seq[:3] + seq[4:5] + [(12202, 12302, "OK")],
                    seq[:3] + [(3001, 3101, "IDENTITY")] + seq[4:], [*seq[:2], seq[1], *seq[2:]]):
            with self.assertRaises(ValueError):
                summarize(bad, 500, 4500)
        with self.assertRaisesRegex(ValueError, "controls"):
            summarize(seq, 1800, 3900)

    def test_reboot_is_distinct_from_redeployment(self):
        from experiments.topology.lab.v20_cycle import compare
        def snapshot(panel="controller", peer="first", identity="id", started="before", receipt="receipt"):
            return panel, (peer, [f"{identity} name image {started} 0", receipt])

        compare(snapshot(), snapshot(started="after"))
        for change in (dict(identity="other"), dict(panel="changed"), dict(peer="changed"),
                       dict(receipt="different"), dict(started="before")):
            with self.assertRaises(ValueError):
                compare(snapshot(), snapshot(**{"started": "after", **change}))
