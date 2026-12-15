"""Exercise the sample smoke runner without requiring a live Docker socket in source CI."""

from contextlib import redirect_stdout
import io
import os
import subprocess
import unittest
from unittest.mock import patch

from scripts import smoke_example_app as app


IMAGE = "sha256:" + "a" * 64
CONTAINER = "b" * 64


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.state = "running healthy"
        self.binding = "127.0.0.1:39577"
        self.failure = None
        self.uid = "65532 65532"
        self.exit = "exited 0"
        self.owned = {}
        self.lose_reply = None

    def docker(self, *args, **_opts):
        self.calls.append(args)
        if args[:2] == self.failure:
            raise app.SmokeError("synthetic Docker failure")
        if args[:2] == ("buildx", "create"):
            self.name = args[-1]
        if args[:2] == ("buildx", "build"):
            self.owned["image"] = IMAGE
        if args[0] == "create":
            self.owned["container"] = CONTAINER
        if args[:2] == self.lose_reply:
            raise app.SmokeError("lost reply")
        if args[0] in ("image", "container") and args[1] == "ls":
            return self.owned.get(args[0], "")
        if len(args) > 3 and ".Config.Labels" in args[3]:
            return self.name
        if args[0] == "version":
            return "29.1.3"
        if args[:2] == ("image", "inspect"):
            return IMAGE
        if args[0] == "create":
            return CONTAINER
        if args[:2] == ("container", "inspect"):
            return self.state if "Health" in args[3] else self.exit
        if args[0] == "port":
            return self.binding
        if args[0] == "exec":
            return self.uid
        return ""

    def exercise(self):
        with redirect_stdout(io.StringIO()), patch.object(app, "check_http") as checks:
            app.smoke(self.docker)
            return checks

    def test_two_starts_use_the_same_local_image_and_exact_cleanup(self):
        checks = self.exercise()
        build = next(c for c in self.calls if c[:2] == ("buildx", "build"))
        name = build[build.index("--builder") + 1]
        self.assertIn("--load", build)
        self.assertNotIn("--push", build)
        create, = [c for c in self.calls if c[0] == "create"]
        self.assertEqual(create[-1], IMAGE)
        self.assertEqual(create[create.index("--publish") + 1], "127.0.0.1::8080")
        self.assertEqual(create[create.index("--pull") + 1], "never")
        self.assertEqual(self.calls.count(("start", CONTAINER)), 2)
        self.assertEqual(checks.call_count, 2)
        checks.assert_called_with(39577, name)
        self.assertEqual([c for c in self.calls if "rm" in c], [
            ("container", "rm", "--force", "--volumes", CONTAINER),
            ("image", "rm", name + ":local"),
            ("buildx", "rm", "--force", name),
        ])

    def test_refuses_remote_context(self):
        for env in ({"DOCKER_HOST": "tcp://example.org:123"}, {"DOCKER_HOST": "ssh://example.org"},
                    {"DOCKER_CONTEXT": "production"}):
            with self.subTest(env=env), self.assertRaises(app.SmokeError):
                app.local_endpoint(env)
        self.assertEqual(app.local_endpoint({}), "unix:///var/run/docker.sock")
        socket = "unix:///run/user/1000/docker.sock"
        self.assertEqual(app.local_endpoint({"DOCKER_HOST": socket}), socket)

    def test_build_diagnostics_and_client_settings_stay_local(self):
        env = {"DOCKER_CONFIG": "/private", "BUILDKIT_HOST": "tcp://other", "BUILDX_BUILDER": "shared"}
        with patch.dict(os.environ, env, clear=True), patch.object(subprocess, "run") as run:
            cli = app.docker_client("/disposable")
            run.return_value = subprocess.CompletedProcess([], 1, "", "PRIVATE-MARKER 429 Too Many Requests")
            with self.assertRaisesRegex(app.SmokeError, "registry rate limit") as failure:
                cli("buildx", "build", "/private")
            self.assertNotIn("PRIVATE-MARKER", str(failure.exception))
            self.assertNotIn("/private", str(failure.exception))
            self.assertEqual(run.call_args.kwargs["env"], {
                "DOCKER_CONFIG": "/disposable", "DOCKER_HOST": "unix:///var/run/docker.sock",
            })

    def test_starting_is_bounded_and_unhealthy_stops_without_http_retries(self):
        self.state = "running starting"
        with patch.object(app.time, "monotonic", side_effect=[0, 200]), self.assertRaisesRegex(app.SmokeError, "timed out"):
            self.exercise()
        self.state = "running unhealthy"
        with self.assertRaisesRegex(app.SmokeError, "health probe"):
            self.exercise()
        self.assertNotIn(("port", CONTAINER, "8080/tcp"), self.calls)

    def test_failed_checks_dispose_of_the_test_resources(self):
        for key, value in (("state", "exited unhealthy"), ("binding", "0.0.0.0:39577"),
                           ("binding", "127.0.0.1:39577\n[::]:39577"), ("uid", "0 0"), ("exit", "exited 137")):
            self.calls.clear()
            with self.subTest(key=key), patch.object(self, key, value), self.assertRaises(app.SmokeError):
                self.exercise()
            self.assertIn(("container", "rm", "--force", "--volumes", CONTAINER), self.calls)
            self.assertEqual(self.calls[-1][:2], ("buildx", "rm"))

    def test_no_shared_cleanup_on_resource_creation_failure(self):
        self.failure = ("buildx", "create")
        with self.assertRaises(app.SmokeError):
            self.exercise()
        self.assertFalse(any("rm" in c for c in self.calls))
        self.failure = ("buildx", "build")
        self.calls.clear()
        with self.assertRaises(app.SmokeError):
            self.exercise()
        self.assertEqual([c[:2] for c in self.calls if "rm" in c], [("buildx", "rm")])

    def test_cleanup_failure_fails_the_run_and_still_releases_builder(self):
        self.failure = ("container", "rm")
        with self.assertRaises(app.SmokeError):
            self.exercise()
        self.assertEqual(self.calls[-1][:2], ("buildx", "rm"))

    def test_lost_reply_still_cleans_resources(self):
        for lost, expected in ((("create", "--name"), ["container", "image", "buildx"]),
                               (("buildx", "build"), ["image", "buildx"])):
            self.lose_reply = lost
            self.calls.clear()
            self.owned.clear()
            with self.subTest(lost=lost), self.assertRaisesRegex(app.SmokeError, "lost reply"):
                self.exercise()
            self.assertEqual([c[0] for c in self.calls if "rm" in c], expected)

    def test_foreign_resources_are_preserved(self):
        self.name = "unrelated"
        self.owned.update(image=IMAGE, container=CONTAINER)
        for resource in ("container", "image"):
            with self.subTest(resource=resource), self.assertRaisesRegex(app.SmokeError, "unrelated"):
                app.remove_owned(self.docker, resource, "mine")
        self.assertFalse(any("rm" in c for c in self.calls))

    def test_http_client_rejects_wrong_health_even_on_200(self):
        with patch.object(app.http.client, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.getheader.side_effect = ["no-store", "application/json"]
            response.read.return_value = b'{"status":"starting"}'
            with self.assertRaisesRegex(app.SmokeError, "healthz"):
                app.check_http(39577, "example")
            client.return_value.close.assert_called_once()
