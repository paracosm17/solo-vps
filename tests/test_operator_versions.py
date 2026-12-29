"""Read-only comparison of published integrations, host observations and upstream notices."""

from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import operator_release as releases, operator_versions as versions, solo_vps_cli as cli
from scripts.coolify_release import release_fingerprint
from scripts.operator_observation import unavailable_observation
from tests.test_operator_update import matching_release_fixture
from tests.test_operator_release import ORG, repository_row


FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)


def fixture(n):
    manifest, identity, record, obs = matching_release_fixture(FIXTURES / f"operator-plan-v02{n}.yml")
    identity.update(tag=f"v0.2.{n}", commit=str(n) * 40)
    record["release"] = dict(identity)
    obs["observed_at"] = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    agent = manifest["sentinel"]
    obs.update(sentinel={"version": agent["version"], "registry": agent["registry"], "state": "running",
                         "health": "healthy", "image_id": agent["image_id_x86_64"]},
               reboot_required=True, architecture="x86_64")
    return identity, manifest, record, obs


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {f"v0.2.{i}": fixture(i)[:2] for i in (6, 7, 8, 9)}
        self.start(7)
        self.latest = "v0.2.9"
        self.target = self.mock("target_release", side_effect=lambda tag=None: self.catalog[tag or self.latest])
        self.origin = self.mock("resolve_release", side_effect=lambda tag: self.catalog[tag][0])
        self.tags = self.mock("published_tags", return_value=list(reversed(self.catalog)))
        self.provider = self.mock("upstream_coolify", return_value="4.7.11")

    def mock(self, name, **kwargs):
        return self.enterContext(patch.object(releases, name, **kwargs))

    def start(self, n):
        _, self.manifest, self.record, self.obs = fixture(n)

    def live(self, **kwargs):
        return versions.versions_report(**{
            "record": self.record, "active": self.manifest, "observation": self.obs,
            "sentinel_url": "https://PRIVATE.example", "now": NOW, **kwargs,
        })

    def test_watch_uses_qualified_pins_without_registration(self):
        with self.mock("upstream_version", side_effect=["4.7.11", "4.0.0", "1.2.0"]), patch.object(cli, "load") as load:
            stream = io.StringIO()
            with redirect_stdout(stream):
                self.assertEqual(cli.main(["versions", "--watch", "--json"]), 0)
            load.assert_not_called()
            result = json.loads(stream.getvalue())
        self.assertEqual(result["reason_code"], "REVIEW_NEEDED")
        self.assertEqual([r["change"] for r in result["components"]], ["PATCH", "MAJOR", "MINOR"])
        self.assertFalse(result["executable"])

    def test_watch_missing_channel_is_unknown_and_rate_limit_stops_poll(self):
        fetch = self.mock("upstream_version", side_effect=[releases.ReleaseError("private"), "3.7.16", "1.1.5"])
        doc = versions.watch_report()
        self.assertEqual(doc["exit_code"], 2)
        self.assertEqual(doc["components"][0]["change"], "UNKNOWN")
        self.assertNotIn("private", json.dumps(doc))
        fetch.reset_mock()
        fetch.side_effect = releases.GitHubRateLimit(None)
        self.assertEqual(versions.watch_report()["reason_code"], "GITHUB_RATE_LIMIT")
        fetch.assert_called_once()

    def test_issue_explains_the_first_gap_without_an_identifier_or_raw_arguments(self):
        stream = io.StringIO()
        with redirect_stdout(stream), patch.object(cli, "observe_registered") as observe:
            rc = cli.main(["versions", "--from-tag", "v0.2.6", "--issue"])
            observe.assert_not_called()
        self.assertEqual(rc, 2)
        text = stream.getvalue()
        for expected in ("NO_DIRECT_TRANSITION", "Start `v0.2.6`", "Blocked at `v0.2.7`", "Reviewed `v0.2.9`",
                         "TAG", "4.5.3", "4.6.0"):
            self.assertIn(expected, text)
        self.assertNotIn("6" * 40, text)
        self.assertLess(len(text.encode()), 800)

    def query(self, *args, code=0):
        stream = io.StringIO()
        with redirect_stdout(stream):
            rc = cli.main(["versions", *args, "--json"])
        text = stream.getvalue()
        self.assertEqual(text.count("\n"), 1)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("plan_id", text)
        doc = json.loads(text)
        self.assertEqual(doc["schema"], "solo-vps.versions.v1")
        self.assertEqual(rc, code, doc)
        self.assertEqual(doc["exit_code"], rc)
        self.assertFalse(doc["executable"])
        return doc

    def test_verified_path_only_previews_the_first_transition(self):
        before = deepcopy((self.record, self.obs))
        with patch.object(versions, "make_plan", wraps=versions.make_plan) as preview:
            doc = self.live()
        self.assertEqual((self.record, self.obs), before)
        preview.assert_called_once()
        self.assertIs(preview.call_args.args[1], self.obs)
        self.assertEqual(preview.call_args.args[2]["tag"], "v0.2.8")
        self.assertEqual([s["to"] for s in doc["steps"]], ["4.7.8", "4.7.10"])
        self.assertEqual(doc["installed"]["coolify"], "4.7.3")
        self.assertEqual(doc["installed"]["sentinel"], "1.1.5")
        self.assertTrue(doc["installed"]["reboot_required"])
        self.assertEqual(doc["reviewed"]["qualification"], "V5")
        self.assertEqual(doc["upstream_state"], "NEWER")
        self.assertEqual(doc["next_action"], "PREVIEW_FIRST_STEP")
        text = versions.versions_text(doc)
        self.assertIn("update --plan --tag v0.2.8", text)
        self.assertNotIn("update --plan --tag v0.2.9", text)
        self.assertNotIn("PRIVATE", text + json.dumps(doc))
        self.assertNotIn("sha256:", json.dumps(doc))
        self.assertLess(len(json.dumps(doc, separators=(",", ":"))), 1250)

    def test_real_unsupported_edge_does_not_assume_every_patch_exists(self):
        self.start(6)
        doc = self.live()
        self.assertEqual(doc["reason_code"], "NO_DIRECT_TRANSITION")
        self.assertEqual(doc["blocked_at"], {"tag":"v0.2.7", "from":"4.5.3", "required_from":"4.6.0"})
        self.assertEqual(doc["steps"], [])
        self.assertNotIn("v0.2.8", [call.args[0] for call in self.target.call_args_list if call.args])
        self.assertIn("requires Coolify 4.6.0", versions.versions_text(doc))

    def test_new_provider_release_never_extends_reviewed_path(self):
        self.start(9)
        for upstream, state in (("4.7.11", "NEWER"), ("4.7.10", "SAME"), ("4.7.9", "OLDER")):
            self.provider.return_value = upstream
            doc = self.live()
            self.assertEqual(doc["upstream_state"], state)
            self.assertEqual(doc["steps"], [])
            self.assertEqual(doc["reason_code"], "UPSTREAM_NEWER" if state == "NEWER" else "CURRENT")
        self.tags.assert_not_called()

    def test_rate_limit_stops_at_the_first_request_and_preserves_host_data(self):
        retry = "2026-12-15T12:20:00+00:00"
        self.target.side_effect = releases.GitHubRateLimit(retry)
        doc = self.live()
        self.assertEqual(doc["reason_code"], "GITHUB_RATE_LIMIT")
        self.assertEqual(doc["next_action"], "RETRY_LATER")
        self.assertEqual(doc["exit_code"], 2)
        self.assertEqual(doc["github_retry_at"], retry)
        self.assertEqual(doc["installed"]["coolify"], "4.7.3")
        self.assertIn(retry, versions.versions_text(doc))
        self.assertFalse(doc["executable"])
        self.provider.assert_not_called()
        self.tags.assert_not_called()
        self.assertEqual(self.live(phase="checkpoint")["reason_code"], "PENDING_OPERATION")

    def test_rate_limit_during_history_or_intermediate_tag_stops_comparison(self):
        self.tags.side_effect = releases.GitHubRateLimit(None)
        self.assertEqual(self.live()["reason_code"], "GITHUB_RATE_LIMIT")
        self.tags.side_effect = None
        self.target.side_effect = [self.catalog["v0.2.9"], releases.GitHubRateLimit(None)]
        doc = self.live()
        self.assertEqual(doc["reason_code"], "GITHUB_RATE_LIMIT")
        self.assertIsNone(doc["github_retry_at"])
        self.assertEqual(doc["blocked_at"]["tag"], "v0.2.8")
        self.assertNotIn("update --plan", versions.versions_text(doc))
        self.provider.assert_not_called()

    def test_advisory_rate_limit_never_discards_the_verified_route(self):
        self.provider.side_effect = releases.GitHubRateLimit(None)
        doc = self.live()
        self.assertEqual(doc["reason_code"], "ROUTE_FOUND")
        self.assertEqual(doc["upstream_state"], "UNKNOWN")
        self.assertEqual(doc["upstream_reason_code"], "GITHUB_RATE_LIMIT")
        self.assertIn("rate limit", versions.versions_text(doc))

    def test_provider_outage_preserves_verified_information(self):
        self.provider.side_effect = releases.ReleaseError("PRIVATE")
        doc = self.live()
        self.assertEqual(doc["exit_code"], 0)
        self.assertEqual(doc["reason_code"], "ROUTE_FOUND")
        self.assertIn("update --plan --tag v0.2.8", versions.versions_text(doc))
        self.assertIn("discovery unavailable", versions.versions_text(doc))
        self.assertIsNone(doc["upstream_coolify"])
        self.assertEqual(doc["upstream_state"], "UNKNOWN")
        self.assertEqual(doc["reviewed"]["coolify"], "4.7.10")
        self.assertEqual(len(doc["steps"]), 2)

    def test_release_outage_preserves_actual_observation(self):
        self.target.side_effect = releases.ReleaseError("PRIVATE")
        doc = self.live()
        self.assertEqual(doc["reason_code"], "RELEASE_UNVERIFIED")
        self.assertEqual(doc["installed"]["coolify"], "4.7.3")
        self.assertIsNone(doc["reviewed"])
        self.assertEqual(doc["upstream_state"], "UNKNOWN")
        self.assertNotIn("PRIVATE", json.dumps(doc))

    def test_noncanonical_moved_ambiguous_or_truncated_history_stops(self):
        for tags in (["v0.2.9"], ["v0.2.7", "v0.2.9", "0.2.9"], ["v0.2.7", "v0.2.9", "v0.2.10"]):
            self.tags.return_value = tags
            self.assertEqual(self.live()["reason_code"], "HISTORY_INCOMPLETE")
        self.record["release"]["commit"] = "f" * 40
        self.assertEqual(self.live()["reason_code"], "RELEASE_UNVERIFIED")
        self.start(9)
        self.record["release"]["commit"] = "f" * 40
        self.assertEqual(self.live()["reason_code"], "RELEASE_UNVERIFIED")

    def test_incomplete_source_never_inherits_the_modern_proxy_pin(self):
        del self.manifest["proxy"]
        doc = self.live()
        self.assertEqual(doc["reason_code"], "MANIFEST_INCOMPLETE")
        self.assertIsNone(doc["start"]["traefik"])
        self.assertEqual(doc["steps"], [])

    def test_distinct_sentinel_and_proxy_checks_and_verified_prefix(self):
        target = self.catalog["v0.2.9"][1]
        target["proxy"]["image_config_id_x86_64"] = "sha256:" + "f" * 64
        doc = self.live()
        self.assertEqual(doc["reason_code"], "PROXY_STEP_REQUIRED")
        self.assertEqual(doc["blocked_at"]["tag"], "v0.2.9")
        self.assertEqual([step["tag"] for step in doc["steps"]], ["v0.2.8"])
        self.assertNotIn("update --plan", versions.versions_text(doc))
        blocked = self.live(sentinel_url=None)
        self.assertEqual(blocked["reason_code"], "SENTINEL_REQUIRED")
        self.assertFalse(blocked["steps"])
        target["upgrade_from"]["sentinel"]["image_id_x86_64"] = "sha256:" + "e" * 64
        self.assertEqual(self.live()["reason_code"], "SENTINEL_MISMATCH")
        target["qualification"]["level"] = "V1"
        doc = self.live()
        self.assertEqual(doc["reason_code"], "UNQUALIFIED_RELEASE")
        self.assertIsNone(doc["reviewed"])
        self.assertEqual(doc["upstream_state"], "UNKNOWN")

    def test_skipped_release_source_only_and_numeric_tag_order(self):
        new = deepcopy(self.catalog["v0.2.9"])
        new[0].update(tag="v0.2.10", commit="a" * 40)
        self.catalog["v0.2.10"] = new
        self.latest = "v0.2.10"
        self.tags.return_value = list(self.catalog)
        doc = self.live()
        self.assertEqual(doc["steps"][-1]["kind"], "SOURCE_ONLY")
        self.assertEqual(doc["steps"][-1]["tag"], "v0.2.10")
        new[1]["artifacts"][".env.production"] = "sha256:" + "e" * 64
        self.assertEqual(self.live()["reason_code"], "ORIGIN_MISMATCH")

    def test_unverified_middle_tag_is_not_skipped(self):
        self.target.side_effect = [self.catalog["v0.2.9"], releases.ReleaseError("PRIVATE")]
        doc = self.live()
        self.assertEqual(doc["blocked_at"]["tag"], "v0.2.8")
        self.assertEqual(doc["reason_code"], "RELEASE_UNVERIFIED")
        self.assertEqual(doc["steps"], [])

    def test_incomplete_and_unhealthy_host_cannot_get_a_personalized_route(self):
        for change, reason in (
            ({"phase": "plan"}, "PENDING_OPERATION"),
            ({"observation": unavailable_observation("PRIVATE")}, "OBSERVATION_UNAVAILABLE"),
            ({"now": NOW + timedelta(seconds=301)}, "STALE_OBSERVATION"),
            ({"now": NOW - timedelta(seconds=1)}, "STALE_OBSERVATION"),
            ({"active": None}, "RELEASE_UNVERIFIED"),
            ({"sentinel_url": None}, "SENTINEL_REQUIRED"),
        ):
            with self.subTest(reason=reason):
                doc = self.live(**change)
                self.assertEqual(doc["reason_code"], reason)
                self.assertEqual(doc["steps"], [])
                self.assertEqual(doc["exit_code"], 2)
                self.assertNotIn("PRIVATE", json.dumps(doc))
        for name, value, reason in (
            ("target_operation", {"state":"unknown"}, "RESERVATION_UNKNOWN"),
            ("target_operation", {"state":"active"}, "TARGET_ACTIVE"),
            ("managed_version", "4.7.10", "VERSION_DRIFT"),
            ("pending", ["coolify_upgrade"], "PENDING_OPERATION"),
            ("sentinel", None, "SENTINEL_UNKNOWN"),
            ("sentinel", dict(self.obs["sentinel"], health="unhealthy"), "SENTINEL_MISMATCH"),
        ):
            doc = self.live(observation={**self.obs, name: value})
            self.assertEqual(doc["reason_code"], reason)
            self.assertFalse(doc["request_ok"])
            self.assertEqual(doc["steps"], [])

    def test_stable_status_is_not_a_reviewed_upgrade_origin(self):
        self.start(9)
        runtime = self.obs["runtime"]
        self.obs.update(stable="verified", managed_version="4.7.11")
        runtime.update(observed_coolify="4.7.11")

        def status(**kwargs):
            return cli.status_response(self.record["release"], self.manifest, self.obs, None,
                                       allow_stable=True, now=kwargs.get("now", NOW))

        self.assertEqual(status()["reason_code"], "OK")
        proxy, agent = runtime["traefik"], self.obs["sentinel"]
        proxy.update(observed_version="3.8.2", digest=versions.TRAEFIK_382_INDEX,
                     image_id=versions.TRAEFIK_382_CONFIG)
        agent.update(version="1.1.10", image_id=sorted(versions.SENTINEL_110_IDS)[0])
        doc = status()
        self.assertEqual((doc["channel"], doc["drift"], doc["exit_code"]), ("stable", [], 0))
        for identity in versions.OBSERVED_PROXIES["3.8.3"]:
            with patch.dict(proxy, observed_version="3.8.3", digest=versions.TRAEFIK_383_INDEX, image_id=identity):
                self.assertEqual(status()["channel"], "stable")
                self.assertEqual(self.live()["reason_code"], "VERSION_DRIFT")
                with patch.dict(proxy, digest=versions.TRAEFIK_382_INDEX):
                    self.assertEqual(status()["reason_code"], "VERSION_DRIFT")
        self.assertEqual((doc["coolify"]["expected"], doc["traefik"]["expected"]), ("4.7.10", "3.7.16"))
        self.assertIn("Reviewed baseline 4.7.10", cli.status_text(doc))
        self.assertNotIn("sha256:", json.dumps(doc))
        self.assertEqual(self.live()["reason_code"], "VERSION_DRIFT")
        with self.assertRaises(versions.PlanError):
            versions.make_plan(self.record, self.obs, self.record["release"], self.manifest,
                               "https://panel.example.com", now=NOW)
        for group, change in (
            (self.obs, {"stable": "invalid"}), (self.obs, {"architecture": "aarch64"}),
            (self.obs, {"managed_version": "4.7.10"}), (agent, {"image_id": "sha256:" + "f" * 64}),
            (proxy, {"digest": "sha256:" + "d" * 64}), (proxy, {"image_id": "sha256:" + "a" * 64}),
            (proxy, {"observed_version": "3.8.3"}),
        ):
            with self.subTest(change=change), patch.dict(group, change):
                self.assertEqual(status()["reason_code"], "VERSION_DRIFT")
                self.assertNotIn("channel", status())
        for group in (runtime, proxy, agent):
            with patch.dict(group, health="unhealthy"):
                self.assertEqual(status()["reason_code"], "CHECKS_INCOMPLETE")
                self.assertEqual(status()["drift"], [])
                self.assertNotIn("channel", status())
        with patch.dict(runtime, observation="UNKNOWN", state="exited", observed_coolify=None), \
                patch.dict(self.obs, stable="invalid"):
            self.assertEqual(status()["reason_code"], "OBSERVATION_UNAVAILABLE")
            self.assertEqual(status()["drift"], [])
            self.assertNotIn("channel", status())
        self.assertEqual(status(now=NOW + timedelta(days=1))["reason_code"], "STALE_OBSERVATION")
        with patch.dict(self.obs, pending=["coolify_upgrade"]):
            self.assertEqual(status()["reason_code"], "PENDING_OPERATION")
        with patch.dict(self.obs, target_operation={"state": "active"}):
            self.assertEqual(status()["reason_code"], "TARGET_ACTIVE")
        del self.obs["stable"]
        self.assertEqual(status()["drift"], ["coolify", "traefik"])

    def test_observed_proxy_is_explained_without_unlocking_updates(self):
        self.start(9)
        proxy = self.obs["runtime"]["traefik"]
        for identity in (versions.TRAEFIK_382_INDEX, versions.TRAEFIK_382_CONFIG):
            proxy.update(observed_version="3.8.2", digest=versions.TRAEFIK_382_INDEX, image_id=identity)
            doc = self.live()
            self.assertEqual(doc["reason_code"], "VERSION_DRIFT")
            self.assertEqual(doc["next_action"], "REVIEW_PROXY")
            self.assertEqual(doc["proxy_compatibility"]["eligibility"], "NO_REVIEWED_TRANSITION")
            self.assertFalse(doc["executable"])
            self.assertEqual((doc["exit_code"], doc["steps"]), (2, []))
            self.assertNotIn("sha256:", json.dumps(doc))
            self.assertIn("3.8.2 is healthy", versions.versions_text(doc))
            self.assertNotIn("update --plan", versions.versions_text(doc))
            with self.assertRaises(versions.PlanError) as exc:
                versions.make_plan(self.record, self.obs, self.record["release"], self.manifest,
                                   "https://panel.example.com", now=NOW)
            self.assertEqual(exc.exception.reason_code, "PROXY_MISMATCH")

    def test_new_sentinel_only_recognized_for_read_only_verification(self):
        self.start(9)
        agent = self.obs["sentinel"]
        policy = (FIXTURES.parents[1] / "ansible/roles/coolify/tasks/verify-sentinel.yml").read_text()
        for identity in versions.SENTINEL_110_IDS:
            self.assertIn(identity, policy)
            agent.update(version="1.1.10", image_id=identity)
            doc = self.live()
            self.assertEqual(doc["reason_code"], "SENTINEL_MISMATCH")
            self.assertEqual(doc["sentinel_compatibility"]["eligibility"], "VERIFY_ONLY")
            self.assertFalse(doc["executable"])
            with patch.dict(self.obs["runtime"]["traefik"], observed_version="3.8.2",
                            digest=versions.TRAEFIK_382_INDEX, image_id=versions.TRAEFIK_382_INDEX):
                both = self.live()
                self.assertEqual(both["exit_code"], 2)
                self.assertIn("Sentinel    1.1.10", versions.versions_text(both))
                self.assertIn("proxy_compatibility", both)
                self.assertEqual(both["steps"], [])
            for bad in ({"image_id": "sha256:" + "e"*64}, {"registry": "ghcr.io"},
                        {"health": "unhealthy"}, {"version": "1.1.11"}):
                with patch.dict(agent, bad):
                    self.assertNotIn("sentinel_compatibility", self.live())

    def test_proxy_explanation_requires_precise_evidence(self):
        self.start(9)
        proxy = self.obs["runtime"]["traefik"]
        proxy.update(observed_version="3.8.2", digest=versions.TRAEFIK_382_INDEX,
                     image_id=versions.TRAEFIK_382_INDEX)
        for where, change in (
            (proxy, {"image_id": "sha256:" + "0" * 64}),
            (proxy, {"digest": "sha256:" + "0" * 64}),
            (proxy, {"observed_version": "3.8.1"}),
            (proxy, {"health": "unhealthy"}),
            (self.obs, {"architecture": "aarch64"}),
            (self.obs, {"managed_version": "4.7.8"}),
            (self.obs, {"observed_at": "2025-01-01T00:00:00Z"}),
            (self.obs, {"target_operation": {"state": "active"}}),
        ):
            with self.subTest(change=change), patch.dict(where, change):
                doc = self.live()
                self.assertNotIn("proxy_compatibility", doc)
                self.assertEqual(doc["exit_code"], 2)
                self.assertEqual(doc["steps"], [])

    def test_same_label_wrong_proxy_or_agent_identity_stops(self):
        proxy = self.obs["runtime"]["traefik"]
        proxy["image_id"] = "sha256:" + "a" * 64
        self.assertEqual(self.live()["reason_code"], "PROXY_IDENTITY")
        proxy["image_id"] = self.manifest["proxy"]["image_config_id_x86_64"]
        self.assertTrue(self.live()["request_ok"])
        self.obs["sentinel"]["image_id"] = "sha256:" + "e" * 64
        self.assertEqual(self.live()["reason_code"], "SENTINEL_MISMATCH")
        proxy["digest"] = "sha256:" + "a" * 64
        self.assertEqual(self.live()["reason_code"], "VERSION_DRIFT")

    def test_other_architectures_do_not_inherit_x86_checks(self):
        self.obs["architecture"] = "aarch64"
        self.obs["runtime"]["traefik"]["image_id"] = "sha256:" + "d" * 64
        doc = self.live()
        self.assertEqual(doc["reason_code"], "IMAGE_IDS_UNAVAILABLE")
        self.assertEqual(doc["installed"]["architecture"], "aarch64")
        self.assertEqual(doc["steps"], [])

    def test_early_sentinel_requires_explicit_target_acceptance(self):
        target = self.catalog["v0.2.8"][1]
        target["sentinel"]["image_id_x86_64"] = "sha256:" + "e" * 64
        self.obs["sentinel"]["image_id"] = target["sentinel"]["image_id_x86_64"]
        self.assertEqual(self.live()["reason_code"], "SENTINEL_MISMATCH")
        target["upgrade_from"]["sentinel"]["accept_target"] = True
        target["qualification"]["release_sha256"] = release_fingerprint(target)
        self.catalog["v0.2.8"][0]["fingerprint"] = release_fingerprint(target)
        self.catalog["v0.2.9"][1]["upgrade_from"]["sentinel"] = dict(target["sentinel"])
        self.assertEqual(self.live()["reason_code"], "ROUTE_FOUND")

    def test_tag_comparison_never_reads_or_writes_controller_state(self):
        with (patch.object(cli, "load", side_effect=AssertionError),
              patch.object(cli, "observe_registered", side_effect=AssertionError),
              patch.object(versions, "make_plan", side_effect=AssertionError)):
            doc = self.query("--from-tag", "v0.2.7")
            self.assertEqual(doc["reason_code"], "TAG_COMPARISON")
            self.assertIsNone(doc["installed"])
            self.assertEqual(doc["next_action"], "CHECK_HOST")
            self.assertEqual(len(doc["steps"]), 2)
            denied = self.query("--from-tag", "v0.2.6", code=2)
            self.assertEqual(denied["reason_code"], "NO_DIRECT_TRANSITION")
            self.query("--from-tag", "PRIVATE", code=2)

    def test_offline_reads_only_verified_local_registration(self):
        # Keep the operator's source private even in a group-writable developer tree.
        with (tempfile.TemporaryDirectory() as source,
              patch.object(cli, "load", return_value={**self.record, "source": source}),
              patch.object(cli, "journal_phase", return_value=None),
              patch.object(cli, "registered_manifest", return_value=self.manifest),
              patch.object(cli, "observe_registered", side_effect=AssertionError)):
            doc = self.query("--offline")
        self.target.assert_not_called()
        self.origin.assert_not_called()
        self.tags.assert_not_called()
        self.provider.assert_not_called()
        self.assertEqual(doc["reason_code"], "LOCAL_ONLY")
        self.assertIsNone(doc["installed"])
        self.assertIsNone(doc["reviewed"])

    def test_one_live_read_without_private_data_or_plan_id(self):
        self.obs["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with (tempfile.TemporaryDirectory() as source,
              patch.object(cli, "load", return_value={**self.record, "source": source}),
              patch.object(cli, "journal_phase", return_value=None),
              patch.object(cli, "registered_manifest", return_value=self.manifest),
              patch.object(cli, "observe_registered", return_value=(self.obs,"https://PRIVATE.example")) as observe):
            self.assertEqual(self.query()["reason_code"], "ROUTE_FOUND")
            observe.assert_called_once()
            observe.side_effect = cli.ObservationError("PRIVATE")
            self.assertEqual(self.query(code=2)["reason_code"], "OBSERVATION_UNAVAILABLE")


