"""Public read-only responses, separate from the private journal and operation result v1."""

import json
import re

from scripts.operation_record import EXIT_CODES, PHASES
from scripts.operator_update import observation_fresh, operation_blocker


# Actions are data, never commands supplied by the target.
ACTIONS = {
    "NOT_REGISTERED": "REVIEW_REGISTRATION",
    "INSTALLATION_INVALID": "REVIEW_REGISTRATION",
    "JOURNAL_INVALID": "REVIEW_OPERATION",
    "REPORT_INVALID": "REVIEW_REPORT",
    "REPORT_UNCLEAR": "REVIEW_REPORT",
    "OPERATION_UNRESOLVED": "REVIEW_OPERATION",
    "REGISTRATION_CHANGED": "REVIEW_OPERATION",
    "AUDIT_FAILED": "RETRY_VERIFICATION",
    "PREVIOUS_BLOCKED": "REVIEW_PLAN",
    "STATUS_WARNING": "REVIEW_STATUS",
    "CONTROLLER_IO": "CHECK_CONTROLLER",
    "OBSERVATION_UNAVAILABLE": "CHECK_CONNECTION",
    "STALE_OBSERVATION": "REFRESH_STATUS",
    "PENDING_OPERATION": "REVIEW_OPERATION",
    "RESERVATION_UNKNOWN": "REVIEW_OPERATION",
    "TARGET_ACTIVE": "REVIEW_OPERATION",
    "RELEASE_UNVERIFIED": "REVIEW_RELEASE",
    "GITHUB_RATE_LIMIT": "RETRY_LATER",
    "VERSION_DRIFT": "REVIEW_VERSIONS",
    "COOLIFY_MISMATCH": "REVIEW_VERSIONS",
    "PROXY_MISMATCH": "REVIEW_VERSIONS",
    "PROXY_UNHEALTHY": "CHECK_RUNTIME",
    "CHECKS_INCOMPLETE": "CHECK_RUNTIME",
    "SENTINEL_REQUIRED": "REVIEW_SENTINEL",
    "NO_DIRECT_TRANSITION": "REVIEW_RELEASE",
    "PLAN_REQUIRED": "PREVIEW_PLAN",
    "EXECUTOR_UNAVAILABLE": "REVIEW_PLAN",
    "PLAN_BLOCKED": "REVIEW_PLAN",
    "NO_REPORT": "CHECK_STATUS",
    "MARKDOWN_ONLY": "READ_MARKDOWN",
    "HISTORY": "CHECK_STATUS",
    "OK": "NONE",
}


def response(query, reason, *, ok=False):
    document = {
        "schema": f"solo-vps.{query}.v1",
        "request_ok": ok,
        "exit_code": 0 if ok else 2,
        "reason_code": reason,
        "next_action": ACTIONS[reason],
    }
    if query in ("plan", "versions", "next"):
        document["executable"] = False
    if query == "next":
        document["requires_owner"] = not ok
    return document


def query_output(document, *, issue):
    """Format the same query once. Never copy free text, identifiers or raw command arguments."""
    if not issue:
        return json.dumps(document, separators=(",", ":"))

    query = {
        "solo-vps.next.v1": "next",
        "solo-vps.setup.v1": "setup", "solo-vps.move.v1": "move", "solo-vps.move.v2": "move",
        "solo-vps.logs.v1": "logs",
        "solo-vps.status.v1": "status", "solo-vps.versions.v1": "versions", "solo-vps.plan.v1": "update --plan",
    }[document["schema"]]
    if query == "setup":
        from scripts.operator_setup import HINTS

        allowed = set(HINTS) | {"OK"}
    elif query == "move":
        from scripts.operator_move import HINTS

        allowed = set(HINTS)
    elif query == "versions":
        from scripts.operator_versions import ACTIONS_BY_REASON

        allowed = set(ACTIONS_BY_REASON)
    else:
        allowed = set(ACTIONS)
    reason = document["reason_code"]
    if reason not in allowed:
        reason = "UNKNOWN"
    lines = [
        f"## Solo VPS · {query} · {reason}",
        "", "Local draft. Check for duplicates and remove private details before sharing.",
        "Use SECURITY.md for sensitive reports.", "",
        f"- Read-only query `{query}` returned `{reason}` (exit {document['exit_code']}).",
    ]
    if query == "next":
        entry = document.get("previous")
    else:
        entry = document.get("latest_completed")
    if query in ("logs", "next") and entry and entry.get("outcome"):
        outcome = entry["outcome"]
        if outcome in EXIT_CODES:
            lines.append(f"- Previous operation `{outcome}` (exit {EXIT_CODES[outcome]}).")
        stage = entry["phase"]["stopped_at"] if query == "logs" else entry["stopped_at"]
        if stage in PHASES:
            lines.append(f"- Stopped at `{stage}`.")
    if query == "setup":
        stage = document.get("completed")
        if stage in {"setup", "apply", "secure", "platform"}:
            lines.append(f"- Completed stage `{stage}`.")
        check = (document.get("last_verification") or {}).get("reason_code")
        if check in allowed:
            lines.append(f"- Previous dashboard check `{check}`.")
    if query == "versions" and document.get("mode") in {"LIVE", "TAG", "OFFLINE"}:
        lines.append(f"- Comparison mode `{document['mode']}`.")
    version = r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}"
    for label, key in (("Registered", "source"), ("Start", "start"), ("Reviewed", "reviewed"), ("Blocked at", "blocked_at")):
        tag = (document.get(key) or {}).get("tag")
        if isinstance(tag, str) and re.fullmatch("v" + version, tag):
            lines.append(f"- {label} `{tag}`.")
    gap = document.get("blocked_at") or {}
    if reason == "NO_DIRECT_TRANSITION" and all(
        isinstance(gap.get(k), str) and re.fullmatch(version, gap[k]) for k in ("from", "required_from")
    ):
        lines.append(f"- Previous release provides Coolify `{gap['from']}`. This step requires `{gap['required_from']}`.")
    lines.extend([
        "", "### Reproduction", "- CLI release or public commit — …",
        "- Дистрибутив, версия и архитектура / Distribution, release and architecture / 发行版、版本和架构 — …",
        "- Safe steps on a disposable system — …", "- Expected behavior — …",
        "- Observed behavior and impact — …", "- Workaround, if known — …",
    ])
    return "\n".join(lines)


