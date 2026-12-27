"""The installer may replace the socket while leaving both clients running."""
from contextlib import ExitStack
from copy import deepcopy
import os
import socket
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from scripts import maintenance_clients as c
from scripts.existing_common import Stop


class SocketClients(TestCase):
    def setUp(self):
        old = [1, 9]
        self.origin = dict(daemon=dict(socket=old, invocation="1"*32, boot="b"*36),
                           clients={n: dict(id=i*64, pid=j, started="old", socket=old, image="image")
                                    for j, (n, i) in enumerate(zip(c.SERVICES, "ab"), 11)}, others="set")
        self.now = deepcopy(self.origin)
        self.now["daemon"].update(socket=[1, 11], invocation="2"*32)
        self.state = None
        self.restarts = []
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.mock("quiet")
        self.proxy = self.mock("confirm_proxy")
        self.sensor = self.mock("confirm_sensor")
        self.mock("sensor_floor", return_value=dict(clock=10**15+30, previous=10**15+15))
        self.mock("observe", side_effect=lambda: deepcopy(self.now))
        self.mock("timestamp", side_effect=range(10**15, 10**15 + 10))
        self.submit = self.mock("restart", side_effect=self.restart)

    def mock(self, name, **kwargs):
        return self.stack.enter_context(patch.object(c, name, **kwargs))

    def persist(self, state):
        self.state = deepcopy(state)

    def restart(self, ref):
        name, = [n for n, row in self.now["clients"].items() if row["id"] == ref]
        self.assertIn(name, self.state["attempts"])
        self.restarts.append(name)
        self.now["clients"][name].update(pid=32, started="new", socket=self.now["daemon"]["socket"])

    def reconcile(self):
        c.reconcile({}, self.origin, self.state, self.persist)

    def test_saved_root_context_cannot_redirect_local_actions(self):
        def docker(argv, **kwargs):
            # Model a saved, nonlocal default even with a clean shell environment.
            self.assertNotIn("DOCKER_CONTEXT", kwargs["env"])
            self.assertEqual(kwargs["env"]["HOME"], "/root")
            if argv[:3] != ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock"):
                self.fail("fell through to the saved remote context")
            return type("Result", (), {"returncode": 0, "stdout": argv[-1] + "\\n"})

        with patch.object(c.host.subprocess, "run", side_effect=docker) as run:
            for verb in ("inspect", "exec", "restart"):
                self.assertEqual(c.host.docker(verb, "a"*64), "a"*64)
            self.assertEqual(run.call_count, 3)

    def test_without_drift_no_restarts(self):
        self.now = deepcopy(self.origin)
        self.reconcile()
        self.submit.assert_not_called()

    def test_each_ack_can_disappear(self):
        def lose(ref):
            self.restart(ref)
            raise ConnectionError()
        self.submit.side_effect = lose
        for n in c.SERVICES:
            self.assertRaises(ConnectionError, self.reconcile)
            self.assertEqual(self.restarts[-1], n)
        self.reconcile()
        self.reconcile()
        self.assertEqual(self.restarts, list(c.SERVICES))
        self.sensor.assert_called_with(10**15+30)
        self.assertGreater(self.state["seen"][c.SENSOR]["floor"]["previous"], self.state["attempts"][c.SENSOR])

    def test_same_id_second_process_before_release_preserves_claim(self):
        self.reconcile()
        for name in c.SERVICES:
            with self.subTest(name=name):
                with patch.dict(self.now["clients"][name], pid=65, started="newer"):
                    self.assertRaisesRegex(Stop, "CLIENT_DRIFT", c.verify, self.origin, self.state)
                    self.assertRaisesRegex(Stop, "CLIENT_DRIFT", self.reconcile)
        self.assertEqual(self.restarts, list(c.SERVICES))

    def test_future_heartbeat_is_not_a_baseline(self):
        self.stack.close()
        with patch.object(c, "database", return_value="1000000000000000|1000000000000001"):
            self.assertRaisesRegex(Stop, "CHECK_SERVER_CLOCK", c.sensor_floor)

    def test_intent_without_proven_effect_never_replays(self):
        self.submit.side_effect = ConnectionError()
        self.assertRaises(ConnectionError, self.reconcile)
        self.assertRaisesRegex(Stop, "RECONNECT_UNCERTAIN", self.reconcile)
        self.submit.assert_called_once()

    def test_proxy_failure_prevents_second_restart(self):
        self.proxy.side_effect = Stop("DNS_PENDING")
        self.assertRaisesRegex(Stop, "DNS_PENDING", self.reconcile)
        self.assertEqual(self.restarts, [c.PROXY])
        self.proxy.side_effect = None
        self.reconcile()
        self.assertEqual(self.restarts, list(c.SERVICES))

    def test_new_daemon_and_workload_changes(self):
        self.proxy.side_effect = Stop("DNS_PENDING")
        self.assertRaises(Stop, self.reconcile)
        self.proxy.side_effect = None
        for data, field, value in ((self.now["daemon"], "invocation", "4"*32),
                                    (self.now["daemon"], "socket", [9, 9]),
                                    (self.now["daemon"], "boot", "5"*36),
                                    (self.now, "others", "another"),
                                    (self.now["clients"][c.SENSOR], "pid", 77),
                                    (self.now["clients"][c.PROXY], "id", "other")):
            with patch.dict(data, {field: value}):
                self.assertRaisesRegex(Stop, "WORKLOAD_DRIFT", self.reconcile)
        self.assertEqual(self.restarts, [c.PROXY])

    def test_other_direct_consumers_and_parent_binds(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as sock:
            path = Path(folder) / "demo.sock"
            sock.bind(str(path))
            mount = dict(Type="bind", Source=str(path), Destination="/other.sock", RW=True)
            current = c.socket_id(os.stat(path))
            for source in (str(path), "/run", "/"):
                with patch.dict(mount, Source=source):
                    self.assertRaisesRegex(Stop, "UNSUPPORTED_SOCKET_CLIENT", c.consumer,
                                           dict(name="extra", mounts=[mount]), current)
            self.assertRaisesRegex(Stop, "SOCKET_TYPE", c.socket_id, os.lstat(folder))

    def test_heartbeat_must_arrive_after_reconnection(self):
        self.stack.close()
        with patch.object(c.host, "docker", return_value="OK"), patch.object(c, "database", return_value="0") as query:
            self.assertRaisesRegex(Stop, "SENTINEL_STALE", c.confirm_sensor, 10**15)
            self.assertIn("> " + str(10**15), query.call_args.args[0])
            query.return_value = "1"
            c.confirm_sensor(10**15)
            with patch.object(c.host, "docker", return_value=""):
                self.assertRaisesRegex(Stop, "STALE_DOCKER_SOCKET", c.confirm_sensor, 10**15)
