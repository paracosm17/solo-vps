from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import unittest

from scripts.coolify_release import load_release, release_fingerprint
from scripts.operator_update import PlanError, make_plan

ROOT = Path(__file__).resolve().parents[1]
V028_PLAN_MANIFEST = ROOT / "tests/fixtures/operator-plan-v028.yml"


def matching_release_fixture(manifest_path=ROOT / "config/coolify-release.yml"):
    manifest = load_release(manifest_path)
    target = {
        "tag": "v0.2.8",
        "commit": "b" * 40,
        "fingerprint": release_fingerprint(manifest),
        "manifest_sha256": "1" * 64,
        "coolify_version": manifest["version"],
    }
    record = {
        "installation_id": "a" * 32,
        "target_binding": "c" * 64,
        "release": dict(target),
        "pending_operation_id": None,
    }
    version = manifest["version"]
    proxy = manifest["proxy"]
    observation = {
        "observed_at": "2026-11-27T11:00:00Z",
        "managed": True,
        "managed_version": version,
        "runtime": {
            "observation": "OBSERVED",
            "observed_coolify": version,
            "state": "running",
            "health": "healthy",
            "image_id": "sha256:" + "a" * 64,
            "traefik": {
                "observed_version": proxy["version"],
                "state": "running",
                "health": "healthy",
                "digest": proxy["image"].split("@")[1],
                "image_id": proxy["image_id_x86_64"],
            },
        },
        "pending": [],
        "target_operation": {"state": "empty"},
        "checks": {"passed": [], "failed": [], "skipped": ["audit"]},
        "warnings": [],
    }
    return manifest, target, record, observation


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.target, self.record, self.obs = matching_release_fixture()
        self.now = datetime(2026, 11, 27, 11, 1, tzinfo=timezone.utc)

    def plan(self, url=None):
        return make_plan(self.record, self.obs, self.target, self.manifest, url, now=self.now)

    def test_sentinel_config_is_optional_and_credential_free(self):
        import yaml
        from scripts.validate_config import validate_config, ConfigError

        config = yaml.safe_load((ROOT / "config/config.example.yml").read_text())
        validate_config(config)
        for url in (
            "http://panel.example",
            "https://u:p@panel.example",
            "https://panel.example/?api=test",
            "https://panel.example/#secret",
            "file:///etc/passwd",
            7,
        ):
            with self.subTest(url=url), self.assertRaises(ConfigError):
                validate_config({**config, "coolify": {"sentinel_url": url}})
        validate_config({**config, "coolify": {"sentinel_url": "https://panel.example"}})

    def test_no_op_reproducible_after_new_observation(self):
        first = self.plan()
        self.obs["observed_at"] = "2026-11-27T11:00:55Z"
        self.assertEqual(first, self.plan())
        self.assertEqual(first["action"], "NO_OP")

    def test_source_only_and_approved_coolify_transition(self):
        self.record["release"].update(commit="d" * 40, tag="v0.2.7")
        self.assertEqual(self.plan()["action"], "SOURCE_ONLY")
        previous = self.manifest["upgrade_from"]["version"]
        self.record["release"]["coolify_version"] = previous
        self.obs["managed_version"] = self.obs["runtime"]["observed_coolify"] = previous
        with self.assertRaises(PlanError):
            self.plan()
        self.assertEqual(self.plan("https://dashboard.example.test")["action"], "COOLIFY_UPGRADE")

    def test_unknown_drift_pending_proxy_and_stale_block(self):
        baseline = deepcopy(self.obs)
        for key in ("unknown", "drift", "pending", "proxy", "stale"):
            with self.subTest(key=key), self.assertRaises(PlanError):
                self.obs = deepcopy(baseline)
                if key == "unknown":
                    self.obs["runtime"]["observation"] = "UNKNOWN"
                if key == "drift":
                    self.obs["managed_version"] = "1.0.0"
                if key == "pending":
                    self.obs["pending"] = ["coolify_install"]
                if key == "proxy":
                    self.obs["runtime"]["traefik"]["digest"] = "sha256:" + "f" * 64
                if key == "stale":
                    self.obs["observed_at"] = "2026-11-27T10:55:00Z"
                self.plan()

    def test_source_version_must_explain_the_observed_runtime(self):
        self.record["release"]["coolify_version"] = "4.6.0"
        with self.assertRaisesRegex(PlanError, "registered"):
            self.plan()

    def test_skipped_host_check_cannot_authorize_an_update(self):
        self.obs["checks"]["skipped"].append("target_operation_guard")
        with self.assertRaises(PlanError):
            self.plan()

    def test_active_and_unknown_remote_reservations_block_planning(self):
        for state in ("released", "active", "unknown"):
            self.obs["target_operation"]["state"] = state
            with self.subTest(state=state):
                if state == "released":
                    self.assertEqual(self.plan()["action"], "NO_OP")
                else:
                    with self.assertRaisesRegex(PlanError, "reservation"):
                        self.plan()

    def test_changes_in_identity_invalidate_approval(self):
        first = self.plan()["plan_id"]
        self.record["target_binding"] = "a" * 64
        self.assertNotEqual(first, self.plan()["plan_id"])
        self.obs["runtime"]["image_id"] = "sha256:" + "d" * 64
        self.assertNotEqual(first, self.plan()["plan_id"])

    def test_plan_approval_binds_pin_without_changing_legacy_plan_id(self):
        self.manifest, self.target, self.record, self.obs = matching_release_fixture(V028_PLAN_MANIFEST)
        legacy = self.plan()["plan_id"]
        self.assertEqual(legacy, "62fdb63449bb0980046477b6e5d118c5be32e39b62bc7c6c37db69a06d848a79")
        pin = {
            "host": "server.example", "port": 2222,
            "key": "AAAAC3NzaC1lZDI1NTE5AAAAIGtra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tr",
            "fingerprint": "SHA256:QFnm9oD9b1riLQvyTzRz7gUk1OmwYcEevG2H47Yt7lE",
        }
        self.record["ssh_host_pin"] = pin
        pinned = self.plan()["plan_id"]
        self.assertNotEqual(legacy, pinned)
        self.record["ssh_host_pin"] = dict(reversed(list(pin.items())))
        self.assertEqual(pinned, self.plan()["plan_id"])
        for key, value in (("host", "another.example"), ("port", 22), ("key", "another key")):
            self.record["ssh_host_pin"] = {**pin, key: value}
            self.assertNotEqual(pinned, self.plan()["plan_id"])
