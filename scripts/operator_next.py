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




# Also included in the small installed controller. This path has no imports of
# optional host tools, no credential lookup, no subprocess and no local state.
class Receipt:
    """Bounded view of an untrusted response. Project only enum values and constants."""

    def __init__(self, doc):
        self.doc = doc
        self.reason = doc["reason_code"]
        self.phase = doc.get("phase")
        self.fields = {"schema", "reason_code", "exit_code", "request_ok"}
        self.info = {}
        self.check(type(doc["exit_code"]) is int and doc["exit_code"] in (0, 2)
                   and doc["request_ok"] is (doc["exit_code"] == 0))

    @staticmethod
    def check(ok):
        if not ok:
            raise ValueError("unsupported response")

    def shape(self, fields, *, failed, observed=True):
        required = self.fields.union(fields.split(), {"live_probe", "changes"})
        self.check(set(self.doc) == required and self.doc["request_ok"] is (not failed)
                   and self.doc["live_probe"] is observed and type(self.doc["changes"]) is int
                   and self.doc["changes"] == 0)

    @staticmethod
    def token(value):
        return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)

    def decode(self):
        purpose, fn = {
            "solo-vps.maintenance.v1": ("MAINTENANCE", self.packages),
            "solo-vps.delegation.v1": ("DELEGATION", self.permission),
            "solo-vps.rebuild.v1": ("REBUILD", self.recovery),
            "solo-vps.migrate.v1": ("MIGRATION", self.migration),
        }[self.doc["schema"]]
        step = fn()
        self.check(step)
        # A result can be copied, forged or stale. Never treat the writer's
        # exit code as authorization or copy a free-form reason into argv.
        actor = "HOST_ADMIN" if purpose in ("MAINTENANCE", "DELEGATION") else "CONTROLLER_OWNER"
        # REQUESTED can expire before the owner has signed anything.
        if purpose == "DELEGATION" and self.phase == "READY":
            actor = "LOCAL_AGENT"
        return dict(schema="solo-vps.receipt.v1", reason_code="SNAPSHOT_ONLY", request_ok=True, exit_code=0,
                    source_request_ok=self.doc["request_ok"], live_probe=False, changes=0, authority="NONE",
                    executable=False, requires_owner=True, source=purpose, phase=self.phase,
                    next_action=step, reader=actor, read_argv=None, **self.info)


    def package_list(self, packages, kind, blocked=()):
        import re
        self.check(type(packages) is list and len(packages) <= 32 and len(blocked) <= 32)
        seen = set()
        for pkg in (*packages, *blocked):
            name = pkg["name"]
            self.check(re.fullmatch("[a-z0-9][a-z0-9.+-]{0,63}", name) and name not in seen)
            seen.add(name)
            if kind == "docker":
                self.check(name == "containerd.io" or name.startswith("docker-"))
        for pkg in blocked:
            self.check(set(pkg) == {"name", "reason_code"} and re.fullmatch("[A-Z0-9_]{1,48}", pkg["reason_code"]))
        for pkg in packages:
            self.check(set(pkg) == {"name", "installed", "target", "bytes", "architecture", "sha256"}
                       and self.token(pkg["sha256"]) and pkg["architecture"] in ("amd64", "all")
                       and type(pkg["bytes"]) is int and 0 < pkg["bytes"] <= 512 * 1024**2
                       and all(re.fullmatch(r"[0-9][A-Za-z0-9.+:~_-]{0,110}", pkg[k])
                               for k in ("installed", "target"))
                       and pkg["installed"] != pkg["target"])

    def inventory(self):
        import re
        d = self.doc
        packages = d["packages"]
        self.check(set(packages) == {"installed", "ubuntu_security_outside_profile", "docker", "ubuntu"}
                   and type(packages["ubuntu_security_outside_profile"]) is int
                   and packages["ubuntu_security_outside_profile"] >= 0
                   and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", d["coolify"]))
        for kind in ("docker", "ubuntu"):
            row = packages[kind]
            self.check(set(row) == {"changes", "blocked"} and type(row["blocked"]) is list)
            self.package_list(row["changes"], kind, row["blocked"])
        runtime = {"containerd.io", "docker-ce", "docker-ce-cli", "docker-compose-plugin"}
        current = packages["installed"]
        self.check(set(d["runtime"]) == runtime and runtime <= set(current)
                   <= (runtime | {"docker-ce-rootless-extras", "docker-buildx-plugin"})
                   and all(re.fullmatch(r"[0-9][A-Za-z0-9.+:~_-]{0,110}", current[k]) for k in current)
                   and all(d["runtime"][k] == current[k].split(":")[-1].split("-")[0] for k in runtime))

    def effect(self):
        d = self.doc
        docker = d["component"] == "docker"
        clients = ["coolify-proxy", "coolify-sentinel"] if docker else []
        self.package_list(d["packages"], d["component"])
        self.check(d["impact"] == ("ENGINE_RESTART_POSSIBLE" if docker else "SYSTEM_LIBRARIES")
                   and d["index_freshness"] == "UNKNOWN" and type(d["affected_containers"]) is int
                   and 0 < d["affected_containers"] <= 256 and d["reconnect_if_stale"] == clients
                   and type(d["restart_intents"]) is list
                   and sorted(set(d["restart_intents"])) == d["restart_intents"]
                   and set(d["restart_intents"]) <= set(clients))
        if d["restart_intents"]:
            self.check(self.phase in ("INSTALLING", "VERIFIED"))

    def pending(self, paired):
        self.effect()
        d = self.doc
        docker = d["component"] == "docker"
        expected = "CHECK_PACKAGE_STATE"
        if self.phase == "ARMED" and d["package_state"] == "BEFORE":
            # Only the Ubuntu profile supports a delegated transaction. The
            # response does not include the underlying permission record.
            restricted = not docker and d["next_action"] == "REVIEW_CANCEL"
            expected = "REVIEW_RESUME" if paired and not restricted else "REVIEW_CANCEL"
        if self.phase == "CANCELLED" and paired:
            expected = "FINISH_CANCELLATION"
        if self.phase in ("INSTALLING", "VERIFIED") and paired and d["package_state"] == "AFTER":
            expected = "RECONCILE_DOCKER" if docker else "VERIFY_INSTALLED"
        self.check(d["next_action"] == expected)

    def packages(self):
        d, phase = self.doc, self.phase
        if self.reason == "HOST_INSPECTED":
            self.shape("coolify channel services packages runtime reboot_pending package_index source "
                       "last_package_effect last_installer last_package_plan_id index_freshness", failed=False)
            self.inventory()
            phase = d["last_package_effect"]
            self.check(phase in (None, "VERIFIED", "CANCELLED") and type(d["reboot_pending"]) is bool
                       and d["package_index"] == "LOCAL" and d["index_freshness"] == "UNKNOWN"
                       and d["source"] == "SEPARATE_ADMIN_REGISTRATION"
                       and d["channel"] in ("reviewed", "stable") and type(d["services"]) is int
                       and 0 < d["services"] <= 256)
            self.phase = phase
            if phase is None:
                self.check(d["last_installer"] is None and d["last_package_plan_id"] is None)
                return "REVIEW_HOST"
            self.check(self.token(d["last_package_plan_id"]))
            status = d["last_installer"]
            self.info.update(installer=status, reboot_pending=d["reboot_pending"])
            if phase == "CANCELLED":
                self.check(status == "NOT_STARTED")
                return "CHECK_CANCELLATION"
            self.check(status in ("SUCCESS", "FAILED", "UNKNOWN"))
            return "VERIFY_APPLICATION" if status == "SUCCESS" else "REVIEW_INSTALLER"
        if self.reason == "CHECK_GUARD_DIRECTORY":
            self.shape("plan_id component packages reconnect_if_stale restart_intents affected_containers impact "
                       "reboot_pending index_freshness phase installer next_action", failed=True)
            self.check(d["component"] in ("docker", "ubuntu") and self.token(d["plan_id"])
                       and phase == "CANCELLED" and d["installer"] == "NOT_STARTED"
                       and type(d["reboot_pending"]) is bool and d["packages"]
                       and d["next_action"] == "REVIEW_TEMPORARY_CLAIM")
            self.effect()
            self.info.update(installer="NOT_STARTED", reservation=False)
            return "REVIEW_TEMPORARY_CLAIM"
        self.check(self.reason in ("MAINTENANCE_PENDING", "INCOMPLETE_CLAIM"))
        self.shape("plan_id component packages reconnect_if_stale restart_intents affected_containers impact "
                   "reboot_pending index_freshness package_state phase installer unit_active next_action", failed=True)
        paired = self.reason == "MAINTENANCE_PENDING"
        state, result = d["package_state"], d["installer"]
        self.check(d["component"] in ("docker", "ubuntu") and self.token(d["plan_id"])
                   and type(d["unit_active"]) is bool and type(d["reboot_pending"]) is bool
                   and type(d["packages"]) is list and 0 < len(d["packages"]) <= 32
                   and state in ("BEFORE", "AFTER", "PARTIAL", "UNKNOWN")
                   and phase in ("ARMED", "INSTALLING", "VERIFIED", "CANCELLED")
                   and (paired or phase in ("ARMED", "INSTALLING")))
        if phase in ("CANCELLED", "ARMED"):
            self.check(result == "NOT_STARTED")
        else:
            self.check(result in ("UNKNOWN", "FAILED", "SUCCESS"))
        self.pending(paired)
        self.info.update(package_state=state, installer=result, reservation=paired, unit_active=d["unit_active"])
        if not paired:
            return "CHECK_BOTH_RECORDS"
        if d["unit_active"]:
            return "WAIT_AND_RECHECK"
        if state == "BEFORE" and phase == "ARMED":
            return "REVIEW_UNSTARTED_JOB"
        if state == "BEFORE" and phase == "CANCELLED":
            return "CHECK_CANCELLATION"
        if state == "AFTER" and phase in ("INSTALLING", "VERIFIED"):
            return "REVIEW_INSTALLER" if result != "SUCCESS" else "VERIFY_WITH_RESERVATION"
        return "CHECK_PACKAGE_STATE"

    def permission(self):
        d = self.doc
        self.check(self.phase in ("REQUESTED", "READY", "ADMITTED", "CHECKED", "DONE", "REVOKED", "CANCELLED"))
        expired = self.reason in ("PERMIT_EXPIRED", "NEW_BOOT")
        self.check((expired and self.phase in ("REQUESTED", "READY")) or self.reason == self.phase)
        self.check(self.token(d["operation"]) and self.token(d["plan_id"])
                   and all(type(d[k]) is int and d[k] > 0 for k in ("expires", "packages", "generation")))
        status = d["installer"]
        if self.phase in ("CHECKED", "DONE"):
            self.check(status in ("SUCCESS", "FAILED", "UNKNOWN"))
        else:
            self.check(status is None)
        review = self.phase == "DONE" and status != "SUCCESS"
        self.shape("phase operation plan_id expires packages generation next_action installer",
                   failed=expired or review, observed=False)
        self.check(d["packages"] <= 19)
        expected = {"REQUESTED": "AUTHORIZE_OR_REVOKE", "READY": "RUN", "REVOKED": "REVIEW_PLAN",
                    "CANCELLED": "REVIEW_PLAN", "ADMITTED": "RECONCILE", "CHECKED": "CHECK_RESERVATION",
                    "DONE": "REVIEW_INSTALLER" if review else "VERIFY_APPLICATION"}
        self.check(d["next_action"] == ("REVOKE" if expired else expected[self.phase]))
        self.info["installer"] = status
        if expired:
            return "CHECK_EXPIRED_PERMISSION"
        return {"REQUESTED": "REVIEW_OWNER_REQUEST", "READY": "RECHECK_PERMISSION",
                "ADMITTED": "CHECK_BOTH_RECORDS", "CHECKED": "CHECK_BOTH_RECORDS",
                "DONE": "REVIEW_INSTALLER" if review else "VERIFY_APPLICATION",
                "REVOKED": "REVIEW_REVOKED", "CANCELLED": "CHECK_CANCELLATION"}[self.phase]

    def recovery(self):
        d, phase = self.doc, self.phase
        self.check(d["public_handoff"] is False and self.token(d["operation"]))
        self.info["public_handoff"] = False
        if self.reason == "PRIVATE_VERIFIED":
            self.shape("phase operation public_handoff rollback quarantine source_fencing services next_action",
                       failed=False)
            self.check(phase == self.reason and d["rollback"] is False and d["quarantine"] is True
                       and d["source_fencing"] == "OWNER_ATTESTED"
                       and type(d["services"]) is int and 1 <= d["services"] <= 4
                       and d["next_action"] == "REVIEW_EXTERNAL_HANDOFF")
            return "VERIFY_PRIVATE_DATA"
        fields = "phase operation public_handoff kind reservation "
        if d["kind"] == "capture":
            pending = self.reason == "CAPTURE_PENDING"
            self.shape(fields + "sha256", failed=pending)
            self.check(type(d["reservation"]) is bool and (d["sha256"] is None or self.token(d["sha256"])))
            if phase in ("STORED", "REOPENING", "CAPTURED"):
                self.check(self.token(d["sha256"]))
            if phase in ("CLOSING", "FROZEN", "SUSPENDING_PANEL", "SNAPSHOT"):
                self.check(d["sha256"] is None)
            if pending:
                self.check(phase in ("CLOSING", "FROZEN", "SUSPENDING_PANEL", "SNAPSHOT", "STORED",
                                     "ABORTING", "REOPENING", "CAPTURED", "CANCELLED")
                           and (d["reservation"] or phase == "CLOSING"))
                return "CHECK_SOURCE_WRITERS"
            self.check(phase in ("CAPTURED", "CANCELLED") and self.reason == phase and not d["reservation"])
            if phase == "CAPTURED":
                return "VERIFY_EXTERNAL_COPY"
            return "CHECK_CANCELLATION"
        self.check(d["kind"] == "restore" and (d["reservation"] is True
                   or (d["reservation"] is False and phase == "FENCING")))
        self.check(phase in ("FENCING", "ISOLATED", "IMPORTING_PANEL", "PANEL_IMPORTED", "BINDING_SENSOR",
                             "SENSOR_STARTED", "PREPARING_SERVICES", "STARTING_SERVICE", "IMPORTING_DATA",
                             "STAGED", "OPENING", "PRIVATE_VERIFIED"))
        fields += "quarantine"
        if phase in ("STAGED", "OPENING", "PRIVATE_VERIFIED"):
            fields += " rollback writer_access"
            access = d["writer_access"]
            self.check(d["rollback"] is False and type(access) is list and 1 <= len(access) <= 4
                       and all(v in ("ACTIVE", "BOTH_GRANTED", "DB_LOGIN", "FILE_OWNER", "CLOSED", "UNKNOWN")
                               for v in access))
            self.info.update(writer_access=access, rollback=False)
        if self.reason == "CHECK_REPLACEMENT":
            self.check(d["failed_check"] in
                       ("SERVICE_READ_TIMEOUT", "READ_TIMEOUT", "CHECK_SENSOR", "SENSOR_NETWORK",
                        "SENTINEL_STALE", "PRIVATE_TLS", "CHECK_WRITER", "EVIDENCE_CHANGED", "OTHER"))
            fields += " failed_check"
            self.info["failed_check"] = d["failed_check"]
        self.shape(fields, failed=self.reason != "ISOLATED")
        if self.reason == "CHECK_REPLACEMENT":
            self.check(d["quarantine"] == "UNKNOWN")
            return "CHECK_ISOLATION"
        self.check(d["quarantine"] is True)
        if phase == "ISOLATED":
            self.check(self.reason in ("ISOLATED", "REBOOT_REQUIRED"))
            return "CHECK_ISOLATION"
        if phase == "IMPORTING_PANEL":
            self.check(self.reason == "INSPECT_PARTIAL_IMPORT")
            return "NEVER_REPEAT_IMPORT"
        self.check(self.reason == "RESTORE_PENDING" and phase != "PRIVATE_VERIFIED")
        return "CHECK_WRITERS" if phase in ("STAGED", "OPENING") else "PRESERVE_QUARANTINE"

    def migration(self):
        d, phase = self.doc, self.phase
        self.check(d["public_handoff"] is False)
        if phase == "UNVERIFIED":
            self.shape("phase receipts direction return_authorized interrupted_access public_handoff", failed=True)
            self.check(self.reason in (
                "APPLICATION_HEALTH", "PINNED_ACCESS_FAILED", "CHECK_SERVICE", "OUTCOME_UNKNOWN",
                "DATABASE_ENDPOINT", "APPLICATION_DATABASE", "SERVICE_UNAVAILABLE", "POSTGRES_UNAVAILABLE",
                "DATA_DRIFT", "TARGET_OCCUPIED",
                "INCONSISTENT_RECEIPTS", "OPERATION_DRIFT", "COMMAND_DRIFT", "GATE_NOT_DURABLE",
                "DOCKER_FAILED", "LOGIN_DRIFT", "HOST_BUSY", "WRITER_PRESENT", "RECEIPT_INVALID"))
            rows = d["receipts"]
            self.check(type(rows) is dict and set(rows) == {"source", "target"}
                       and rows["source"] in ("PRIMARY", "ACTIVE", "RETURNED", "CLOSING", "FROZEN", "RELEASED",
                                              "RETURNING", "UNKNOWN")
                       and rows["target"] in ("EMPTY", "RESERVED", "STAGED", "OPENING", "ACTIVE", "CANCELLED", "UNKNOWN")
                       and d["return_authorized"] is False and d["interrupted_access"] == "UNKNOWN"
                       and d["direction"] in ("FORWARD_ONLY", "CHECK_REQUIRED"))
            # Unverified status omits operation IDs and lab mode. Even a pair
            # with compatible phases can belong to different operations.
            if d["direction"] == "FORWARD_ONLY":
                self.check(rows["source"] == "RELEASED" and rows["target"] in ("STAGED", "OPENING", "ACTIVE"))
            self.info.update(receipts=rows, direction=d["direction"], return_authorized=False,
                             public_handoff=False, interrupted_access="UNKNOWN", lab=None)
            return "CHECK_BOTH_RECORDS"
        self.check(type(d["lab"]) is bool and self.token(d["operation"]))
        # The producer can reject duplicate keys inside the transfer receipt.
        # The saved status itself must still be a valid, exact failure envelope.
        missing = self.reason in ("ARCHIVE_REQUIRED", "ARCHIVE_DRIFT", "UNSAFE_PATH", "UNSAFE_FILE",
                                  "FILE_CHANGED", "INPUT_INVALID")
        self.check(self.reason == phase or missing)
        fields = "operation lab public_handoff phase direction"
        self.check(phase in ("PLANNED", "RESERVED", "WITHDRAWING", "CLOSING", "COPYING", "STAGED",
                             "RELEASED", "OPENING", "PRIVATE_READY", "RETURNING", "RETURNED"))
        committed = phase in ("RELEASED", "OPENING", "PRIVATE_READY")
        if missing:
            self.check(committed or phase == "STAGED")
        elif committed or phase == "STAGED":
            fields += " archive_sha256"
            self.check(self.token(d["archive_sha256"]))
        if phase in ("CLOSING", "RETURNING", "OPENING"):
            fields += " interrupted_access"
            row = d["interrupted_access"]
            self.check(type(row) is dict and set(row) == {"side", "database_login", "application_owns_files"}
                       and row["side"] == ("target" if phase == "OPENING" else "source")
                       and type(row["database_login"]) is bool and type(row["application_owns_files"]) is bool)
            self.info["interrupted_access"] = row
        self.shape(fields, failed=missing)
        self.check(d["direction"] == ("FORWARD_ONLY" if committed else "NOT_RELEASED"))
        self.info.update(lab=d["lab"], public_handoff=False, direction=d["direction"])
        if missing:
            self.info.update(archive="UNVERIFIED", return_authorized=False)
            return "VERIFY_ARCHIVE_AND_WRITERS"
        return "VERIFY_NEW_WRITER_ONLY" if committed else "CHECK_BOTH_WRITERS"


def read_receipt(stream):
    """Read one small document from stdin. Never echo input, even for invalid data."""
    import json

    def pairs(items):
        value = dict(items)
        Receipt.check(len(value) == len(items))
        return value

    def bad(_):
        raise ValueError("invalid number")

    try:
        raw = stream.read(65537)
        Receipt.check(0 < len(raw) <= 65536)
        receipt = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=bad, parse_float=bad)
        return Receipt(receipt).decode()
    except (ValueError, KeyError, OSError, TypeError, RecursionError, OverflowError):
        return dict(schema="solo-vps.receipt.v1", request_ok=False, exit_code=2,
                    reason_code="CHECK_RECEIPT", next_action="REVIEW_ORIGINAL", source="UNKNOWN",
                    read_argv=None, requires_owner=True, authority="NONE", executable=False,
                    changes=0, live_probe=False)
