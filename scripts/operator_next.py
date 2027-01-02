"""One read-only recommendation. A previous operation cannot certify the current host."""

from scripts.operation_record import matches_registration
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


def _report_reason(entry, current, registration):
    phase, changes = entry["phase"], entry["changes"]
    outcome, action = entry["outcome"], entry["next_action"]
    if (phase["active"] or entry["execution_state"] != "STOPPED" or changes["host"] == "UNKNOWN"
            or outcome == "RESUME_REQUIRED" or action in ("RECONCILE_AND_RESUME", "WAIT_FOR_EXECUTOR")):
        return "OPERATION_UNRESOLVED"

    checks, runtime, source = entry["checks"], entry["runtime"], entry["source"]
    passed, failed, skipped = (set(checks[key]) for key in ("passed", "failed", "skipped"))
    if phase["last_completed"] == "registration" and registration is not None:
        # This one receipt records the creation of the registration, never a
        # host change or proof of the selected checkout. Current checks still win.
        if (matches_registration(entry, registration)
                and registration["release"]["commit"] == current["source"]["commit"]
                and runtime["expected_coolify"] == current["coolify"]["expected"]
                and (source["active_commit"] == current["source"]["commit"]
                     or (registration.get("ssh_host_pin") and current["source"]["verified"]))):
            return "OK"
        return "REPORT_UNCLEAR"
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


