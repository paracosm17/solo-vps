"""No daemon, external endpoint or owner credentials. All histories are synthetic."""
from base64 import b64encode
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from metrics import receiver, sensor, series as s
from scripts import chart_local as native, chart_probe as web, operator_charts as command
from scripts.existing_common import Stop, digest, encode, read

SITE = "observer.example.com"
ALIAS = "front"
KEY = os.urandom(32)
PASSWORD = os.urandom(32).hex().encode()
AUTH = "Basic " + b64encode(b"owner:" + PASSWORD).decode()


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "history.sqlite"
        self.now = s.now()
        self.rows = [[self.now - n * 10_000, 100*n, 4700, "proc"] for n in (3, 2, 1)]
        s.create(self.path, ALIAS)

    def test_linux_semantics_and_gaps(self):
        mem = "MemTotal:  100 kB\nMemAvailable:  36 kB\n"
        first = sensor.tick("cpu 1 1 1 1 1 1 1 1 1 1", mem)
        second = sensor.tick("cpu 11 1 1 51 21 11 1 11 9 10", mem)
        self.assertEqual(sensor.sample(first, second, 9, 10), (9, 3000, 6400, "proc"))
        self.assertIsNone(sensor.sample(second, first, 11, 10))
        self.assertIsNone(sensor.sample(first, first, 11, 10))
        for duration in (0, 8, 16):
            self.assertIsNone(sensor.sample(first, second, 9, duration))
        with self.assertRaises(s.Invalid):
            sensor.tick("cpu 1 1 1 1 1 1 1 1", mem + mem)

    def test_recognize_only_canonical_rows_and_challenge(self):
        raw = s.packet(ALIAS, self.rows, self.now)
        sig = s.sign(KEY, raw)
        self.assertEqual(s.authenticate(ALIAS, KEY, raw, sig, self.now+60_000), self.rows)
        for node, body, signature, then in (
                ("other", raw, sig, self.now), (ALIAS, raw+b" ", sig, self.now),
                (ALIAS, raw, sig, self.now+60001), (ALIAS, raw, sig, self.now-60001),
                (ALIAS, raw, s.proof(KEY, raw), self.now)):
            with self.assertRaises(s.Invalid):
                s.authenticate(node, KEY, body, signature, then)
        for body in (raw.replace(b'"schema":1', b'"schema":true'),
                     raw.replace(b'"schema":1', b'"schema":1,"schema":1'),
                     raw.replace(b'"schema":1', b'"schema":1,"private":1')):
            with self.assertRaises(s.Invalid):
                s.authenticate(ALIAS, KEY, body, s.sign(KEY, body), self.now)
        challenge = s.encode(dict(node=ALIAS, nonce="c"*32, sent_ms=self.now, sample=None))
        self.assertEqual(s.challenge(ALIAS, KEY, challenge, s.proof(KEY, challenge), self.now), ("c"*32, None))
        with self.assertRaises(s.Invalid):
            s.challenge(ALIAS, KEY, challenge, s.proof(KEY, challenge, response=True), self.now)
        for bad in ([], self.rows[::-1], self.rows[:1]*2, [[self.now, 1.0, 4, "proc"]],
                    [[self.now+1, 1, 0, "proc"]], [[self.now-s.WEEK-1, 1, 0, "proc"]],
                    [[self.now, True, 50, "proc"]], [[self.now, 12, -1, "proc"]],
                    [[self.now, 0, 10001, "proc"]], [[self.now, 0, 10000, "private"]]):
            with self.assertRaises(s.Invalid):
                s.validate(bad, self.now)
        with self.assertRaises(s.Invalid):
            s.packet(ALIAS, [[self.now+i, 1, 2, "proc"] for i in range(513)], self.now+520)

    def test_replay_conflict_and_expiry(self):
        old = [self.now-s.WEEK, 0, 10000, "sysstat"]
        ack = s.accept(self.path, ALIAS, [old] + self.rows, self.now)
        self.assertEqual(ack, s.accept(self.path, ALIAS, self.rows, self.now))
        with self.assertRaises(s.Invalid):
            s.accept(self.path, ALIAS, [[self.now-40_000, 4, 5, "proc"],
                                        [self.rows[-1][0], 7, 8, "proc"]], self.now+1)
        self.assertEqual(len(s.window(self.path, ALIAS, self.now)["points"]), 4)
        s.accept(self.path, ALIAS, self.rows, self.now+1)
        self.assertEqual(s.encode(s.window(self.path, ALIAS, self.now+1, archive=True)["points"]), s.encode(self.rows))
        with self.assertRaises(s.Invalid):
            s.window(self.path, ALIAS, self.now+180_000, archive=True)
        with self.assertRaises(s.Invalid):
            s.window(self.path, "other", self.now)
        with self.assertRaises(s.Invalid):
            s.create(self.path, ALIAS)
        self.assertEqual(len(s.window(self.path, ALIAS, self.now)["points"]), 3)

    def test_dirty_journal_recovery_preserves_committed_data(self):
        s.accept(self.path, ALIAS, self.rows, self.now)
        # Force cache spill with an incomplete write to a disposable database.
        src = """
import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size=2")
db.execute("PRAGMA synchronous=FULL")
db.execute("BEGIN IMMEDIATE")
db.execute("DELETE FROM history")
db.executemany("INSERT INTO history VALUES(?,?,?,?)", ((t, 1, 2, 'proc') for t in range(8000)))
os._exit(12)
"""
        result = subprocess.run([sys.executable, "-IB", "-c", src, self.path], capture_output=True)
        self.assertEqual(result.returncode, 12)
        self.assertGreater(Path(str(self.path)+"-journal").stat().st_size, 512)
        with self.assertRaises(sqlite3.OperationalError):
            s.window(self.path, ALIAS, self.now)
        s.reopen(self.path, ALIAS)
        self.assertEqual(s.encode(s.window(self.path, ALIAS, self.now)["points"]), s.encode(self.rows))

    def test_atomic_publication_survives_interrupted_directory_sync(self):
        out = self.folder / "test.sqlite"
        with patch.object(s, "sync", side_effect=OSError):
            with self.assertRaises(OSError):
                s.create(out, ALIAS, self.rows, self.now)
        self.assertEqual(out.stat().st_nlink, 1)
        s.reopen(out, ALIAS)
        self.assertEqual(s.encode(s.window(out, ALIAS, self.now)["points"]), s.encode(self.rows))

    def test_refuse_link_and_schema_change(self):
        link = self.folder / "alias"
        link.symlink_to(self.path)
        with self.assertRaises(s.Invalid):
            s.window(link, ALIAS, self.now)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE other(secret TEXT)")
        with self.assertRaises(s.Invalid):
            s.window(self.path, ALIAS, self.now)

    def test_ack_loss_restart_and_receiver_epoch(self):
        points = [[self.now-i*10000, 12, 21, "proc"] for i in range(1024, 0, -1)]
        s.accept(self.path, ALIAS, points, self.now)
        remote = self.folder / "viewer.db"
        s.create(remote, ALIAS)
        seen = []
        def send(body):
            rows = s.authenticate(ALIAS, KEY, body, s.sign(KEY, body), self.now)
            seen.append(rows)
            return s.accept(remote, ALIAS, rows, self.now)

        def lost(body):
            send(body)
            raise OSError("disconnected")

        with patch.object(s, "now", return_value=self.now):
            with self.assertRaises(OSError):
                sensor.deliver(self.path, ALIAS, 0, None, lost)
            self.assertEqual(seen[0], points[-6:])
            cursor = 0
            epoch = None
            for _ in range(2):
                cursor, epoch, _ = sensor.deliver(self.path, ALIAS, cursor, epoch, send)
            self.assertEqual(cursor, points[-1][0])
            remote.unlink()
            s.create(remote, ALIAS)
            cursor, current, _ = sensor.deliver(self.path, ALIAS, cursor, epoch, send)
            self.assertNotEqual(current, epoch)
            self.assertEqual(cursor, 0)
            for _ in range(2):
                cursor, current, _ = sensor.deliver(self.path, ALIAS, cursor, current, send)
            self.assertEqual(s.window(self.path, ALIAS, self.now), s.window(remote, ALIAS, self.now))

    def test_restore_archive_and_never_overlay(self):
        s.accept(self.path, ALIAS, self.rows, self.now)
        raw = s.encode(s.window(self.path, ALIAS, self.now, archive=True))
        archive = self.folder / "solo-charts"
        archive.mkdir(mode=0o700)
        source = archive / (ALIAS+".json")
        source.touch(mode=0o600)
        source.write_bytes(raw)
        self.assertEqual(command.restore(archive)["pairs"], 3)
        target = archive / "history.sqlite"
        before = target.read_bytes()
        with self.assertRaises(Stop):
            command.restore(archive)
        self.assertEqual(before, target.read_bytes())
        for changed in (raw+b" ", raw.replace(b"front", b"other"), raw.replace(b"proc", b"sysstat")):
            with self.assertRaises(s.Invalid):
                s.validate_archive(changed, ALIAS)

    def test_graph_has_gaps_source_and_fixed_scale(self):
        a = [self.now-6*60_000, 10000, 10000, "sysstat"]
        b = [self.now-10_000, 6000, 100, "proc"]
        c = [self.now-5000, 0, 10000, "proc"]
        one = receiver.sparklines(ALIAS, [a,b,c], self.now)
        self.assertIn("·"*19+"▅", one)
        self.assertIn("·"*19+"█", one)
        self.assertIn("Stale", receiver.sparklines(ALIAS, [a], self.now))
        self.assertNotIn("Stale", one)

    def test_owner_progress_rejects_dropped_recent_history(self):
        cutoff = self.now - s.WEEK
        old = dict(now_ms=self.now, points=[[cutoff, 0, 0, "sysstat"], *self.rows])
        fresh = dict(now_ms=self.now+1, points=self.rows+[[self.now+1, 1, 2, "proc"]])
        web.progress(old, fresh)
        for bad in (fresh["points"][2:], fresh["points"][:-1],
                    [[self.rows[0][0], 20, 10, "proc"], *fresh["points"][1:]]):
            with self.assertRaisesRegex(Stop, "CHECK_PROGRESS"):
                web.progress(old, dict(fresh, points=bad))

    def test_native_model_values(self):
        self.assertEqual(native.values([[1000, 2.5], [2000, 0]], 1500, 3000), {2000: 0})
        for bad in ([[2000, None]], [[2000, 1], [2000, 1]], [[2000, -1]], [[2000, 101]], [[2000, True]]):
            with self.assertRaises(Stop):
                native.values(bad, 1500, 3000)


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.path = Path(tmp.name) / "incoming.sqlite"
        s.create(cls.path, ALIAS)
        srv = receiver.Receiver(("127.0.0.1", 0), cls.path, ALIAS, SITE, KEY, digest(PASSWORD).encode())
        cls.server = srv
        cls.addClassCleanup(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        t.start()
        cls.addClassCleanup(t.join, 3)
        cls.addClassCleanup(srv.shutdown)

    def request(self, path, *, method="GET", auth=None, body=None, host=SITE, headers=(), proto="https"):
        with closing(http.client.HTTPConnection(*self.server.server_address, timeout=5)) as client:
            client.putrequest(method, path, skip_host=True)
            client.putheader("Host", host)
            client.putheader("X-Forwarded-Proto", proto)
            if auth:
                client.putheader("Authorization", auth)
            if body is not None:
                client.putheader("Content-Type", "application/json")
                client.putheader("Content-Length", str(len(body)))
            for name, value in headers:
                client.putheader(name, value)
            client.endheaders(body)
            with client.getresponse() as r:
                return r.status, r.read(), r.headers

    def test_assets_need_owner_and_https(self):
        for path in ("/", "/?lang=ru", "/?lang=zh-CN", "/charts.js", "/charts.css", "/history.json"):
            for token in (None, "Bearer fake", "Basic abc", "Basic " + b64encode(b"owner:bad").decode()):
                status, raw, headers = self.request(path, auth=token)
                self.assertEqual((status,raw), (401,b""))
                self.assertIn("no-store", headers["Cache-Control"])
            status, raw, headers = self.request(path, auth=AUTH)
            self.assertEqual(status, 200)
            self.assertTrue(raw)
            self.assertIn("script-src 'sha384-", headers["Content-Security-Policy"])
            self.assertIn("connect-src https://"+SITE+"/history.json", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Frame-Options"], "DENY")
            self.assertEqual(headers["Referrer-Policy"], "no-referrer")
            self.assertNotIn("Access-Control-Allow-Origin", headers)
            self.assertEqual(self.request(path, auth=AUTH, method="HEAD")[:2], (200, b""))
            self.assertEqual(self.request(path, auth=AUTH, host="other.example.com")[0],404)
            self.assertEqual(self.request(path, auth=AUTH, proto="http")[0],404)
        for path in ("/history.json?token=not-a-token", "/index.html?lang=other", "//history.json", "/private"):
            self.assertEqual(self.request(path, auth=AUTH)[0],404)
        self.assertEqual(self.request("/", auth=AUTH, headers=(("Authorization",AUTH),))[0],404)
        self.assertEqual(self.request("/", auth=AUTH, headers=(("Host",SITE),))[0],404)

    def test_atomic_write_and_private_sample_receipt(self):
        now = s.now()
        points = [[now-n*10000, n, 5000, "proc"] for n in (3,2,1)]
        body = s.packet(ALIAS, points, now)
        sig = ("X-Edge-Signature",s.sign(KEY,body))
        for headers in ((), (sig,sig), (sig,("Content-Length",str(len(body)))),
                        (sig,("Cookie","not-a-cookie")), (sig,("Content-Encoding","gzip"))):
            self.assertEqual(self.request(s.POST, method="POST", body=body, headers=headers)[0],404)
        self.assertEqual(self.request(s.PROBE, method="POST", body=body, headers=(sig,))[0],404)
        self.assertEqual(self.request(s.POST, method="POST", body=body+b" ", headers=(sig,))[0],404)
        self.assertEqual(s.window(self.path, ALIAS, now)["points"], [])
        receipts = []
        for _ in range(2):
            status, raw, headers = self.request(s.POST, method="POST", body=body, headers=(sig,))
            self.assertEqual((status,raw),(204,b""))
            epoch = headers["X-Edge-Epoch"]
            self.assertRegex(epoch, r"^[0-9a-f]{32}$")
            receipts.append(epoch)
        self.assertEqual(receipts[0],receipts[1])
        self.assertEqual(s.decode(self.request("/history.json",auth=AUTH)[1])["points"],points)
        kit = dict(node=ALIAS,site=SITE,ingest=KEY.hex())
        def loopback(site, method, path, status, *, body=None, headers=None, limit=0):
            self.assertEqual(site, SITE)
            user = dict(headers or {})
            if body is not None:
                self.assertEqual(user.pop("Content-Type"), "application/json")
            result, data, received = self.request(path, method=method, body=body, headers=user.items())
            self.assertEqual(result,status)
            self.assertLessEqual(len(data),limit)
            return data, received
        with patch.object(web, "request", side_effect=loopback):
            self.assertEqual(web.probe(kit)[0],3)
            self.assertTrue(web.report(kit,s.digest(s.encode(points[-1])))[2])
            self.assertFalse(web.report(kit,"0"*64)[2])


class Configuration(unittest.TestCase):
    def test_generated_files_are_separate_and_repeat_refuses(self):
        with tempfile.TemporaryDirectory() as where:
            state = Path(where) / "solo-charts"
            state.mkdir(0o700)
            args = SimpleNamespace(action="init",state=state,node=ALIAS,site=SITE)
            response = command.execute(args)
            self.assertEqual(response["reason_code"],"PAIR_CREATED")
            original = {p.name: read(p) for p in state.iterdir()}
            view, send = (json.loads(original[k]) for k in ("viewer.json","sensor.json"))
            self.assertEqual(view["ingest"],send["ingest"])
            self.assertNotIn("reader_sha256",send)
            self.assertEqual(view["reader_sha256"],digest(original[command.PASSWORD]))
            self.assertNotIn(view["ingest"],str(response))
            self.assertNotIn(original[command.PASSWORD],encode(response))
            with self.assertRaisesRegex(Stop,"DIRECTORY_NOT_EMPTY"):
                command.execute(args)
            self.assertEqual(original,{p.name: read(p) for p in state.iterdir()})
            for site in ("https://example.org", "a", "127.0.0.1", "test.local", "a.example.org/x", "UP.net"):
                with self.assertRaises(Stop):
                    command.valid(dict(view,site=site),"viewer")

    def test_systemd_credentials_enforce_exact_acl(self):
        parts = [(1,4,0xffffffff),(2,4,65000),(4,0,0xffffffff),(16,4,0xffffffff),(32,0,0xffffffff)]
        metadata = SimpleNamespace(st_uid=0,st_gid=0,st_mode=0o100440)
        with patch.object(os,"geteuid",return_value=65000), patch.object(os,"fstat",return_value=metadata):
            for index in range(6):
                fields = list(parts)
                if index:
                    t,r,u = fields[index-1]
                    fields[index-1] = t,4-r,u
                acl = struct.pack("<I",2) + b"".join(struct.pack("<HHI",*a) for a in fields)
                with patch.object(os,"getxattr",return_value=acl):
                    if index:
                        with self.assertRaises(s.Invalid):
                            sensor.systemd_acl(8,4)
                    else:
                        sensor.systemd_acl(8,4)

    def test_approval_covers_all_assets_before_install(self):
        from scripts import chart_service as service
        payload = service.files()
        ticket = dict(service=service.service_pin(payload))
        changed = dict(payload, **{"view/charts.js": payload["view/charts.js"] + b"\n"})
        with patch.object(service, "files", return_value=changed), patch.object(service, "publish") as publish:
            with self.assertRaisesRegex(Stop,"PLAN_CHANGED"):
                service.store({}, 60001, ticket)
            publish.assert_not_called()

    def test_receiver_uses_image_digest_and_no_published_port(self):
        from scripts import chart_service as service
        import yaml
        doc = yaml.safe_load(service.workload(ALIAS,SITE,60001))
        cfg, = doc["services"].values()
        self.assertNotIn("ports",cfg)
        self.assertTrue(cfg["read_only"])
        self.assertEqual(cfg["cap_drop"],["ALL"])
        self.assertRegex(cfg["image"],r"^python@sha256:[0-9a-f]{64}$")
        self.assertEqual([v["target"] for v in cfg["volumes"] if not v["read_only"]],["/state"])
        self.assertTrue(all(not v["bind"]["create_host_path"] for v in cfg["volumes"]))
        self.assertNotIn("docker.sock",str(doc))

    def test_override_or_changed_unit_before_start(self):
        from scripts import chart_sensor as install
        row = dict(User=install.NAME, DynamicUser="yes", LoadState="loaded", ActiveState="inactive",
                   FragmentPath=str(install.UNIT), DropInPaths="", NeedDaemonReload="no", MainPID="0")
        kit = dict(ingest=KEY.hex(), node=ALIAS, site=SITE)
        def probe(**kw):
            with patch.object(install,"independent"), patch.object(install,"protected"), \
                 patch.object(install,"fixed"), patch.object(install,"read",side_effect=[encode({}),KEY]), \
                 patch.object(install.os,"listdir",return_value=["sensor.py","series.py","private"]), \
                 patch.object(install,"properties",return_value=dict(row,**kw)):
                return install.effective(kit,{},running=False)
        self.assertEqual(probe(),row)
        for issue in (dict(DropInPaths="/tmp/other"),dict(NeedDaemonReload="yes"),dict(FragmentPath="/tmp/unit")):
            with self.assertRaisesRegex(Stop,"SERVICE_DRIFT"):
                probe(**issue)

    def test_interrupted_unit_and_new_user_are_not_repaired_by_starting(self):
        from scripts import chart_sensor as install
        kit = dict(ingest=KEY.hex(), node=ALIAS, site=SITE)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            with patch.object(install, "BASE", path):
                binding = dict(boot="b", schema=2, system="debian-13-amd64")
                ticket = dict(binding, boot="a", unit=digest(install.unit(kit)))
            (path / 'private').mkdir()
            (path / 'private/intent').write_bytes(encode(ticket))
            for name in ("sensor.py", "series.py"):
                (path / name).touch()
            fixed = install.fixed
            def existing(p, data):
                if p.name.endswith(".service"):
                    fixed(p, data)
            with patch.object(install, "BASE", path), patch.object(install, "UNIT", path / "missing.service"), \
                 patch.object(install, "independent"), patch.object(install, "protected"), \
                 patch.object(install, "read", side_effect=[encode(ticket), encode(ticket), KEY] * 3), \
                 patch.object(install, "fixed", side_effect=existing), patch.object(install, "system") as system:
                for action in ("status", "plan", "apply"):
                    with self.assertRaisesRegex(Stop, "INSPECT_UNIT"):
                        install.sensor(kit, binding, action, digest(encode(ticket)), lambda: None)
                system.assert_not_called()
        with patch.object(install.pwd, "getpwnam", return_value=object()):
            with self.assertRaisesRegex(Stop, "USER_CONFLICT"):
                install.unassigned()

    def test_current_sensor_process_has_no_privileges(self):
        from scripts import chart_sensor as install
        st = "Uid:\t62601 62601 62601 62601\nGid:\t62601 62601 62601 62601\nNoNewPrivs:\t1\nCapEff:\t00\n"
        user = SimpleNamespace(pw_uid=62601, pw_gid=62601)
        with patch.object(install.pwd, "getpwnam", return_value=user):
            with patch.object(Path, "read_text", return_value=st):
                install.process({"MainPID": "567"})
            for text in (st.replace("62601", "0", 1), st.replace("1\nCap", "0\nCap"),
                         st.replace("00", "10"), st.replace("Gid:", "Other:")):
                with patch.object(Path, "read_text", return_value=text):
                    with self.assertRaisesRegex(Stop, "CHECK_COLLECTOR"):
                        install.process({"MainPID": "567"})
