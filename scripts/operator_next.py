"""One read-only recommendation. A previous operation cannot certify the current host."""

from scripts.operator_queries import response


HINTS = {
    "NONE": "No immediate action. This check excludes audit and never approves changes.",
    "CHECK_CONTROLLER": "Check local permissions, storage and controller tools.",
    "REVIEW_REGISTRATION": "Check the existing registration and target identity with the owner.",
    "REVIEW_OPERATION": "Preserve reservations. Reconcile the operation with the owner before any retry.",
    "REVIEW_REPORT": "Review the private report on the controller with the owner. Do not retry.",
    "READ_MARKDOWN": "Read the legacy report privately on the controller before deciding.",
    "RETRY_VERIFICATION": "Review the failed audit with the owner. Repeat verification only. Do not reapply the update.",
    "REVIEW_PLAN": "Review the previous blocked plan with the owner. Do not apply it.",
    "CHECK_CONNECTION": "Check controller tools, SSH connectivity and privileges before reading status again.",
    "REFRESH_STATUS": "Check clock sync and refresh status.",
    "REVIEW_RELEASE": "Verify the registered source checkout.",
    "REVIEW_VERSIONS": "Compare the registered release with the running components using solo-vps versions.",
    "CHECK_RUNTIME": "Inspect incomplete checks using solo-vps status.",
    "REVIEW_STATUS": "Read the warnings in solo-vps status with the owner.",
}


def _report_reason(entry, current):
    phase, changes = entry["phase"], entry["changes"]
    outcome, action = entry["outcome"], entry["next_action"]
    if (phase["active"] or entry["execution_state"] != "STOPPED" or changes["host"] == "UNKNOWN"
            or outcome == "RESUME_REQUIRED" or action in ("RECONCILE_AND_RESUME", "WAIT_FOR_EXECUTOR")):
        return "OPERATION_UNRESOLVED"

    checks, runtime, source = entry["checks"], entry["runtime"], entry["source"]
    passed, failed, skipped = (set(checks[key]) for key in ("passed", "failed", "skipped"))
    if (passed & failed or passed & skipped or failed & skipped
            or source["active_commit"] != current["source"]["commit"]):
        return "REPORT_UNCLEAR"

    observed = runtime["observed_coolify"]
    matched = observed is not None and observed == runtime["expected_coolify"] == current["coolify"]["observed"]
    last = phase["last_completed"]
    if (outcome == "FAILED" and action == "RETRY_VERIFICATION" and matched
            and changes == {"source": "STAGED", "host": "APPLIED"}
            and source["target_commit"] and source["target_commit"] != source["active_commit"]
            and phase["stopped_at"] == "audit" and last == "host_verification"
            and failed == {"audit"} and {"coolify", "host"} <= passed and not skipped):
        return "AUDIT_FAILED"
    if (outcome == "BLOCKED" and action == "REVIEW_PLAN" and last == "plan"
            and phase["stopped_at"] in ("preflight", "target_reservation")
            and changes["host"] == "NOT_STARTED" and changes["source"] in ("NOT_STARTED", "UNCHANGED")):
        return "PREVIOUS_BLOCKED"
    if (action != "NONE" or phase["stopped_at"] or failed or entry["warnings"]
            or source["active_commit"] != source["target_commit"]):
        return "REPORT_UNCLEAR"
    if (outcome == "SUCCESS" and last == "registration" and passed == {"registration"}
            and changes == {"source": "UNCHANGED", "host": "NOT_STARTED"}
            and runtime["observation"] == "UNKNOWN"
            and runtime["expected_coolify"] == current["coolify"]["expected"]):
        return "OK"
    if matched and outcome == "NO_OP" and changes == {"source": "UNCHANGED", "host": "NONE"}:
        if last == "plan" and {"source", "plan", "coolify_container"} <= passed:
            return "OK"
        if last == "complete" and {"coolify", "host", "audit"} <= passed and not skipped:
            return "OK"
    if (matched and outcome == "SUCCESS" and last == "complete" and not skipped
            and changes == {"source": "ACTIVATED", "host": "APPLIED"}
            and {"coolify", "host", "audit"} <= passed):
        return "OK"
    return "REPORT_UNCLEAR"


def next_response(current, history, *, runtime_ok=False):
    entry = history.get("latest_completed")
    previous = {"kind": history["reason_code"]}
    if entry:
        previous.update(
            outcome=entry["outcome"], host=entry["changes"]["host"], execution=entry["execution_state"],
            last_completed=entry["phase"]["last_completed"], stopped_at=entry["phase"]["stopped_at"],
            updated_at=entry["updated_at"],
        )
        if entry["checks"]["failed"]:
            previous["failed_checks"] = sorted(set(entry["checks"]["failed"]))
        prior = _report_reason(entry, current)
    else:
        prior = "OK" if previous["kind"] == "NO_REPORT" else previous["kind"]

    reason = current["reason_code"]
    if reason not in ("PENDING_OPERATION", "TARGET_ACTIVE", "RESERVATION_UNKNOWN") and prior == "OPERATION_UNRESOLVED":
        reason = prior
    elif (reason == "VERSION_DRIFT" and prior == "AUDIT_FAILED" and runtime_ok
          and current["drift"] == ["coolify"] and not current["warnings"]
          and current["coolify"]["managed"] == current["coolify"]["observed"]):
        # Audit precedes source activation. The old registration alone can explain this difference.
        reason = prior
    elif reason == "OK":
        reason = "STATUS_WARNING" if current["warnings"] else prior
    return {
        **response("next", reason, ok=reason == "OK"),
        "current": {
            "reason_code": current["reason_code"], "freshness": current["freshness"],
            "observed_at": current["observed_at"], "reservation": current["reservation"],
            "coolify": current["coolify"]["observed"], "registered": current["coolify"]["expected"],
            "audit_checked": False,
        },
        "previous": previous,
    }