class PublishedVersionTests(unittest.TestCase):
    def test_official_stable_metadata_only(self):
        def row(repo, tag):
            return dict(tag_name=tag, html_url=f"https://github.com/{repo}/releases/tag/{tag}",
                        prerelease=False, draft=False)
        coolify = row("coollabsio/coolify", "v4.7.11")
        with patch.object(releases, "_request_json", return_value=coolify):
            self.assertEqual(releases.upstream_coolify(), "4.7.11")
        for invalid in (dict(coolify, draft=True), dict(coolify, prerelease=True),
                        dict(coolify, html_url="https://example.com"), row("coollabsio/coolify", "v4.7.11-rc.1")):
            with patch.object(releases, "_request_json", return_value=invalid), self.assertRaises(releases.ReleaseError):
                releases.upstream_coolify()
        valid = row(ORG, "v0.2.8")
        rows = [valid, dict(valid, draft=True), dict(valid, prerelease=True)]
        with patch.object(releases, "_request_json", side_effect=[repository_row(), rows, repository_row()]):
            self.assertEqual(releases.published_tags(), ["v0.2.8"])
        mixed = [row(ORG, "v0.2.8")] + [dict(valid, prerelease=True)] * 29
        moved = repository_row(ORG)
        with patch.object(releases, "_request_json", side_effect=[moved, mixed, [row(ORG, "v0.2.7")], moved]):
            self.assertEqual(releases.published_tags(), ["v0.2.8", "v0.2.7"])
        for wrong in ([moved, mixed, [row(releases.REPOSITORY, "v0.2.7")]],
                      [moved, mixed, [], repository_row(releases.REPOSITORY)]):
            with patch.object(releases, "_request_json", side_effect=wrong), self.assertRaises(releases.ReleaseError):
                releases.published_tags()
        with patch.object(releases, "_request_json", side_effect=[moved] + [mixed] * 3), self.assertRaisesRegex(
                releases.ReleaseError, "truncated"):
            releases.published_tags()
