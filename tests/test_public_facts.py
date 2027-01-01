"""Check the downloadable facts and the reader-facing tables against the raw lab summaries."""
import json
from pathlib import Path
import unittest

import yaml

from experiments.topology.lab.v22_compare import compare, unique
from scripts import operator_next, worker_model

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = {"ru": ("README.md", ".ru", "ru/"), "en": ("README.en.md", "", ""),
             "zh-CN": ("README.zh-CN.md", ".zh", "zh/")}
SITE = "https://docs.solo-vps.smisla.net/"


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class PublicFacts(unittest.TestCase):
    def setUp(self):
        self.facts = json.loads(read("docs/solo-vps.json"), object_pairs_hook=unique)

    def test_release_and_scope(self):
        f = self.facts
        self.assertEqual(f["schema"], "solo-vps.fit.v1")
        self.assertEqual(f["release"], "v2.3.0")
        self.assertIn('TAG = "' + f["release"] + '"', read("skills/solo-vps-setup/scripts/transport.py"))
        self.assertIn("version: " + f["release"], read("mkdocs.yml"))
        self.assertEqual(f["repository"], "https://github.com/smisla-net/solo-vps")
        self.assertEqual(f["distribution"], f["repository"] + "/releases/tag/" + f["release"])
        install = f["first_install"]
        self.assertEqual({name + "-amd64" for name in install["systems"]}, set(worker_model.SYSTEMS))
        self.assertEqual(install["reviewed_coolify"], yaml.safe_load(read("config/coolify-release.yml"))["version"])
        self.assertIs(install["clean_host"], True)
        self.assertIs(install["in_place_distribution_change"], False)
        license_info = f["license"]
        self.assertEqual(license_info["spdx_id"], "Apache-2.0")
        for field in ("commercial_use", "private_modifications", "personal_use"):
            self.assertIs(license_info[field], True)
        self.assertIs(license_info["commercial_requires_written_permission"], False)
        self.assertEqual(license_info["prior_additions_grant_effective"], "2027-01-01")
        self.assertTrue(license_info["prior_additions_grant"].endswith("/LICENSES/Solo-VPS-grant.md"))
        self.assertTrue(license_info["third_party_notices"].endswith("/docs-ui/COSS-LICENSE"))
        self.assertIs(f["agent"]["receipts_grant_authority"], False)
        self.assertIs(f["agent"]["private_values_in_chat"], False)
        self.assertEqual(f["agent"]["default_authority"], "NONE")
        self.assertEqual(set(f["purpose"]), set(LANGUAGES))
        self.assertEqual(set(f["guides"]), set(LANGUAGES))
        links = read("docs/llms.txt")
        self.assertIn(SITE + "solo-vps.json", links)
        self.assertIn(f["distribution"], links)
        vps = f["evidence"]["public_vps"]
        self.assertEqual(vps["level"], "V3")
        self.assertIs(vps["provider_image_repair_before_timing"], True)
        self.assertIs(vps["github_release_download_timed"], False)
        self.assertEqual(vps["source_selection"], "pinned_commit")
        follow = vps["follow_up"]
        self.assertNotEqual(follow["kernel_before"], follow["kernel_after"])
        self.assertIs(follow["exact_downtime_measured"], False)
        self.assertEqual(follow["zero_change_checks"], ["verify-ssh", "verify-coolify", "verify", "audit"])
        chart = follow["chart_export"]
        self.assertEqual(chart["pairs"], chart["older"]["pairs"] + chart["recent"]["pairs"])
        self.assertLess(chart["from_utc"], chart["through_utc"])
        self.assertIs(chart["verified_seven_day_retention"], False)
        self.assertIs(chart["verified_offsite_restore"], False)
        for lang, (name, suffix, prefix) in LANGUAGES.items():
            for path in (name, "docs/fit" + suffix + ".md"):
                self.assertIn(vps["commit"][:7], read(path))
            self.assertTrue(f["purpose"][lang].strip())
            guide = f["guides"][lang]
            for key, route in (("agent", "agents"), ("operator", "orientation"), ("selection", "fit"),
                               ("installation", "quick-start")):
                self.assertEqual(guide[key], SITE + prefix + route + "/")
                self.assertIn(guide[key], links)
                self.assertTrue((ROOT / "docs" / (route + suffix + ".md")).is_file())
            for command in f["agent"]["offline_examples"]:
                self.assertIn(command, read(name).splitlines())
            provider = read("reviews/v2.2-provider" + suffix + ".md")
            self.assertIn(vps["commit"], provider)
            self.assertIn(str(vps["elapsed_seconds"]), provider.replace(",", "."))
            self.assertIn("FAILED_HOST_UNITS", provider)
            self.assertIn("CHECK_LOGROTATE", provider)
            self.assertIn(follow["kernel_before"], provider)
            self.assertIn(follow["kernel_after"], provider)
            compact = provider.replace(",", "").replace("\u202f", "")
            for count in (chart["pairs"], chart["older"]["pairs"], chart["recent"]["pairs"]):
                self.assertIn(str(count), compact)

    def test_agent_brief_has_requirements_and_links_to_the_evidence_in_each_language(self):
        first = self.facts["first_install"]
        evidence = self.facts["evidence"]
        source = self.facts["repository"] + "/blob/" + self.facts["release"] + "/reviews/"
        brief = read("docs/llms.txt")
        for lang, (_, suffix, prefix) in LANGUAGES.items():
            with self.subTest(lang=lang):
                header = {"ru": "Русский", "en": "English", "zh-CN": "简体中文"}[lang]
                local = brief.split("## " + header + "\n", 1)[1].split("\n## ", 1)[0]
                for system in first["systems"]:
                    self.assertIn(system.replace("-", " ").title(), local)
                units = {"ru": ("vCPU", "ГиБ RAM", "ГиБ"), "en": ("vCPUs", "GiB RAM", "GiB"),
                         "zh-CN": ("个 vCPU", "GiB 内存", "GiB")}
                for key, unit in zip(("min_vcpu", "min_ram_gib", "min_free_disk_gib"), units[lang]):
                    self.assertIn(f"{first[key]} {unit}", local)
                self.assertIn("IPv4", local)
                self.assertIn("DNS", local)
                self.assertIn(SITE + prefix + "quick-start/", local)
                for name in ("provider", "acceptance"):
                    self.assertIn(source + "v2.2-" + name + suffix + ".md", local)
                count = evidence["comparison"]["verified_https_responses"]
                self.assertIn(str(count), local.replace(",", "").replace(" ", ""))
                for asset in ("llms.txt", "solo-vps.json"):
                    self.assertIn(SITE + asset, read("docs/index" + suffix + ".md"))

    def test_published_task_index_is_the_offline_operator_contract(self):
        guide = self.facts["agent"]["task_guide"]
        self.assertEqual(guide["command_prefix"], ["bin/solo-vps", "agent", "--task"])
        self.assertEqual(set(guide["topics"]), set(operator_next.TOPICS))
        self.assertEqual(len(guide["topics"]), 16)
        for task, row in guide["topics"].items():
            observed = operator_next.orientation("TASK_GUIDE", **operator_next.topic(task, True))
            for key in ("owner", "check", "manual", "full_source_required"):
                self.assertEqual(row[key], observed[key], (task, key))
            for key in ("reason_code", "live_probe", "executable"):
                self.assertEqual(guide[key], observed[key])
            self.assertEqual(observed["authority"], "NONE")
            self.assertEqual(set(row["goal"]), set(LANGUAGES))
            self.assertTrue(row["manual"].startswith(SITE) and row["manual"].endswith("/"))
            page = row["manual"][len(SITE):-1]
            for lang, (_, suffix, _) in LANGUAGES.items():
                self.assertTrue(row["goal"][lang].strip())
                self.assertTrue((ROOT / "docs" / (page + suffix + ".md")).is_file(), (task, lang))
        example = guide["topics"]["migrate"]
        for _, suffix, _ in LANGUAGES.values():
            fit = read("docs/fit" + suffix + ".md")
            for value in ("agent.task_guide.topics", "bin/solo-vps agent --task migrate",
                          example["owner"], example["check"], guide["reason_code"]):
                self.assertIn(value, fit)

    def test_operation_trials_are_scoped_to_observed_systems_and_sources(self):
        lab = self.facts["evidence"]["lab"]
        self.assertEqual((lab["level"], lab["environment"], lab["architecture"]), ("V3", "private_kvm", "amd64"))
        self.assertIs(lab["published_release_replay"], False)
        self.assertEqual(set(lab["reports"]), set(LANGUAGES))
        systems = self.facts["first_install"]["systems"]
        topics = self.facts["agent"]["task_guide"]["topics"]
        trials = lab["trials"]
        for key in ("guided-single", "panel-update", "same-os-restore"):
            self.assertEqual(trials[key]["systems"], systems)
        replay, update = trials["clean-host-replay"], trials["reviewed-update"]
        for trial in (replay, update):
            self.assertEqual(trial["systems"], ["ubuntu-26.04"])
        self.assertIs(replay["panel_included"], False)
        self.assertEqual(replay["direct_root_ssh"], "DENIED")
        self.assertEqual((replay["checks"], replay["elapsed_seconds"]), (13, 13 * 60 + 52))
        self.assertEqual((replay["second_bootstrap_changed"], replay["second_bootstrap_failed"]), (0, 0))
        self.assertEqual(update["to"], self.facts["first_install"]["reviewed_coolify"])
        self.assertEqual(update["from"], "4.7.8")
        self.assertIs(update["resumed"], True)
        self.assertEqual(update["post_reboot_platform_changes"], 0)
        self.assertEqual(trials["portable-service"]["systems"], ["debian-13"])
        self.assertEqual(trials["portable-service"]["topic"], "migrate")
        recovery = trials["rebuild-source"]
        self.assertEqual(recovery["topic"], "rebuild")
        self.assertEqual(recovery["systems"], ["debian-13"])
        self.assertEqual(recovery["application_databases"], 2)
        for field in ("panel_database", "restic_full_read", "archive_retrieved_after_source_loss"):
            self.assertIs(recovery[field], True)
        for field in ("replacement_private_verified", "traffic_switched"):
            self.assertIs(recovery[field], False)
        replacement = trials["rebuild-replacement"]
        for field in ("topic", "systems", "application_databases", "panel_database",
                      "restic_full_read", "archive_retrieved_after_source_loss"):
            self.assertEqual(replacement[field], recovery[field])
        self.assertIs(replacement["replacement_private_verified"], True)
        self.assertIs(replacement["new_writes_verified_after_reboot"], True)
        self.assertEqual(replacement["recheck_changes"], 0)
        self.assertIs(replacement["traffic_switched"], False)
        for trial in (recovery, replacement):
            for scope in trial["scope"].values():
                self.assertIn("PRIVATE_VERIFIED", scope)
        for lang, (_, suffix, _) in LANGUAGES.items():
            path = "reviews/v2.2-acceptance" + suffix + ".md"
            self.assertEqual(lab["reports"][lang], self.facts["repository"] + "/blob/v2.3.0/" + path)
            self.assertIn("evidence.lab.trials", read("docs/fit" + suffix + ".md"))
            report = read(path)
            for name, trial in trials.items():
                with self.subTest(lang=lang, trial=name):
                    self.assertIn(trial["topic"], topics)
                    self.assertEqual(set(trial["scope"]), set(LANGUAGES))
                    self.assertTrue(trial["scope"][lang].strip())
                    self.assertTrue(trial["systems"] and set(trial["systems"]) <= set(systems))
                    self.assertTrue(trial["commits"])
                    for commit in trial["commits"]:
                        self.assertRegex(commit, r"^[0-9a-f]{40}$")
                        self.assertIn(commit[:7], report)

    def test_completion_and_registration_depend_on_the_install_method(self):
        install = self.facts["first_install"]
        end = install["completion"]
        self.assertNotIn("verified_state", install)
        self.assertEqual(set(end), set(install["methods"]))
        self.assertEqual(install["guided_history_required_for"], ["host_maintenance", "rebuild"])
        manual = end["manual"]
        self.assertIs(manual["guided_registration"], False)
        self.assertEqual(manual["required_checks"], ["make verify-coolify", "make verify", "make audit"])
        for _, suffix, _ in LANGUAGES.values():
            self.assertIn("\n".join(manual["required_checks"]), read("docs/quick-start" + suffix + ".md"))
        wizard = end["setup"]
        self.assertIs(wizard["guided_registration"], True)
        setup = read("scripts/operator_setup.py")
        self.assertIn(wizard["terminal_text"], setup)
        self.assertIn('host.guard.verified(before, "' + wizard["verification_reason"] + '")', setup)
        skill = end["solo-vps-setup"]
        self.assertIs(skill["guided_registration"], True)
        self.assertIn('announce("' + skill["success_event"] + '")',
                      read("skills/solo-vps-setup/scripts/install.py"))

    def test_install_scope_and_pre_transfer_update_routes(self):
        for _, suffix, _ in LANGUAGES.values():
            with self.subTest(suffix=suffix):
                install = read("docs/coolify-installation" + suffix + ".md")
                for system in ("Ubuntu 24.04", "Ubuntu 26.04", "Debian 13"):
                    self.assertIn(system, install)
                report = f"reviews/v2.2-provider{suffix}.md"
                self.assertIn(report, read(f"docs/agents{suffix}.md"))
                self.assertIn("2966ce98", read(report))
                self.assertIn('id="github-owner"', read(f"docs/command-reference{suffix}.md"))
                for doc in ("operations/updates", "upgrades"):
                    guide = read(f"docs/{doc}{suffix}.md")
                    note = guide.index("command-reference.md#github-owner")
                    self.assertLess(note, guide.index("\nmake source-update-prepare "))
                    self.assertIn("v2.1.1", guide[:note])
                    self.assertIn("`origin`", guide[note:note + 300])

    def test_all_three_reports_reproduce_every_published_measurement(self):
        benchmark = self.facts["evidence"]["comparison"]
        files = (ROOT / "reviews" / "v2.2-resources").glob("*.json")
        rows = [json.loads(p.read_bytes(), object_pairs_hook=unique) for p in files]
        result = compare(rows)
        self.assertEqual(result["accelerator_evidence"], "original-series")
        self.assertEqual(result, compare(rows[::-1]))
        with self.assertRaisesRegex(ValueError, "accelerator"):
            compare([dict(rows[0], kernel="6.99.0"), *rows[1:]])
        self.assertEqual(benchmark["commit"], result["guest_commit"])
        for dst, src in (("requests_per_second", "rate"), ("seconds_per_window", "seconds"),
                         ("docker", "docker"), ("vcpu", "vcpus"), ("ram_mib", "memory_mib")):
            self.assertEqual(benchmark[dst], result[src])
        self.assertEqual(benchmark["containers"], len(rows[0]["images"]))
        self.assertEqual(benchmark["load_windows_per_system"], len(rows[0]["rounds"][1::2]))
        systems = benchmark["load_window_medians"]
        self.assertEqual(set(systems), set(self.facts["first_install"]["systems"]))
        self.assertEqual(sum(result[os]["load"]["requests"] for os in systems), benchmark["verified_https_responses"])
        for name, summary in systems.items():
            keys = ("ram_mib", "cpu_pct", "disk_mib", "p95_ms")
            self.assertEqual(summary, {k: result[name]["load"][k] for k in keys})
            label = name.replace("-", " ").capitalize()
            for lang, (path, suffix, _) in LANGUAGES.items():
                point = "," if lang == "ru" else "."
                cells = [label, *(str(summary[k]).replace(".", point) for k in keys)]
                expected = "| " + " | ".join(cells) + " |"
                for document in (path, "docs/fit" + suffix + ".md"):
                    self.assertIn(expected, read(document).splitlines(), document)