EXPLANATIONS = {
    "OK": "All observed checks passed. Audit and recovery were outside this request.",
    "TARGET_ACTIVE": "A target operation is still reserved. Its final result is unknown.",
    "RESERVATION_UNKNOWN": "The target could not confirm whether another operation owns it.",
    "PENDING_OPERATION": "An unfinished operation prevents another change.",
    "OPERATION_UNRESOLVED": "The previous report cannot establish whether the write finished.",
    "REPORT_UNCLEAR": "The previous outcome does not agree with the current installation or its checks.",
    "REPORT_INVALID": "The stored operation report could not be validated.",
    "MARKDOWN_ONLY": "The previous report has no structured result.",
    "AUDIT_FAILED": "Host checks completed but the previous audit failed. Reapplying may repeat a write.",
    "PREVIOUS_BLOCKED": "The previous plan stopped before a host change.",
    "STALE_OBSERVATION": "The last observation is outside the freshness window.",
    "STATUS_WARNING": "The observation contains a warning that needs owner review.",
    "VERSION_DRIFT": "A running version or image differs from the registered source or managed marker.",
    "CHECKS_INCOMPLETE": "A required component is unhealthy or lacks a complete identity.",
    "OBSERVATION_UNAVAILABLE": "No usable observation. The host's health is unknown.",
    "RELEASE_UNVERIFIED": "The registered checkout could not be verified.",
    "NOT_REGISTERED": "No installation was registered in the selected controller state.",
    "INSTALLATION_INVALID": "The installation or its target identity failed validation.",
    "JOURNAL_INVALID": "The controller journal and registration cannot be reconciled.",
    "REGISTRATION_CHANGED": "Registration changed during the observation. The result was discarded.",
    "CONTROLLER_IO": "Controller storage could not be read safely.",
}


def diagnosis(decision, current=None):
    """Never suggest a write or invent a root cause from missing data."""
    reason, action = decision["reason_code"], decision["next_action"]
    evidence = []
    if current and reason in ("VERSION_DRIFT", "CHECKS_INCOMPLETE", "STATUS_WARNING", "OK"):
        evidence.extend("drift/" + item for item in current["drift"])
        evidence.extend("failed/" + key for key in current["checks"]["failed"])
        evidence.extend("skipped/" + key for key in current["checks"]["skipped"] if key != "audit")
        for key in ("coolify", "traefik"):
            if current[key]["health"] != "healthy":
                evidence.append(key + "/" + current[key]["health"])
    if decision.get("pending_phase"):
        evidence.append("pending/" + decision["pending_phase"])
    elif reason == "PENDING_OPERATION" and current:
        evidence.extend("target/" + key for key in current["pending_host"] or [])
    if reason == "AUDIT_FAILED":
        evidence.append("previous/audit")
    follow_up = {
        "REVIEW_OPERATION": "logs", "REVIEW_PLAN": "logs", "RETRY_VERIFICATION": "logs",
        "CHECK_RUNTIME": "status", "REVIEW_STATUS": "status", "REVIEW_VERSIONS": "versions",
    }.get(action)
    return {
        **response("diagnose", reason, ok=decision["request_ok"]), "read_only": True, "executable": False,
        "requires_owner": decision["requires_owner"], "audit_checked": False,
        "cause": EXPLANATIONS.get(reason, "Insufficient evidence to continue."),
        "evidence": evidence, "advice": HINTS.get(action, "Stop and review with the owner."),
        "read_argv": ["solo-vps", follow_up, "--json"] if follow_up else None,
    }


def agent_brief(document):
    keys = ("exit_code", "request_ok", "reason_code", "next_action", "requires_owner", "executable")
    return {"schema": "solo-vps.agent.v1", **{k: document[k] for k in keys},
            "read_argv": document["read_argv"], "audit_checked": False}


def diagnosis_text(doc):
    lines = [doc["reason_code"] + " · " + doc["cause"]]
    if doc["evidence"]:
        lines.append("Evidence · " + ", ".join(doc["evidence"]))
    lines.append(doc["advice"])
    if doc["read_argv"]:
        lines.append("Read only · " + " ".join(doc["read_argv"]))
    return "\n".join(lines)


def next_text(document):
    lines = [f"Next · {document['reason_code']} · read-only"]
    if phase := document.get("pending_phase"):
        lines.append(f"Pending on controller · {phase}. Host check skipped.")
    if current := document.get("current"):
        lines.append(
            f"Host · {current['reason_code']} · {current['freshness']} · Coolify {current['coolify'] or 'unknown'}"
            f" (registered {current['registered']}) · reservation {current['reservation']} · audit excluded"
        )
        previous = document["previous"]
        if "outcome" in previous:
            stage = previous["stopped_at"]
            lines.append(
                f"Previous · {previous['outcome']} · host {previous['host']} · {previous['execution']}"
                + (f" at {stage}" if stage else "") + f" · {previous['updated_at']}"
            )
            if previous["outcome"] == "RESUME_REQUIRED":
                lines.append(f"Last confirmed phase · {previous['last_completed'] or 'unknown'}")
            if previous.get("failed_checks"):
                lines.append("Previously failed · " + ", ".join(previous["failed_checks"]))
        else:
            lines.append(f"Previous · {previous['kind']}")
    lines.append(HINTS[document["next_action"]])
    return "\n".join(lines)
