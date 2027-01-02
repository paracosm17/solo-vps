#!/usr/bin/env python3
"""Fail-closed, no-publish release dry run for Solo VPS."""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

V1_CONTRACT = {
    "releases/v1.0.0.md": ("REPLACEMENT_READY", "24.04", "26.04"),
    "reviews/v1-acceptance.md": ("Mini", "Autopilot", "Recovery", "V3"),
    "docs/mini.md": ("replacement-plan", "I_STOPPED_ALL_CONTROLLERS_AND_REVIEWED_EFFECTS"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.0.0"',),
}
V11_CONTRACT = {
    **V1_CONTRACT,
    "releases/v1.1.0.md": ("STATUS_ONLY", "REPLACEMENT_READY", "24.04", "26.04"),
    "reviews/v1.1-acceptance.md": ("4.7.13", "V3", "restic", "SIMULATED"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.1.0"',),
    **{"docs/existing" + suffix + ".md": ("fleet demo", "reader plan", "custody collect")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_reader.py": ("STATUS_ONLY", "recovered_controller"),
    "scripts/operator_custody.py": ("METADATA_RESTORED", "recovery_evidence"),
    "scripts/operator_fleet.py": ("OBSERVE", "BASELINE_DRIFT"),
}
V12_CONTRACT = {
    **V11_CONTRACT,
    "releases/v1.2.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.2-acceptance.md": ("V3", "V2", "4.7.13", "NO_OP", "JOURNAL_MISSING"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.2.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.2.0", "FULL_SOURCE"),
    **{"docs/nodes" + suffix + ".md": ("nodes demo", "nodes plan", "nodes apply", "OUTCOME_UNKNOWN",
                                       "SSH_HOST_KEY_CHECKING=enforce", "JOURNAL_MISSING")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_nodes.py": ("JOURNAL_MISSING", "OUTCOME_UNKNOWN", "EXCLUSIVE_WINDOW_REQUIRED"),
    "scripts/coolify_nodes.py": ("SSH_ENFORCEMENT_REQUIRED", "panel_id", "4.7.13"),
    "scripts/node_inventory.py": ("INVENTORY_ONLY", "PRIVATE_LINK_REQUIRED"),
}
V13_CONTRACT = {
    **V12_CONTRACT,
    "releases/v1.3.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.3-acceptance.md": ("V3", "V2", "NO_OP", "RETIRED", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.3.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.3.0", "FULL_SOURCE", "worker status"),
    **{"docs/workers" + suffix + ".md": ("worker prepare-plan", "worker secure", "worker unpause",
                                         "worker retire", "REBOOT_REQUIRED", "RETIRED")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_worker.py": ("deny_bootstrap", "DRAIN_REQUIRED", "PLAN_CHANGED"),
    "scripts/worker_target.py": ("OPERATION_PENDING", "CLAIM_MISMATCH", "SSH_DRIFT", "WORKER_BUSY"),
    "scripts/worker_model.py": ("REBOOT_REQUIRED", "PRIVATE_LINK_REQUIRED", "RETIRED"),
    "ansible/playbooks/worker.yml": ("solo_vps_worker_claim", "worker_filter.py"),
}
V14_CONTRACT = {
    **V13_CONTRACT,
    "releases/v1.4.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.4-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.4.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.4.0", "FULL_SOURCE", "worker status"),
    **{"docs/portable" + suffix + ".md": ("migrate stage-plan", "migrate return", "migrate activate",
                                           "PRIVATE_READY", "ARCHIVE_REQUIRED", "FORWARD_ONLY")
       for suffix in ("", ".ru", ".zh")},
    "scripts/portable_target.py": ("FROZEN", "RELEASED", "OPENING", "application_connection"),
    "scripts/portable_controller.py": ("PLAN_CHANGED", "OPERATION_DRIFT", "OUTCOME_UNKNOWN"),
    "templates/portable/runner.py": ("LOCK_SH", "fsync", "permit"),
}
V15_CONTRACT = {
    **V14_CONTRACT,
    "releases/v1.5.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.5-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.5.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.5.0", "FULL_SOURCE", "worker status"),
    **{"docs/maintenance" + suffix + ".md": ("maintenance status", "maintenance plan", "maintenance apply",
                                             "INSTALLING", "FULL_SOURCE", "CHECK_PACKAGE_STATE")
       for suffix in ("", ".ru", ".zh")},
    "scripts/maintenance_host.py": ("CHECK_WORKLOADS", "CLAIM_NOT_DURABLE", "INSTALLING"),
    "scripts/maintenance_clients.py": ("SOCKET_TARGET", "RECONNECT_UNCERTAIN", "CLIENT_DRIFT"),
    "scripts/maintenance_source.py": ("SOURCE_SELECTED", "SIBLING_REQUIRED", "STATE_CHANGED"),
    "scripts/maintenance_packages.py": ("DEPENDENCY_REVIEW", "PACKAGE_SET_CHANGED", "noble-security"),
}
V16_CONTRACT = {
    **V15_CONTRACT,
    "releases/v1.6.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.6-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.6.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.6.0", "FULL_SOURCE", "worker status"),
    **{"docs/rebuild" + suffix + ".md": ("rebuild capture-plan", "rebuild inspect", "rebuild isolate",
                                          "rebuild restore-plan", "rebuild status", "INSPECT_PARTIAL_IMPORT",
                                          "PRIVATE_VERIFIED", "FULL_SOURCE", "OWNER_ATTESTED")
       for suffix in ("", ".ru", ".zh")},
    "scripts/rebuild_capture.py": ("CHECK_SOURCE_AFTER_REBOOT", "CLOSING", "STORED"),
    "scripts/rebuild_restore.py": ("REBOOT_REQUIRED", "INSPECT_PARTIAL_IMPORT", "PRIVATE_VERIFIED"),
    "scripts/rebuild_panel.py": ("PANEL_SCOPE", "INVENTORY_DISAGREES", "TARGET_OCCUPIED"),
    "scripts/operator_rebuild.py": ("GENERATION_CHECKED", "ARCHIVE_MISMATCH", "VERIFY_EXTERNAL_COPY"),
}
V17_CONTRACT = {
    **V16_CONTRACT,
    "releases/v1.7.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.7-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.7.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.7.0", "FULL_SOURCE", "worker status"),
    **{"docs/delegation" + suffix + ".md": ("autopilot maintenance plan", "autopilot maintenance request",
        "autopilot maintenance authorize", "autopilot maintenance revoke", "autopilot maintenance status",
        "autopilot maintenance run", "UNKNOWN", "FULL_SOURCE", "ssh-keygen -Y sign", "solo-vps-ubuntu-v1")
       for suffix in ("", ".ru", ".zh")},
    "scripts/maintenance_permission.py": ("solo-vps-ubuntu-v1", "PERMIT_EXPIRED", "ALREADY_ADMITTED"),
    "scripts/maintenance_agent.py": ("AGENT_USER", "PERMIT_MISMATCH", "REVIEW_INSTALLER"),
    "scripts/operator_delegation.py": ("--signature-stdin", "RUN_AS_AGENT", "CONFIRMATION_REQUIRED"),
}
V18_CONTRACT = {
    **V17_CONTRACT,
    "releases/v1.8.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.8-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.8.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.8.0", "FULL_SOURCE", "worker status"),
    **{"docs/advisor" + suffix + ".md": ("advisor demo", "advisor prepare", "advisor sample", "advisor compare",
        "FULL_SOURCE", "REVIEW_MOVE", "REVIEW_EVIDENCE", "NO_FIT", "STAY", "NOT_PROVISIONED",
        "nodes status --advisor-round", "authority", "NONE", "resident_in_sample", "SOURCE_CAPACITY_CONFLICT")
       for suffix in ("", ".ru", ".zh")},
    "scripts/advisor_schema.py": ("solo-vps.placement.v1", "STALE_READING", "WRONG_HOST"),
    "scripts/advisor_model.py": ("REVIEW_EVIDENCE", "INGRESS_ONLY", "REVIEW_MOVE", "NOT_PROVISIONED"),
    "scripts/advisor_sample.py": ("SAMPLE_GAP", "CLOCK_BOOTTIME", "MemAvailable"),
}
V19_CONTRACT = {
    **V18_CONTRACT,
    "releases/v1.9.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v1.9-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v1.9.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v1.9.0", "FULL_SOURCE", "worker status"),
    **{"docs/receipts" + suffix + ".md": ("diagnose --brief --result -", "solo-vps.receipt.v1", "CHECK_RECEIPT",
        "SNAPSHOT_ONLY", "PRIVATE_VERIFIED", "REVIEW_INSTALLER", "source_request_ok")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_next.py": ("solo-vps.receipt.v1", "read_receipt", "NEVER_REPEAT_IMPORT"),
    "experiments/topology/lab/v19_report.py": ("interval_ms", "worker_stop_to_first_success_ms", "max_success_gap_ms"),
}
V20_CONTRACT = {
    **V19_CONTRACT,
    "releases/v2.0.0.md": ("4.7.13", "4.7.10", "FULL_SOURCE", "24.04", "26.04"),
    "reviews/v2.0-acceptance.md": ("V3", "V2", "4.7.13"),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v2.0.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v2.0.0", "FULL_SOURCE", "worker status"),
    "scripts/maintenance_arguments.py": ("--signature-stdin", "--approve-plan", "PREREQUISITES"),
    "scripts/operator_delegation.py": ("RUN_AS_AGENT", "CONFIRMATION_REQUIRED", "REVIEW_BOTH_RECORDS"),
    **{"docs/orientation" + suffix + ".md": ("solo-vps agent", "--here", "--result -", "solo-vps.orientation.v1",
        "SNAPSHOT_ONLY", "GUIDE_CONFLICT", "PRIVATE_VERIFIED", "v1.9.0")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_next.py": ('CLIENT_RELEASE = "v2.0.0"', "solo-vps.orientation.v1", "LOCAL_GUIDE",
                                 "SNAPSHOT_ONLY", "GUIDE_MISSING", "def nodes_source(", "def worker_source(",
                                 "def mini_source(", "solo-vps.receipt.v1", "read_receipt", "NEVER_REPEAT_IMPORT"),
    "skills/solo-vps-operator/SKILL.md": ("name: solo-vps-operator", "v2.0.0", "solo-vps agent --here",
                                          "solo-vps agent --result -", "PRIVATE_VERIFIED"),
    "experiments/topology/lab/v20_client.py": ("PUBLISHED_FETCH", "SIMULATED_CANDIDATE", "v1.9.0", "v2.0.0"),
    "experiments/topology/lab/v20_journey.py": ("SNAPSHOT_ONLY", "CHECK_WORKER_REGISTRATION"),
    "experiments/topology/lab/v20_extra.py": ("v20_cards.php", "WORKER_BUSY"),
    "experiments/topology/lab/v20_cards.php": ("SET TRANSACTION READ ONLY", "linkedNames"),
    **{"docs/assets/brand/fleet-" + lang + ".svg": ("<title", "worker · green", "worker · blue")
       for lang in ("en", "ru", "zh")},
    "experiments/topology/lab/v20_reports.py": ("def bindings(", "def disposable_paths(", "def bounds(",
                                                "def panel_status(", "max age ms"),
    "experiments/topology/lab/v20_cycle.py": ("def summarize(", "deployed-reboot", "def compare("),
    "experiments/topology/lab/v20_upgrade.py": ("def published(", 'executor="v2.0.0"'),
}
V21_CONTRACT = {
    **V20_CONTRACT,
    "releases/v2.1.0.md": ("4.7.10", "4.7.13", "FULL_SOURCE", "24.04", "26.04", "restore-charts"),
    **{"reviews/v2.1-acceptance" + suffix + ".md": ("V3", "V2", "4.7.10", "RustFS")
       for suffix in ("", ".ru", ".zh")},
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v2.1.0"',),
    "skills/solo-vps-setup/SKILL.md": ("v2.1.0", "FULL_SOURCE", "worker status", "charts local"),
    "skills/solo-vps-operator/SKILL.md": ("name: solo-vps-operator", "v2.1.0", "solo-vps agent --here",
                                          "solo-vps agent --result -", "PRIVATE_VERIFIED", "charts check"),
    **{"docs/orientation" + suffix + ".md": ("solo-vps agent", "--here", "--result -", "solo-vps.orientation.v1",
        "SNAPSHOT_ONLY", "GUIDE_CONFLICT", "PRIVATE_VERIFIED", "v2.0.0", "--task charts")
       for suffix in ("", ".ru", ".zh")},
    **{"docs/charts" + suffix + ".md": ("LOCAL_CHARTS", "charts init", "charts check", "RECORD_VIEWER",
        "HOLD_UNUSED_SLOT", "CORE_SAVED_CHARTS_MISSING", "restore-charts", "HISTORY_RESTORED")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_next.py": ('CLIENT_RELEASE = "v2.1.0"', *V20_CONTRACT["scripts/operator_next.py"][1:],
                                 "def charts_source(", "VERIFY_CHART_BACKUP"),
    "scripts/chart_service.py": ("HOLD_UNUSED_SLOT", "VIEWER_RECORDED", "INSPECT_DISPATCH"),
    "scripts/restic_runtime.py": ("def staging_lease(", "def restore_charts(", "CORE_SAVED_CHARTS_MISSING"),
    "experiments/topology/lab/v21_client.py": ("PUBLISHED_FETCH", "SIMULATED_CANDIDATE", "v2.0.0", "v2.1.0"),
    "experiments/topology/lab/v21_charts.py": ("def guided(", "def cards(", "def reboot("),
    "experiments/topology/lab/v21_fault.py": ("def hold(", "def lost(", "def published("),
    "experiments/topology/lab/v21_backup.py": ("def timer(", "def partial(", "def recover("),
}
V211_CONTRACT = {
    **V21_CONTRACT,
    "releases/v2.1.1.md": ("smisla-net/solo-vps", "1385408074", "v2.1.0", "v2.1.1", "FULL_SOURCE"),
    "scripts/operator_release.py": ("1385408074", "375163361", "smisla-net/solo-vps",
                                    "def _verify_origin(", "def _repository_scope("),
    "scripts/operator_next.py": ('CLIENT_RELEASE = "v2.1.1"', *V21_CONTRACT["scripts/operator_next.py"][1:]),
    "skills/solo-vps-setup/scripts/transport.py": ('TAG = "v2.1.1"', "1385408074", "375163361", "smisla-net/solo-vps", "def release_source(",
                                                    "http.followRedirects=false"),
    "skills/solo-vps-setup/SKILL.md": ("v2.1.1", "FULL_SOURCE", "worker status", "charts local"),
    "skills/solo-vps-operator/SKILL.md": ("v2.1.1", "name: solo-vps-operator",
                                          *V21_CONTRACT["skills/solo-vps-operator/SKILL.md"][2:]),
    **{"docs/command-reference" + suffix + ".md": ('<a id="github-owner"></a>', "1385408074", "smisla-net/solo-vps",
        "install --tag v2.1.1", "versions --offline") for suffix in ("", ".ru", ".zh")},
    "experiments/topology/lab/v211_client.py": ("v2.1.0", "v2.1.1", "SIMULATED", "PUBLISHED", "--transferred"),
}
V22_CONTRACT = {
    **V211_CONTRACT,
    "scripts/rebuild_sensor.py": ("SENTINEL_PROFILE", "SENTINEL_110_IDS", "1.1.5", "1.1.10", "evaluate_inspect"),
    "releases/v2.2.0.md": ("Debian 13", "26.04", "24.04", "FULL_SOURCE", "solo-vps-setup", "solo-vps-operator"),
    "scripts/operator_next.py": ('CLIENT_RELEASE = "v2.2.0"', *V211_CONTRACT["scripts/operator_next.py"][1:]),
    "skills/solo-vps-setup/scripts/transport.py": (
        'TAG = "v2.2.0"', *V211_CONTRACT["skills/solo-vps-setup/scripts/transport.py"][1:]),
    **{f"skills/{name}/SKILL.md": ("v2.2.0", *V211_CONTRACT[f"skills/{name}/SKILL.md"][1:])
       for name in ("solo-vps-setup", "solo-vps-operator")},
    **{"docs/command-reference" + suffix + ".md": (
        '<a id="github-owner"></a>', "1385408074", "smisla-net/solo-vps", "install --tag v2.2.0",
        "versions --offline") for suffix in ("", ".ru", ".zh")},
    **{"reviews/v2.2-acceptance" + suffix + ".md": ("V3", "24.04", "26.04", "Debian 13", "trixie-security")
       for suffix in ("", ".ru", ".zh")},
    **{"reviews/v2.2-provider" + suffix + ".md": ("V3", "FAILED_HOST_UNITS", "DASHBOARD_READY", "2966ce9")
       for suffix in ("", ".ru", ".zh")},
    **{"docs/fit" + suffix + ".md": ("Debian 13", "amd64", "DASHBOARD_READY", "solo-vps.json")
       for suffix in ("", ".ru", ".zh")},
    "docs/solo-vps.json": ("solo-vps.fit.v1", "v2.2.0", "5400", "DASHBOARD_READY"),
    "docs/llms.txt": ("v2.2.0", "solo-vps.json", "docs.solo-vps.smisla.net"),
    "scripts/maintenance_packages.py": ("trixie-security", "def signed_index(", "def cloud_cache("),
    "scripts/maintenance_permission.py": ("solo-vps-ubuntu-v1", "solo-vps-debian-v1", "PERMIT_EXPIRED", "ALREADY_ADMITTED"),
    "experiments/topology/lab/v22_client.py": ("v2.1.1", "v2.2.0", "SIMULATED_IDENTITY", "PUBLISHED_FETCH"),
    "experiments/topology/lab/v22_agent.py": ("def revision(", "def packaged_skill(", "def pack("),
}
V23_CONTRACT = {
    **V22_CONTRACT,
    **{key: tuple(value.replace("v2.2.0", "v2.3.0") for value in V22_CONTRACT[key])
       for key in ("scripts/operator_next.py", "skills/solo-vps-setup/scripts/transport.py",
                   "skills/solo-vps-setup/SKILL.md", "skills/solo-vps-operator/SKILL.md",
                   "docs/command-reference.md", "docs/command-reference.ru.md", "docs/command-reference.zh.md",
                   "docs/solo-vps.json", "docs/llms.txt")},
    "releases/v2.3.0.md": ("solo_start", "FULL_SOURCE", "nat-link", "solo-vps-setup", "solo-vps-operator"),
    **{"docs/mcp" + suffix + ".md": ("solo_start", "solo_plan", "solo_operation", "RECONCILE_ONLY",
                                      "Coolify", "GitHub", "Cloudflare") for suffix in ("", ".ru", ".zh")},
    **{"docs/nat-link" + suffix + ".md": ("PermitListen", "TLS_VERIFIED", "RestartSec")
       for suffix in ("", ".ru", ".zh")},
    **{"reviews/v2.3-acceptance" + suffix + ".md": ("V3", "V2", "4.7.10", "4.7.13", "NAT")
       for suffix in ("", ".ru", ".zh")},
    "scripts/operator_mcp.py": ("2.3.0", "def serve(", "def bind("),
    "scripts/mcp_store.py": ("solo-vps-mcp-application-v1", "def authorize("),
    "scripts/mcp_tools.py": ("solo_apply", "RECONCILE_ONLY", "def reconcile("),
    "scripts/mcp_panel.py": ("class Panel",),
    "scripts/mcp_host.py": ("SET TRANSACTION READ ONLY", "def observe("),
    "scripts/mcp_providers.py": ("CHECK_DNS", "CHECK_CI"),
    "scripts/nat_link.py": ("TLS_VERIFIED", "PermitListen"),
    "tests/test_mcp.py": ("RECONCILE_ONLY",),
    "tests/test_nat_link.py": ("nat_link",),
    "experiments/topology/lab/v23_client.py": ("v2.2.0", "v2.3.0", "SIMULATED_IDENTITY", "PUBLISHED_FETCH"),
    "experiments/topology/lab/v23_link.py": ("TLS_VERIFIED",),
}
V24_CONTRACT = {
    **V23_CONTRACT,
    **{key: tuple(value.replace("2.3.0", "2.4.0") for value in V23_CONTRACT[key])
       for key in ("scripts/operator_next.py", "scripts/operator_mcp.py",
                   "skills/solo-vps-setup/scripts/transport.py",
                   "skills/solo-vps-setup/SKILL.md", "skills/solo-vps-operator/SKILL.md",
                   "docs/command-reference.md", "docs/command-reference.ru.md", "docs/command-reference.zh.md",
                   "docs/solo-vps.json", "docs/llms.txt")},
    "releases/v2.4.0.md": ("solo_cluster", "handoff", "nat-link", "solo-vps-setup", "solo-vps-operator"),
    **{"docs/regional" + suffix + ".md": ("solo_cluster", "handoff", "PermitListen", "destination")
       for suffix in ("", ".ru", ".zh")},
    **{"reviews/v2.4-acceptance" + suffix + ".md": ("V2", "V3", "4.7.13", "NAT")
       for suffix in ("", ".ru", ".zh")},
    "scripts/regional.py": ("solo-vps.regional.v1", "BLOCK_BACKUP_REGION"),
    "scripts/regional_handoff.py": ("FENCE_OLD_WRITER", "NETWORK_DRIFT"),
    "tests/test_regional.py": ("test_explicit_network_per_resource", "test_remote_roundtrip"),
    "experiments/topology/lab/v24_client.py": ("v2.3.0", "v2.4.0", "SIMULATED_IDENTITY", "PUBLISHED_FETCH"),
    "experiments/topology/lab/v24_link.py": ("nat_link.py",),
    "experiments/topology/lab/v24_panel.py": ("INVENTORY",),
}
V241_CONTRACT = {
    **V24_CONTRACT,
    **{key: tuple(value.replace("2.4.0", "2.4.1") for value in V24_CONTRACT[key])
       for key in ("scripts/operator_next.py", "scripts/operator_mcp.py",
                   "skills/solo-vps-setup/scripts/transport.py",
                   "skills/solo-vps-setup/SKILL.md", "skills/solo-vps-operator/SKILL.md",
                   "docs/command-reference.md", "docs/command-reference.ru.md", "docs/command-reference.zh.md",
                   "docs/solo-vps.json", "docs/llms.txt")},
    "releases/v2.4.1.md": ("server_role", "handoff", "solo-vps-setup", "solo-vps-operator"),
    "experiments/topology/lab/client_history.py": ("v2.4.1", "PIN.fullmatch"),
    **{"docs/regional" + suffix + ".md": (*V24_CONTRACT["docs/regional" + suffix + ".md"],
                                            "server_role", "--pilot-sha256", "solo-vps.handoff.v2")
       for suffix in ("", ".ru", ".zh")},
    "scripts/regional.py": (*V24_CONTRACT["scripts/regional.py"], "CHECK_SERVER_ROLE"),
    "scripts/regional_handoff.py": (*V24_CONTRACT["scripts/regional_handoff.py"], "INVENTORIES_MATCH_WITH_PILOT"),
    "experiments/topology/lab/v24_client.py": (*V24_CONTRACT["experiments/topology/lab/v24_client.py"],
                                                 "v2.4.1", "--patch"),
    "experiments/topology/lab/v24_panel.py": ("INVENTORY", "explicit dual role"),
}
CONTRACTS = {
    "v1.0.0": V1_CONTRACT,
    "v1.1.0": V11_CONTRACT,
    "v1.2.0": V12_CONTRACT,
    "v1.3.0": V13_CONTRACT,
    "v1.4.0": V14_CONTRACT,
    "v1.5.0": V15_CONTRACT,
    "v1.6.0": V16_CONTRACT,
    "v1.7.0": V17_CONTRACT,
    "v1.8.0": V18_CONTRACT,
    "v1.9.0": V19_CONTRACT,
    "v2.0.0": V20_CONTRACT,
    "v2.1.0": V21_CONTRACT,
    "v2.1.1": V211_CONTRACT,
    "v2.2.0": V22_CONTRACT,
    "v2.3.0": V23_CONTRACT,
    "v2.4.0": V24_CONTRACT,
    "v2.4.1": V241_CONTRACT,
}
VERSION_RE = re.compile(r"^v0\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
CHANGELOG_RELEASE_RE_TEMPLATE = r"(?m)^## \[{version}\] - \d{{4}}-\d{{2}}-\d{{2}}\s*$"
REQUIRED_TRACKED = {
    "README.md",
    "README.en.md",
    "README.zh-CN.md",
    "docs/assets/brand/solo-vps-banner.svg",
    "docs/assets/brand/solo-vps-banner.en.svg",
    "docs/assets/brand/solo-vps-banner.zh-CN.svg",
    "CHANGELOG.md",
    "LICENSE",
    "PROJECT_PASSPORT.md",
    "ROADMAP.md",
    "Makefile",
    "docs/release-process.md",
}
FORBIDDEN_EXACT_PATHS = {
    "config/config.yml",
    "inventory.yml",
    ".sops.yaml",
    "secrets/recipients/production.txt",
}
FORBIDDEN_PREFIXES = (
    ".git/",
    ".venv/",
    "ansible/inventories/local/",
)
PRIVATE_KEY_FILENAME_RE = re.compile(
    r"(^|/)(id_(rsa|dsa|ecdsa|ed25519)|.*\.(pem|key|p12|pfx))$",
    re.IGNORECASE,
)
AGE_PRIVATE_PREFIX = b"AGE-" + b"SECRET-KEY-1"
PRIVATE_KEY_CONTENT_RE = re.compile(
    rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----|" + AGE_PRIVATE_PREFIX + rb"[0-9A-Z]{40,}",
    re.IGNORECASE,
)


class ReleaseCheckError(RuntimeError):
    pass


def forbidden_operator_path(name: str) -> bool:
    normalized = name.replace("\\", "/")
    basename = PurePosixPath(normalized).name
    if normalized in FORBIDDEN_EXACT_PATHS or normalized.startswith(FORBIDDEN_PREFIXES):
        return True
    if basename == ".env" or (basename.startswith(".env.") and basename != ".env.example"):
        return True
    if normalized.startswith("secrets/") and normalized not in {
        "secrets/README.md", "secrets/recipients/production.example.txt"
    } and not normalized.endswith(".enc.yaml"):
        return True
    return bool(PRIVATE_KEY_FILENAME_RE.search(normalized))


def run_git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    )


def validate_version(version: str) -> str:
    if version in CONTRACTS:
        return version[1:]
    match = VERSION_RE.fullmatch(version)
    if not match:
        raise ReleaseCheckError(
            "expected v0.MINOR.PATCH or a qualified version from " + ", ".join(CONTRACTS)
        )
    if int(match.group(1)) == 0:
        raise ReleaseCheckError("the first public release must start no lower than v0.1.0")
    return version[1:]


def require_release_files(root: Path, version_without_v: str) -> None:
    license_path = root / "LICENSE"
    if not license_path.is_file() or not license_path.read_text(encoding="utf-8").strip():
        raise ReleaseCheckError(
            "root LICENSE is required before a public release; the selected project license must be published in the repository"
        )

    contract = CONTRACTS.get("v" + version_without_v)
    if contract:
        major = version_without_v.split(".", 1)[0]
        for name, required in contract.items():
            source = root / name
            if source.is_symlink() or not source.is_file() or any(
                    word not in source.read_text(encoding="utf-8") for word in required):
                raise ReleaseCheckError(f"incomplete v{major} release contract in {name}")
            if run_git(root, "ls-files", "--error-unmatch", "--", name, check=False).returncode:
                raise ReleaseCheckError(f"untracked v{major} contract file: {name}")

    changelog_path = root / "CHANGELOG.md"
    if not changelog_path.is_file():
        raise ReleaseCheckError("CHANGELOG.md is required")
    changelog = changelog_path.read_text(encoding="utf-8")
    if "## [Unreleased]" not in changelog:
        raise ReleaseCheckError("CHANGELOG.md must retain an Unreleased section")
    release_re = re.compile(
        CHANGELOG_RELEASE_RE_TEMPLATE.format(version=re.escape(version_without_v))
    )
    if not release_re.search(changelog):
        raise ReleaseCheckError(
            f"CHANGELOG.md must contain a dated release heading: ## [{version_without_v}] - YYYY-MM-DD"
        )


def require_git_state(root: Path, version: str) -> None:
    try:
        inside = run_git(root, "rev-parse", "--is-inside-work-tree").stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise ReleaseCheckError("release dry run requires an initialized Git worktree") from exc
    if inside != "true":
        raise ReleaseCheckError("release dry run requires an initialized Git worktree")

    status = run_git(root, "status", "--porcelain=v1", "--untracked-files=all").stdout
    if status.strip():
        raise ReleaseCheckError("Git worktree must be clean before a release dry run")

    tag_check = run_git(root, "rev-parse", "-q", "--verify", f"refs/tags/{version}", check=False)
    if tag_check.returncode == 0:
        raise ReleaseCheckError(f"tag {version} already exists; released versions are immutable")

    for path in sorted(REQUIRED_TRACKED):
        tracked = run_git(root, "ls-files", "--error-unmatch", "--", path, check=False)
        if tracked.returncode != 0:
            raise ReleaseCheckError(f"required release file is not tracked by Git: {path}")


def inspect_archive_member(name: str, data: bytes | None) -> None:
    normalized = str(PurePosixPath(name))
    if normalized.startswith("../") or normalized.startswith("/"):
        raise ReleaseCheckError(f"unsafe path in release archive: {name}")
    if forbidden_operator_path(normalized):
        raise ReleaseCheckError(f"forbidden operator/local path is tracked in release snapshot: {normalized}")
    if data is not None and PRIVATE_KEY_CONTENT_RE.search(data):
        raise ReleaseCheckError(f"private-key material detected in release snapshot: {normalized}")


def inspect_git_archive(root: Path) -> int:
    try:
        archive = subprocess.run(
            ["git", "archive", "--format=tar", "HEAD"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise ReleaseCheckError("git archive HEAD failed during dry run") from exc

    member_count = 0
    with tempfile.TemporaryDirectory(prefix="solo-vps-release-"):
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tf:
            for member in tf.getmembers():
                member_count += 1
                if member.issym() or member.islnk():
                    raise ReleaseCheckError(f"release snapshot contains a symbolic/hard link: {member.name}")
                if member.isdir():
                    continue
                data = None
                if member.isfile():
                    extracted = tf.extractfile(member)
                    data = extracted.read() if extracted is not None else b""
                inspect_archive_member(member.name, data)
    if member_count == 0:
        raise ReleaseCheckError("release snapshot is empty")
    return member_count


def inspect_reachable_history(root: Path) -> int:
    """Inspect every locally reachable ref, including files deleted before HEAD."""
    names = run_git(root, "log", "--all", "--name-only", "--format=").stdout
    historical_paths = {line.strip().replace("\\", "/") for line in names.splitlines() if line.strip()}
    for normalized in sorted(historical_paths):
        if forbidden_operator_path(normalized):
            raise ReleaseCheckError(f"forbidden operator/local path exists in reachable Git history: {normalized}")

    try:
        patches = subprocess.run(
            ["git", "log", "--all", "--format=", "--patch", "--binary", "--no-ext-diff"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise ReleaseCheckError("reachable Git history inspection failed") from exc
    if PRIVATE_KEY_CONTENT_RE.search(patches):
        raise ReleaseCheckError("private-key material detected in reachable Git history")

    revision_count = int(run_git(root, "rev-list", "--count", "--all").stdout.strip() or "0")
    if revision_count == 0:
        raise ReleaseCheckError("reachable Git history is empty")
    return revision_count


def run_checks(root: Path, version: str) -> list[str]:
    version_without_v = validate_version(version)
    require_release_files(root, version_without_v)
    require_git_state(root, version)
    revision_count = inspect_reachable_history(root)
    member_count = inspect_git_archive(root)
    return [
        f"PASS release version: {version}",
        "PASS license/changelog prerequisites",
        "PASS clean Git state and absent release tag",
        f"PASS reachable Git history inspection: {revision_count} revisions",
        f"PASS tracked release snapshot inspection: {member_count} entries",
        "PASS DRY RUN ONLY: no tag, push, release, upload, or external write was performed",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="project repository root")
    parser.add_argument("--version", required=True, help="candidate release tag, e.g. v0.1.0")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    try:
        messages = run_checks(root, args.version)
    except ReleaseCheckError as exc:
        print(f"ERROR release dry run: {exc}", file=sys.stderr)
        print("NO RELEASE ACTIONS WERE PERFORMED", file=sys.stderr)
        return 2

    for message in messages:
        print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