def next_response(current, history, *, runtime_ok=False, registration=None):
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
        prior = _report_reason(entry, current, registration)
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
        system = "debian" if "debian" in packages else "ubuntu"
        outside = system + "_security_outside_profile"
        self.check(set(packages) == {"installed", outside, "docker", system}
                   and type(packages[outside]) is int and packages[outside] >= 0
                   and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", d["coolify"]))
        for kind in ("docker", system):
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
            # Only OS security plans support a delegated transaction. The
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
            self.check(d["component"] in ("docker", "ubuntu", "debian") and self.token(d["plan_id"])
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
        self.check(d["component"] in ("docker", "ubuntu", "debian") and self.token(d["plan_id"])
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


def one_document(stream):
    """Read one small document from stdin. Never echo input, even for invalid data."""
    import json

    def pairs(items):
        value = dict(items)
        Receipt.check(len(value) == len(items))
        return value

    def bad(_):
        raise ValueError("invalid number")

    raw = stream.read(65537)
    Receipt.check(0 < len(raw) <= 65536)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=bad, parse_float=bad)


def read_receipt(stream):
    try:
        return Receipt(one_document(stream)).decode()
    except (ValueError, KeyError, OSError, TypeError, RecursionError, OverflowError):
        return dict(schema="solo-vps.receipt.v1", request_ok=False, exit_code=2,
                    reason_code="CHECK_RECEIPT", next_action="REVIEW_ORIGINAL", source="UNKNOWN",
                    read_argv=None, requires_owner=True, authority="NONE", executable=False,
                    changes=0, live_probe=False)


# Keep the offline entry point in a file shipped by both generations of
# the compact installer. No discovery operation grants write authority.
CLIENT_RELEASE = "v2.4.0"
CHART_FILES = (
    "metrics/receiver.py", "metrics/series.py", "metrics/sensor.py", "metrics/service.php",
    "metrics/view/index.html", "metrics/view/charts.js", "metrics/view/charts.css",
    "scripts/chart_local.py", "scripts/chart_history.py", "scripts/chart_service.py",
    "scripts/chart_probe.py", "scripts/chart_sensor.py", "scripts/operator_charts.py",
)
TOPICS = {
    # role, first check, manual, help command, full-source prerequisite
    "single": ("CONTROLLER_OWNER", "CONFIRM_REGISTRATION", "operations/status-and-logs", "status", False),
    "setup": ("HOST_ADMIN", "VERIFY_EMPTY_HOST", "setup", "setup", True),
    "connections": ("CONTROLLER_OWNER", "CHECK_CONNECTIONS", "mcp", "mcp", True),
    "deploy": ("APPLICATION_OWNER", "CHECK_DELIVERY_MODE", "mcp", "mcp", True),
    "nat-link": ("HOST_ADMIN", "CHECK_LINK_PINS", "nat-link", "nat-link", True),
    "mini": ("MINI_OWNER", "VERIFY_MEMBERSHIP", "mini", "mini", False),
    "existing": ("EXTERNAL_OPERATOR", "REFRESH_OWNER_REPORTS", "existing", "fleet", False),
    "nodes": ("PANEL_OWNER", "CHECK_SERVER_ROLES", "nodes", "nodes", True),
    "worker": ("CONTROLLER_OWNER", "VERIFY_WORKER_RECEIPT", "workers", "worker", True),
    "backup": ("BACKUP_OWNER", "VERIFY_EXACT_SNAPSHOT", "backups-restic", "backup", False),
    "charts": ("PANEL_OWNER", "CHECK_CHART_ROLES", "charts", "charts", True),
    "migrate": ("APPLICATION_OWNER", "CHECK_BOTH_WRITERS", "portable", "migrate", True),
    "maintenance": ("HOST_ADMIN", "REVIEW_HOST", "maintenance", "maintenance", True),
    "rebuild": ("RECOVERY_OWNER", "CHECK_ISOLATION", "rebuild", "rebuild", True),
    "delegation": ("PERMIT_OWNER", "CHECK_BOTH_RECORDS", "delegation", "autopilot maintenance", True),
    "advisor": ("APPLICATION_OWNER", "REFRESH_MEASUREMENTS", "advisor", "advisor", True),
}
LOCAL_ROLES = {
    "single": "single", "ingress": "mini", "prod": "mini", "standby": "mini", "worker": "worker",
    "external-edge": "existing", "external-origin": "existing",
}
GUIDES = dict(guide_version=1, guide="/etc/solo-vps/AGENTS.md", infrastructure="/etc/solo-vps/INFRA.md")


def orientation(code, *, ok=True, **data):
    return dict(schema="solo-vps.orientation.v1", release=CLIENT_RELEASE, request_ok=ok, exit_code=0 if ok else 2,
                reason_code=code, changes=0, authority="NONE", read_only=True, executable=False,
                requires_owner=True, live_probe=False, runtime="UNKNOWN", **data)


def topic(name, complete):
    role, check, manual, help_cmd, source = TOPICS[name]
    return dict(task=name, owner=role, check=check, full_source_required=source,
                manual="https://docs.solo-vps.smisla.net/" + manual + "/",
                help_argv=None if source and not complete else ["solo-vps", *help_cmd.split(), "--help"])


def local_topic(complete):
    # The existing inspector matches protected file contents byte for byte.
    # It never obtains a role or a command by parsing arbitrary guide text.
    from scripts import operator_notes
    result = operator_notes.inspect()
    role = result.get("role")
    if result["reason_code"] != "GUIDE_OK" or role not in LOCAL_ROLES:
        code = "GUIDE_MISSING" if result["reason_code"] == "GUIDE_MISSING" else "GUIDE_CONFLICT"
        return orientation(code, ok=False, check="PRESERVE_GUIDES", **GUIDES)
    return orientation("LOCAL_GUIDE", role=role, guide_release=result["guide_release"],
                       **GUIDES, **topic(LOCAL_ROLES[role], complete))


def brief_source(doc):
    from scripts.operator_queries import ACTIONS
    reason = doc["reason_code"]
    valid = reason == "OK"
    Receipt.check(isinstance(reason, str) and reason in ACTIONS
                  and reason not in {"NO_REPORT", "HISTORY", "PLAN_REQUIRED", "PLAN_BLOCKED"})
    # Recreate the response only from a known enum. Never trust supplied argv.
    translated = agent_brief(diagnosis(response("next", reason, ok=valid)))
    Receipt.check(doc == translated and doc["audit_checked"] is False and doc["executable"] is False
                  and doc["requires_owner"] is (not valid))
    return dict(task="single", code=reason, check=translated["next_action"] if not valid else "RECHECK_CURRENT_HOST")


def status_source(doc):
    """Project an owner's saved status --json without importing tools or running an observation."""
    import re
    from scripts import operator_observation as obs
    from datetime import datetime
    from scripts.operator_journal import PHASES
    from scripts.operator_release import TAG_PATTERN
    from scripts.operator_update import operation_blocker

    reason = doc["reason_code"]
    ok = reason == "OK"
    expected = dict(response("status", reason, ok=ok), node_guide=GUIDES)
    check = "RECHECK_CURRENT_HOST" if ok else expected["next_action"]
    result = dict(task="single", code=reason, check=check)
    Receipt.check(all(doc[k] == value for k, value in expected.items())
                  and type(doc["node_guide"]["guide_version"]) is int)
    if set(doc) == set(expected):
        Receipt.check(reason in ("NOT_REGISTERED", "INSTALLATION_INVALID", "JOURNAL_INVALID", "REPORT_INVALID",
                                 "RELEASE_UNVERIFIED", "OBSERVATION_UNAVAILABLE", "CONTROLLER_IO"))
        return result

    extra = {"source", "observed_at", "freshness", "coolify", "traefik", "drift", "pending_phase",
             "pending_host", "reservation", "checks", "warnings"}
    stable = "channel" in doc
    if stable:
        extra.add("channel")
        Receipt.check(ok and doc["channel"] == "stable")
    src, panel, proxy = doc["source"], doc["coolify"], doc["traefik"]
    Receipt.check(set(doc) == set(expected) | extra and set(src) == {"tag", "commit", "verified"}
                  and TAG_PATTERN.fullmatch(src["tag"])
                  and re.fullmatch("[a-f0-9]{40}", src["commit"]) and type(src["verified"]) is bool
                  and set(panel) == {"expected", "managed", "observed", "health"}
                  and set(proxy) == {"expected", "observed", "state", "health"}
                  and panel["health"] in obs.HEALTH and proxy["health"] in obs.HEALTH and proxy["state"] in obs.STATES
                  and obs.VERSION_PATTERN.fullmatch(panel["expected"])
                  and all(v is None or obs.VERSION_PATTERN.fullmatch(v)
                          for v in (panel["managed"], panel["observed"], proxy["expected"], proxy["observed"])))
    checks, phase = doc["checks"], doc["pending_phase"]

    def members(values, allowed):
        return type(values) is list and all(v in allowed for v in values) and len(values) == len(set(values))

    Receipt.check(set(checks) == {"passed", "failed", "skipped"}
                  and all(members(v, obs.CHECKS) for v in checks.values())
                  and (phase is None or phase in PHASES) and doc["reservation"] in obs.TARGET_OPERATION_STATES
                  and members(doc["drift"], {"coolify", "traefik", "sentinel"})
                  and (doc["pending_host"] is None or members(doc["pending_host"], obs.PENDING))
                  and type(doc["warnings"]) is list and all(v in obs.SAFE_WARNING_MESSAGES for v in doc["warnings"]))
    known = doc["freshness"] in ("FRESH", "STALE")
    if known:
        Receipt.check(panel["observed"] is not None and obs.TIMESTAMP_PATTERN.fullmatch(doc["observed_at"]))
        datetime.strptime(doc["observed_at"], "%Y-%m-%dT%H:%M:%SZ")
    else:
        Receipt.check(doc["freshness"] == "UNKNOWN" and doc["observed_at"] is None and panel["observed"] is None)
    blocker = operation_blocker(phase is not None, dict(runtime=dict(observation="OBSERVED" if known else "UNKNOWN"),
                                checks=checks, target_operation=dict(state=doc["reservation"]),
                                pending=doc["pending_host"]))
    if blocker:
        Receipt.check(reason == blocker)
    elif not known:
        Receipt.check(reason == "OBSERVATION_UNAVAILABLE")
    elif doc["freshness"] == "STALE":
        Receipt.check(reason == "STALE_OBSERVATION")
    elif not src["verified"]:
        Receipt.check(reason == "RELEASE_UNVERIFIED")
    elif doc["drift"]:
        Receipt.check(reason == "VERSION_DRIFT")
    elif ok:
        required = {"target_operation_guard", "coolify_container", "traefik_container", "managed_marker"}
        Receipt.check(not checks["failed"] and required <= set(checks["passed"])
                      and checks["skipped"] == ["audit"] and "audit" not in checks["passed"]
                      and panel["health"] == proxy["health"] == "healthy" and proxy["state"] == "running"
                      and panel["observed"] and panel["observed"] == panel["managed"] and proxy["observed"]
                      and proxy["expected"] and doc["pending_host"] == [])
        if stable:
            from scripts.operator_versions import OBSERVED_PROXIES
            # Only the visible versions can be checked in a saved status.
            Receipt.check(proxy["expected"] == "3.7.16" and proxy["observed"] in {"3.7.16", *OBSERVED_PROXIES})
            Receipt.check(panel["expected"] == "4.7.10" and re.fullmatch(r"4\.7\.[1-9][0-9]{1,5}", panel["observed"])
                          and int(panel["observed"][4:]) > 10)
        else:
            Receipt.check(panel["expected"] == panel["observed"] and proxy["expected"] == proxy["observed"])
    else:
        Receipt.check(reason == "CHECKS_INCOMPLETE")
    return result



def observer_source(doc):
    import re
    from scripts import fleet_evidence as policy
    required = {"schema", "request_ok", "reason_code", "exit_code", "source", "age_seconds", "versions", "owners",
                "projects", "applications", "routes", "backup_total", "backup_checks", "gaps", "plan_id", "registered",
                "next_action", "authority", "live_probe", "snapshot_only"}
    reason = doc["reason_code"]
    simulated = doc["source"] == "SIMULATED"
    if doc["registered"] is True:
        required.add("registration_plan")
        Receipt.check(Receipt.token(doc["registration_plan"]))
    Receipt.check(set(doc) == required and (doc["registered"] is True or
                  (simulated and doc["registered"] is False)) and doc["source"] in ("SIMULATED", "REPORTED")
                  and doc["snapshot_only"] is True and doc["live_probe"] is False and doc["authority"] == "NONE"
                  and Receipt.token(doc["plan_id"]) and doc["owners"] == policy.OWNERS
                  and isinstance(doc["versions"], dict) and set(doc["versions"]) == set(policy.VERSIONS)
                  and isinstance(doc["routes"], dict) and set(doc["routes"]) == set(policy.ROUTES)
                  and isinstance(doc["age_seconds"], dict) and set(doc["age_seconds"]) == set(policy.GROUPS)
                  and all(type(age) is int for age in doc["age_seconds"].values())
                  and all(type(n) is int and n >= 0 for n in (*doc["routes"].values(), doc["backup_total"],
                          doc["backup_checks"], doc["projects"], doc["applications"]))
                  and doc["backup_checks"] <= doc["backup_total"] == len(policy.COPY_CLASSES)
                  and isinstance(doc["gaps"], list) and all(isinstance(s, str) for s in doc["gaps"]))
    Receipt.check(1 <= doc["projects"] <= 10000 and 1 <= doc["applications"] <= 100000
                  and all(count <= 2048 for count in doc["routes"].values())
                  and all(re.fullmatch(r"(?:[0-9]{1,5}\.){2}[0-9]{1,5}|UNKNOWN", v)
                          for v in doc["versions"].values()))
    if doc["request_ok"]:
        panel = doc["versions"]["coolify"]
        Receipt.check("UNKNOWN" not in doc["versions"].values() and re.fullmatch(r"4\.7\.[0-9]{2,5}", panel)
                      and int(panel[4:]) > 11)
        Receipt.check(reason == ("SIMULATED" if simulated else "OBSERVED") and not doc["gaps"]
                      and doc["routes"]["panel"] == 1 and doc["routes"]["passthrough"] > 0
                      and doc["backup_checks"] == doc["backup_total"]
                      and all(0 <= age <= policy.MAX_AGE for age in doc["age_seconds"].values())
                      and doc["next_action"] == ("NONE" if doc["registered"] else "REVIEW_LOCAL_REGISTRATION"))
    else:
        Receipt.check(reason in ("BASELINE_DRIFT", "STALE", "INCOMPLETE", "DRIFT") and doc["gaps"]
                      and doc["next_action"] == "REFRESH_EVIDENCE")
    return dict(task="existing", code=reason, check="REVIEW_SAMPLE" if simulated else "REFRESH_OWNER_REPORTS",
                simulated=simulated)


def advisor_source(doc):
    import re
    keys = {"reason_code", "schema", "exit_code", "request_ok", "authority", "changes", "live_probe", "snapshot_only",
            "source", "currency", "fixed_monthly", "budget", "decision_id", "expires", "current", "recommended",
            "measured", "compared", "possible_saving", "issues", "shortlist", "nodes"}
    simulated = doc["source"] == "SIMULATED"
    reason = doc["reason_code"]
    if simulated:
        Receipt.check(reason == "SIMULATED")
        keys.add("outcome")
        reason = doc["outcome"]
    Receipt.check(set(doc) == keys and doc["authority"] == "NONE" and doc["snapshot_only"] is True
                  and type(doc["changes"]) is int and doc["changes"] == 0 and doc["live_probe"] is False
                  and doc["source"] in ("COOLIFY", "OWNER", "SIMULATED") and Receipt.token(doc["decision_id"])
                  and type(doc["expires"]) is int and doc["expires"] > 0
                  and all(type(doc[key]) is list for key in ("nodes", "shortlist", "issues"))
                  and type(doc["compared"]) is type(doc["measured"]) is int
                  and 0 <= doc["measured"] <= doc["compared"] <= len(doc["nodes"]) <= 128)
    def bounded(value, maximum, minimum=0):
        return type(value) is int and minimum <= value <= maximum

    fixed = doc["fixed_monthly"]
    saving = doc["possible_saving"]
    Receipt.check(re.fullmatch("[A-Z]{3}", doc["currency"]) and bounded(doc["budget"], 10**12)
                  and ((not doc["request_ok"] and fixed is None) or bounded(fixed, 128 * 10**12))
                  and (saving is None or bounded(saving, doc["budget"])))
    roles, options = {}, set()
    observed = 0
    for node in doc["nodes"]:
        name, role = node["name"], node["role"]
        Receipt.check(re.fullmatch("[a-z][a-z0-9-]{0,31}", name) and name not in roles
                      and role in ("ingress", "planned", "controller", "worker")
                      and type(node["eligible"]) is bool and isinstance(node["reasons"], list)
                      and node["eligible"] != bool(node["reasons"]))
        roles[name] = role
        Receipt.check(re.fullmatch("[a-z][a-z0-9-]{0,31}", node["cluster"]))
        if role in ("controller", "worker") and "remaining" in node:
            observed += 1
        if node["eligible"]:
            space = node["remaining"]
            Receipt.check(role in ("controller", "worker") and set(node) == {
                "cluster", "name", "role", "eligible", "reasons", "monthly", "transfer",
                "attempts", "errors", "p95_ms", "remaining", "slack_bps"})
            Receipt.check(bounded(node["attempts"], 1000, 20) and bounded(node["errors"], 0)
                          and bounded(node["p95_ms"], 120000, 1) and bounded(node["slack_bps"], 10000)
                          and bounded(node["monthly"], doc["budget"]) and bounded(node["transfer"], node["monthly"])
                          and node["monthly"] == fixed + node["transfer"] and isinstance(space, dict)
                          and set(space) == {"cpu_m", "ram_mib", "disk_mib"}
                          and all(bounded(value, 1 << 44) for value in space.values()))
            options.add(name)
    choice, current = doc["recommended"], doc["current"]
    Receipt.check(observed == doc["measured"] and doc["compared"] == sum(t in ("worker", "controller") for t in roles.values())
                  and list(roles.values()).count("controller") == 1
                  and (current is None or roles[current] in ("controller", "worker"))
                  and set(doc["shortlist"]) == options and len(doc["shortlist"]) == len(options))
    if doc["request_ok"]:
        Receipt.check(not doc["issues"])
        expected = ("NO_FIT" if not options else "STAY" if choice == current else
                    "REVIEW_PLACEMENT" if current is None else "REVIEW_MOVE")
        Receipt.check(reason == expected and (choice in options if options else choice is None))
    else:
        Receipt.check(reason == "REVIEW_EVIDENCE" and doc["issues"] and choice is None)
    return dict(task="advisor", code=doc["reason_code"], check="REVIEW_SAMPLE" if simulated else "REFRESH_MEASUREMENTS",
                simulated=simulated)



def nodes_source(doc):
    """Count role declarations without returning a name, identifier or command."""
    import re
    reason = doc["reason_code"]
    if not doc["request_ok"] and reason != "RECEIPT_PENDING":
        Receipt.check(set(doc) == {"schema", "reason_code", "request_ok", "exit_code"})
        if reason in ("OUTCOME_UNKNOWN", "JOURNAL_MISSING", "JOURNAL_INVALID", "REVIEW_PENDING"):
            check = "REVIEW_PENDING_REGISTRATION"
        elif reason in ("PANEL_UNAVAILABLE", "PANEL_REFUSED", "PANEL_TIMEOUT", "OPERATION_ACTIVE"):
            check = "REVIEW_PANEL_AND_WRITERS"
        elif reason in ("MEMBERSHIP_DRIFT", "SERVER_DRIFT", "PANEL_CHANGED", "UNMANAGED_SERVERS",
                        "UNOWNED_SERVER", "WORKER_HOST_CHANGED", "CONTROLLER_HOST_CHANGED"):
            check = "REVIEW_MEMBERSHIP"
        else:
            raise ValueError("unknown node response")
        return dict(task="nodes", code=reason, check=check, simulated=None, inventory=None)
    declared = reason == "DECLARED"
    simulated = reason == "SIMULATED"
    live = reason in ("OBSERVED", "RECEIPT_PENDING")
    required = {"schema", "reason_code", "request_ok", "exit_code", "live_probe", "nodes"}
    if declared:
        required.add("pending")
        Receipt.check(type(doc["pending"]) is bool)
    Receipt.check((live or simulated or declared) and set(doc) == required and doc["live_probe"] is live
                  and doc["request_ok"] is (reason != "RECEIPT_PENDING")
                  and isinstance(doc["nodes"], list) and 1 <= len(doc["nodes"]) <= 128)
    counts = dict(controller=0, worker=0, ingress=0, planned=0)
    names, groups = set(), set()
    registered = waiting = unavailable = 0
    for row in doc["nodes"]:
        name, group, role, panel = (row[k] for k in ("name", "cluster", "role", "panel"))
        Receipt.check(role in counts and name not in names and
                      all(re.fullmatch("[a-z][a-z0-9-]{0,31}", s) for s in (name, group)))
        fields = {"name", "cluster", "role", "panel"}
        if role in ("ingress", "planned"):
            Receipt.check(panel == ("INVENTORY_ONLY" if role == "ingress" else "NOT_PROVISIONED"))
        elif not live:
            Receipt.check(panel == "UNCHECKED")
        elif role != "worker" or panel != "ABSENT":
            Receipt.check(panel == "CONTROLLER" if role == "controller" else
                          panel in ("REGISTERED", "RECEIPT_PENDING"))
            fields.update(("usable", "reachable"))
            Receipt.check(type(row["usable"]) is type(row["reachable"]) is bool)
            registered += panel == "REGISTERED"
            waiting += panel == "RECEIPT_PENDING"
            unavailable += not (row["usable"] and row["reachable"])
        Receipt.check(set(row) == fields)
        names.add(name)
        groups.add(group)
        counts[role] += 1
    Receipt.check(counts["controller"] == 1 and waiting == int(reason == "RECEIPT_PENDING"))
    pending = doc.get("pending") if not live else bool(waiting)
    Receipt.check(not pending or counts["worker"] > 0)
    absent = counts["worker"] - registered - waiting if live else None
    summary = dict(groups=len(groups), registered_workers=registered if live else None,
                   panel_unavailable=unavailable if live else None, absent_workers=absent, pending=pending, **counts)
    if simulated:
        check = "REVIEW_SAMPLE"
    elif pending:
        check = "REVIEW_PENDING_REGISTRATION"
    elif unavailable:
        check = "REVIEW_UNAVAILABLE_SERVERS"
    elif absent:
        check = "CHECK_WORKER_REGISTRATION"
    else:
        check = "CHECK_SERVER_ROLES"
    return dict(task="nodes", code=reason, simulated=True if simulated else None, check=check, inventory=summary)


def worker_source(doc):
    """A host receipt can never confirm enrollment, application state or backups."""
    import re
    reason = doc["reason_code"]
    fields = {"schema", "reason_code", "request_ok", "exit_code"}
    if set(doc) == fields:
        Receipt.check(not doc["request_ok"] and reason in (
            "PLAN_CHANGED", "UNVERIFIED_WORKER", "OPERATION_ACTIVE", "OPERATION_CONFLICT",
            "PROFILE_CHANGED", "INVALID_RECEIPT", "MEMBERSHIP_DRIFT",
            "LISTENER_DRIFT", "ADMIN_DRIFT", "SERVICE_DRIFT", "GUIDE_CONFLICT", "PINNED_ACCESS_FAILED",
            "FILTER_DRIFT", "CONFIG_DRIFT", "SSH_DRIFT", "HOST_IDENTITY", "WORKER_HOST_CHANGED", "PROBE_FAILED",
            "DEPLOY_KEY_PRESENT", "DEPLOY_SESSION_ACTIVE", "EXISTING_FILTER", "EXTRA_LISTENER", "FOREIGN_INTERFACE",
            "INVALID_SSH_KEY", "KEY_PERMISSIONS", "ADMIN_KEY", "DOCKER_VERSION", "WORKER_BUSY", "UNSUPPORTED_HOST",
            "UNSUPPORTED_SSH", "ACCESS_PORT", "PRIVATE_NIC_REQUIRED", "PRIVATE_LINK_REQUIRED"))
        return dict(task="worker", code=reason, check="VERIFY_WORKER_RECEIPT", simulated=None, worker=None)

    phase, pending = doc["phase"], doc["pending"]
    fields.update({"phase", "pending", "node", "cluster", "live_probe"}, GUIDES)
    Receipt.check(all(re.fullmatch("[a-z][a-z0-9-]{0,31}", doc[k]) for k in ("node", "cluster"))
                  and doc["live_probe"] is True and type(doc["guide_version"]) is int
                  and all(doc[k] == value for k, value in GUIDES.items()))
    summary = dict(phase=phase, pending=pending, panel_registration="UNKNOWN", backup="UNKNOWN")
    if pending is not None:
        # No post-stage verification is implied. Never translate restart_needed into a reboot command.
        eligible = {"FRESH": ("prepare",), "PREPARED": ("secure",), "READY": ("pause", "retire"),
                    "PAUSED": ("unpause", "retire")}
        fields.add("restart_needed")
        Receipt.check(not doc["request_ok"] and reason == "OPERATION_PENDING"
                      and pending in eligible[phase] and type(doc["restart_needed"]) is bool)
        check = "REVIEW_WORKER_OPERATION"
    else:
        fields.add("changes")
        Receipt.check(doc["request_ok"] and reason == phase and type(doc["changes"]) is int and doc["changes"] == 0)
        check = "VERIFY_WORKER_RECEIPT"
        if phase not in ("FRESH", "PREPARED"):
            access = {"READY": "PRIVATE_LISTENER", "PAUSED": "PAUSED", "RETIRED": "REVOKED"}[phase]
            fields.update(("panel_registration", "panel_access", "docker", "compose", "backup", "containers",
                           "reboot_required", "pointer_warning"))
            Receipt.check(doc["panel_access"] == access and doc["backup"] == doc["panel_registration"] == "UNKNOWN"
                          and all(re.fullmatch(r"[v0-9][a-zA-Z0-9.+~-]{0,63}", doc[k]) for k in ("docker", "compose"))
                          and type(doc["containers"]) is int and doc["containers"] >= 0
                          and (phase != "RETIRED" or doc["containers"] == 0)
                          and type(doc["reboot_required"]) is type(doc["pointer_warning"]) is bool)
            summary.update(pointer_warning=doc["pointer_warning"], reboot_required=doc["reboot_required"])
            check = {"READY": "CHECK_WORKER_REGISTRATION", "PAUSED": "VERIFY_PAUSED_ACCESS",
                     "RETIRED": "VERIFY_REVOKED_ACCESS"}[phase]
    Receipt.check(set(doc) == fields)
    return dict(task="worker", code=reason, check=check, simulated=None, worker=summary)


def mini_source(doc):
    """Interpret read-only progress without passing on an operation, next step or permit."""
    from scripts.mini_model import STEPS
    reason = doc["reason_code"]
    fields = {"schema", "reason_code", "request_ok", "exit_code", "read_only", "node_guide", "next_action"}
    Receipt.check(doc["read_only"] is True and doc["node_guide"] == GUIDES
                  and type(doc["node_guide"]["guide_version"]) is int)
    failures = {
        "CHECK_INPUT_OR_CONNECTION", "PLAN_DRIFT", "PEER_MISMATCH", "MEMBERSHIP_CONFLICT", "ORPHAN_MEMBER",
        "JOURNAL_INVALID", "CERT_NOT_LOADED", "EXTRA_LISTENER", "INGRESS_CERT", "NODE_TIMEOUT", "NODE_UNAVAILABLE",
        "TARGET_UNAVAILABLE", "ADMIN_PATH", "PROCESS_DRIFT", "CONFIG_DRIFT", "UNIT_DRIFT", "FIREWALL_DRIFT",
        "ORIGIN_EXPOSED", "AUTHORITY_EXPOSED", "PANEL_EXPOSED", "MARKER_MISMATCH", "TRANSPORT", "PROFILE_INVALID",
        "PROBE_FAILED", "UNSUPPORTED_OS", "NODE_IDENTITY", "SSH_POLICY", "HOST_POLICY", "GUIDED_REQUIRED",
        "PLATFORM_HEALTH", "PLATFORM_VERSION", "INGRESS_BASE", "ORIGIN_TRUST", "SHARED_TLS_KEY", "FILE_CONFLICT",
        "DEPENDENCY_DRIFT", "GUIDE_CONFLICT", "GUARD_CONFLICT", "PORT_BUSY", "UNQUALIFIED_IPV6", "ACCESS_PORT",
        "SCOPE_REQUIRED", "BAD_REPLY", "PRIVATE_PATH", "PRIVATE_PARENT", "PRIVATE_FILE",
    }
    if set(doc) == fields:
        Receipt.check(not doc["request_ok"] and doc["next_action"] == "REVIEW" and reason in failures)
        return dict(task="mini", code=reason, check="RECHECK_BOTH_MEMBERS", simulated=None, mini=None)
    fields.update(("completed", "total"))
    done = doc["completed"]
    Receipt.check(type(done) is type(doc["total"]) is int and 0 <= done <= doc["total"] == len(STEPS))
    partial = doc.get("coverage") == "PROD_ONLY"
    pointers = "warnings" in doc
    if partial:
        fields.update(("coverage", "operation"))
        Receipt.check(not doc["request_ok"] and 0 < done < len(STEPS) and Receipt.token(doc["operation"])
                      and reason in failures
                      and doc["next_action"] == "RESTORE_PEER_AND_RECHECK")
        check = "RECHECK_BOTH_MEMBERS"
    else:
        fields.update(("profile", "plan_id", "changes", "generation"))
        Receipt.check(doc["profile"] == "mini" and Receipt.token(doc["plan_id"]) and doc["generation"] == 1
                      and type(doc["generation"]) is type(doc["changes"]) is int
                      and doc["changes"] == len(STEPS) - done and doc["request_ok"] is (done == len(STEPS))
                      and doc["next_action"] == (STEPS[done] if done < len(STEPS) else "NONE"))
        if pointers:
            fields.update(("warnings", "preserved_home_on"))
            Receipt.check(doc["warnings"] == ["POINTER_CONFLICT"] and doc["preserved_home_on"] in (
                ["prod"], ["ingress"], ["prod", "ingress"]))
        if done == len(STEPS):
            fields.update(("last_operation", "membership", "coverage"))
            Receipt.check(reason == "OK" and doc["coverage"] == "RECHECK"
                          and Receipt.token(doc["last_operation"]) and Receipt.token(doc["membership"]))
            check = "VERIFY_MEMBERSHIP"
        elif done == 0:
            fields.add("steps")
            Receipt.check(reason == "NOT_ACTIVE" and doc["steps"] == list(STEPS))
            check = "VERIFY_MEMBERSHIP"
        else:
            fields.add("operation")
            Receipt.check(reason in ("RESUME_REQUIRED", "REAPPROVE_CERT") and Receipt.token(doc["operation"]))
            check = "REVIEW_MINI_OPERATION"
    Receipt.check(set(doc) == fields)
    state = dict(completed=done, total=len(STEPS), prod_only=partial, pointer_warning=None if partial else pointers)
    return dict(task="mini", code=reason, check=check, simulated=None, mini=state)



def charts_source(receipt):
    """Accept only the four read-only live responses. No plans, credentials or stored snapshots."""
    import re
    doc, code = receipt.doc, receipt.reason
    receipt.check(code in ("LOCAL_CHARTS", "SENDING", "RECEIVING", "CHARTS_VERIFIED"))
    receipt.check(doc["offsite"] == "UNCHECKED")
    if code == "LOCAL_CHARTS":
        receipt.shape("first second matched archive_pairs step_seconds history_days offsite", failed=False)
        receipt.check(all(type(doc[k]) is int for k in ("first", "second", "matched", "archive_pairs",
                                                         "step_seconds", "history_days"))
                      and 3 <= doc["first"] <= 512 and 3 <= doc["second"] <= 512
                      and doc["second"] == doc["matched"] <= doc["archive_pairs"] <= 650000
                      and doc["step_seconds"] == 10 and doc["history_days"] == 7)
    else:
        receipt.check(re.fullmatch("[a-z][a-z0-9-]{0,30}[a-z0-9]", doc["node"])
                      and type(doc["latest_ms"]) is int and 10**12 <= doc["latest_ms"] < 10**13)
        if code == "CHARTS_VERIFIED":
            receipt.shape("node latest_ms first second offsite", failed=False)
            receipt.check(all(type(doc[k]) is int and 3 <= doc[k] <= 65000 for k in ("first", "second")))
        else:
            key = "inbound_ports" if code == "SENDING" else "starred"
            receipt.shape("node latest_ms recent offsite plan_id " + key, failed=False)
            receipt.check(receipt.token(doc["plan_id"]) and type(doc["recent"]) is int
                          and 3 <= doc["recent"] <= 65000)
            receipt.check((type(doc[key]) is int and doc[key] == 0) if code == "SENDING" else doc[key] is True)
    return dict(task="charts", code=code, check="VERIFY_CHART_BACKUP")


def snapshot_topic(stream, complete):
    # Interpret an envelope. This is not an audit of the data inside that
    # envelope. Do not reflect free text, filenames, command lines or identifiers.
    try:
        doc = one_document(stream)
        envelope = Receipt(doc)
        schema = doc["schema"]
        if schema == "solo-vps.agent.v1":
            view = brief_source(doc)
        elif schema == "solo-vps.status.v1":
            view = status_source(doc)
        elif schema == "solo-vps.worker.v1":
            view = worker_source(doc)
        elif schema == "solo-vps.mini.v1":
            view = mini_source(doc)
        elif schema == "solo-vps.nodes.v1":
            view = nodes_source(doc)
        elif schema == "solo-vps.fleet.v1":
            view = observer_source(doc)
        elif schema == "solo-vps.advisor.v1":
            view = advisor_source(doc)
        elif schema == "solo-vps.charts.v1":
            view = charts_source(envelope)
        else:
            decoded = envelope.decode()
            name = {"MAINTENANCE": "maintenance", "DELEGATION": "delegation",
                    "REBUILD": "rebuild", "MIGRATION": "migrate"}[decoded["source"]]
            view = dict(task=name, code=envelope.reason, check=decoded["next_action"])
            if name == "migrate":
                view.update(simulated=decoded["lab"], direction=decoded["direction"])
        hint = topic(view["task"], complete)
        hint["check"] = view["check"]
        for key in ("inventory", "worker", "mini"):
            if key in view:
                hint[key] = view[key]
        if "direction" in view:
            hint.update(direction=view["direction"], return_authorized=False)
        return orientation("SNAPSHOT_ONLY", source_reason=view["code"], source_request_ok=doc["request_ok"],
                           snapshot_only=True, simulated=view.get("simulated"),
                           freshness="UNKNOWN", **hint)
    except (ValueError, KeyError, OSError, TypeError, RecursionError, OverflowError, ImportError):
        return orientation("CHECK_RECEIPT", ok=False, check="REVIEW_ORIGINAL", snapshot_only=True)


def orient(root, args, stream):
    from scripts.operator_bootstrap import BUNDLE, STABLE_FILES, MINI_FILES, EXISTING_FILES
    try:
        required = (*BUNDLE, *STABLE_FILES, *MINI_FILES, *EXISTING_FILES)
        if not all((root / name).is_file() for name in required):
            return orientation("INCOMPLETE_CONTROLLER", ok=False, check="VERIFY_INSTALLATION")
        # Check the distribution layout only. Presence is never a successful
        # preflight, a verified source pin or permission to use this code.
        full = all((root / name).is_file() for name in (
            "scripts/operator_nodes.py", "scripts/operator_worker.py", "scripts/operator_maintenance.py",
            "scripts/operator_delegation.py", "scripts/operator_advisor.py", "scripts/operator_rebuild.py",
            "templates/portable/runner.py", "ansible/playbooks/worker.yml", "scripts/worker_target.py",
            "scripts/maintenance_arguments.py", *CHART_FILES, "scripts/nat_link.py",
            "scripts/operator_mcp.py", "scripts/mcp_panel.py", "scripts/mcp_store.py",
            "scripts/mcp_tools.py", "scripts/mcp_host.py", "scripts/mcp_providers.py", "scripts/regional.py", "scripts/regional_handoff.py",
        ))
        if args.here:
            return local_topic(full)
        if args.task:
            return orientation("TASK_GUIDE", **topic(args.task, full))
        if args.result:
            return snapshot_topic(stream, full)
        return orientation("OFFLINE", layout="SOURCE" if full else "COMPACT_OR_PARTIAL",
                           check="READ_LOCAL_GUIDES", tasks=list(TOPICS),
                           full_source_tasks=[name for name in TOPICS if TOPICS[name][-1]],
                           manual="https://docs.solo-vps.smisla.net/orientation/", **GUIDES)
    except (ImportError, OSError, KeyError, ValueError):
        return orientation("CHECK_CONTROLLER", ok=False, check="VERIFY_INSTALLATION")