def history_response(entry):
    if entry is None:
        reason, result = "NO_REPORT", None
    else:
        _, result = entry
        reason = "HISTORY" if result is not None else "MARKDOWN_ONLY"
    return {**response("logs", reason, ok=True), "latest_completed": result}


def plan_response(plan, observation):
    # The approval hash is computed before presentation. Only NO_OP can be confirmed.
    executable = plan["action"] == "NO_OP"
    proxy = observation["runtime"]["traefik"]
    return {
        **response("plan", "OK" if executable else "EXECUTOR_UNAVAILABLE", ok=True),
        "executable": executable,
        **{key: plan[key] for key in (
            "action", "tag", "active_commit", "target_commit", "from_version", "to_version", "plan_id",
        )},
        "observed_at": observation["observed_at"],
        "traefik": {"version": proxy["observed_version"], "digest": proxy["digest"]},
        "warnings": observation["warnings"],
    }


def runtime_checks_passed(result):
    runtime = result["runtime"]
    proxy = runtime.get("traefik", {})
    checks = result.get("checks", {})
    return bool(
        result["managed"] and not checks.get("failed") and set(checks.get("skipped", [])) <= {"audit"}
        and runtime.get("state") == "running" and runtime["health"] == "healthy" and runtime.get("image_id")
        and proxy.get("state") == "running" and proxy.get("health") == "healthy"
        and proxy.get("observed_version") and proxy.get("image_id") and proxy.get("digest")
    )


def stable_panel(release, manifest, result):
    """The callback already matched the protected receipt to the running image."""
    observed = result["runtime"]["observed_coolify"]
    return bool(
        manifest and manifest.get("version") == release["coolify_version"] == "4.7.10"
        and result.get("stable") == "verified" and result.get("architecture") == "x86_64"
        and result["managed_version"] == observed and observed and re.fullmatch(r"4\.7\.[1-9][0-9]{1,5}", observed)
        and int(observed.split(".")[-1]) > 10
    )


def stable_component_drift(manifest, result, proxy_drift):
    """Keep the same observation-only exceptions as versions, never an upgrade origin."""
    from scripts.operator_versions import image_ids, matches_agent, proxy_compatibility, sentinel_compatibility

    drift = []
    if proxy_drift:
        if not proxy_compatibility({"drift": ["traefik"]}, result, manifest):
            drift.append("traefik")
    elif result["runtime"]["traefik"]["image_id"] not in image_ids(manifest["proxy"]):
        drift.append("traefik")
    if not (matches_agent(result["sentinel"], manifest["sentinel"]) or sentinel_compatibility(result, manifest)):
        drift.append("sentinel")
    return drift


def status_response(release, manifest, result, phase, *, now=None, allow_stable=False):
    """Project only validated observation fields. Unknown host state is never an empty list."""
    runtime = result["runtime"]
    proxy = runtime.get("traefik", {})
    expected = manifest["proxy"] if manifest else None
    known = runtime["observation"] == "OBSERVED"
    observed_at = result["observed_at"] if known else None
    fresh = bool(observed_at and observation_fresh(observed_at, now=now))
    reservation = result.get("target_operation", {}).get("state", "unknown")
    checks = result.get("checks", {})
    proxy_drift = expected and proxy.get("digest") and proxy.get("observed_version") and (
        proxy["observed_version"] != expected["version"]
        or proxy["digest"] != expected["image"].partition("@")[2]
    )
    stable = allow_stable and known and stable_panel(release, manifest, result)
    healthy = runtime_checks_passed(result)
    if stable:
        agent = result.get("sentinel") or {}
        healthy = healthy and agent.get("state") == "running" and agent.get("health") == "healthy"
        # Compatibility requires healthy components. A health failure alone
        # cannot establish an image mismatch.
        drift = stable_component_drift(manifest, result, proxy_drift) if healthy else []
    elif allow_stable and not known and "stable" in result:
        # Without a running panel the receipt cannot be compared. Report the
        # missing observation before drawing conclusions about the proxy.
        drift = []
    else:
        drift = []
        if known and (
            runtime["observed_coolify"] != release["coolify_version"]
            or result["managed_version"] != runtime["observed_coolify"]
            or (allow_stable and "stable" in result)
        ):
            drift.append("coolify")
        if proxy_drift:
            drift.append("traefik")

    blocker = operation_blocker(phase is not None, result)
    if blocker:
        reason = blocker
    elif not known:
        reason = "OBSERVATION_UNAVAILABLE"
    elif not fresh:
        reason = "STALE_OBSERVATION"
    elif not manifest:
        reason = "RELEASE_UNVERIFIED"
    elif drift:
        reason = "VERSION_DRIFT"
    elif not healthy:
        reason = "CHECKS_INCOMPLETE"
    else:
        reason = "OK"

    return {
        **response("status", reason, ok=reason == "OK"),
        **({"channel": "stable"} if stable and reason == "OK" else {}),
        "source": {"tag": release["tag"], "commit": release["commit"], "verified": bool(manifest)},
        "observed_at": observed_at,
        "freshness": ("FRESH" if fresh else "STALE") if known else "UNKNOWN",
        "coolify": {
            "expected": release["coolify_version"],
            "managed": result["managed_version"],
            "observed": runtime["observed_coolify"] if known else None,
            "health": runtime["health"],
        },
        "traefik": {
            "expected": expected["version"] if expected else None,
            "observed": proxy.get("observed_version"),
            "health": proxy.get("health", "unknown"),
            "state": proxy.get("state", "unknown"),
        },
        "drift": drift,
        "pending_phase": phase,
        "pending_host": result["pending"] if known or result["pending"] else None,
        "reservation": reservation,
        "checks": {key: checks.get(key, []) for key in ("passed", "failed", "skipped")},
        "warnings": result["warnings"],
    }


def status_text(doc):
    source = doc["source"]
    state = "OK" if doc["request_ok"] else "BLOCKED · " + doc["reason_code"]
    lines = [
        f"Status: {state} · {doc['freshness']} · {doc['observed_at'] or 'UNKNOWN'}",
        f"Source: {source['tag']} {source['commit']} ({'verified' if source['verified'] else 'unverified'})",
    ]
    label = "expected"
    if doc.get("channel") == "stable":
        lines.append("Stable: running Coolify image matches the protected record.")
        label = "Reviewed baseline"
    for name in ("Coolify", "Traefik"):
        item = doc[name.lower()]
        lines.append(
            f"{name}: {item['observed'] or 'UNKNOWN'} ({item['health']}) · {label} {item['expected'] or 'UNKNOWN'}"
        )
    if doc["drift"]:
        lines.append(f"DRIFT: {', '.join(doc['drift'])} · managed Coolify {doc['coolify']['managed'] or 'UNKNOWN'}")
    pending = doc["pending_host"]
    host = "UNKNOWN" if pending is None else ", ".join(pending) or "none"
    lines.append(
        f"Pending: controller {doc['pending_phase'] or 'none'} · host {host} · reservation {doc['reservation']}"
    )
    for key in ("failed", "skipped"):
        if doc["checks"][key]:
            lines.append(f"Checks {key}: {', '.join(doc['checks'][key])}")
    lines.extend(f"Warning: {warning}" for warning in doc["warnings"])
    if not doc["request_ok"]:
        hint = {
            "REVIEW_OPERATION": "Review pending work before any retry. A reservation alone cannot prove liveness.",
            "CHECK_CONNECTION": "Check the controller tools, SSH connection and target privileges.",
            "REFRESH_STATUS": "Check clock sync and get a fresh status.",
            "REVIEW_RELEASE": "Verify the registered source checkout.",
            "REVIEW_VERSIONS": "Compare the registered release with the running components.",
            "CHECK_RUNTIME": "Review the failed or incomplete host checks.",
        }
        lines.append(f"Next: {hint[doc['next_action']]}")
    return "\n".join(lines)
