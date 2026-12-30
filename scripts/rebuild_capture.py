"""Take a consistent cold generation, then return authority to the original services."""
import os
import time

from scripts import rebuild_compose as compose
from scripts import portable_database as pg, portable_model, rebuild_model as m, rebuild_panel as panel
from scripts import rebuild_journal as ledger, rebuild_sensor as sensor, stable_host as host
from scripts.existing_common import Stop, digest, encode, read, require, save


def scope(live, rows):
    records, uuid = panel.database(rows)
    current = dict(records=records, key=uuid, database=panel.control.LocalDatabase().identity)
    if live:
        platform = panel.images()
        current.update(platform=platform, panel=panel.container(), pins=digest(panel.control.pinned(platform)))
    return current


def app(row, original):
    service = panel.service(row, "source")
    require(service.deployment == original["deployment"] and service.runtime == original["runtime"]
            and service.command == original["command"] and service.row["generation"] == original["ticket"]["generation"],
            "SOURCE_CHANGED")
    return service


def preview(book, spec):
    require(book.phase in (None, "CAPTURED", "CANCELLED") and not book.current, "BUSY")
    inventory = m.owner(spec)
    rows = inventory["services"]
    require(os.access("/usr/bin/age", os.X_OK), "AGE_REQUIRED")
    previous = sensor.instance()
    raw = host.inspect(book.session, None)
    require(raw["version"] == m.VERSION, "PLATFORM")
    env = panel.instance.parse_env(host.ENV)
    require(env.get("APP_KEY") and not env.get("APP_PREVIOUS_KEYS"), "KEY_HISTORY_UNSUPPORTED")
    panel.inventory(rows, present={r["slot"] for r in rows})
    panel.owner_access()
    target = scope(True, rows)
    sensor.match(raw["components"], target["platform"])
    require(panel.control.database("SELECT pg_database_size(current_database()) <= 268435456") == "t",
            "CONTROL_DATABASE_SIZE")
    access = panel.credentials(target["key"])
    panel.ssh_access(target["key"], access["key"])
    target["credentials"] = m.fingerprint(access)
    states, configs = {}, {}
    for row in rows:
        panel.service_action(row)
        state = panel.service(row, "source").inspect_state()
        require(state["ticket"]["phase"] in portable_model.OPEN and not state["empty"], "SOURCE_NOT_READY")
        configs[row["slot"]] = compose.witness(row, running=True)
        require(configs[row["slot"]]["command"] == state["command"], "SERVICE_COMMAND")
        states[row["slot"]] = state
    require(previous == sensor.instance(), "CHECK_SENSOR")
    return dict(book.common("capture"), inventory=inventory, observed=target, apps=states, configs=configs,
                environment=raw["environment"])


def check_panel(plan, *, running):
    rows = plan["inventory"]["services"]
    panel.inventory(rows, present={r["slot"] for r in rows})
    current = scope(running, rows)
    current["credentials"] = m.fingerprint(panel.credentials(current["key"]))
    if running:
        require({r["slot"]: compose.witness(r, running=True) for r in rows} == plan["configs"], "SERVICE_CHANGED")
    require(all(value == plan["observed"][k] for k, value in current.items())
            and digest(host.ENV.read_bytes()) == plan["environment"], "SOURCE_CHANGED")
    identity = host.docker("container", "inspect", "-f", "{{.Id}}", "coolify")
    require(identity == plan["observed"]["panel"], "SOURCE_CHANGED")


def freeze(book, plan):
    for row in plan["inventory"]["services"]:
        old = plan["apps"][row["slot"]]
        service = app(row, old)
        seen = service.inspect_state()
        if seen["ticket"]["phase"] in portable_model.OPEN:
            require(seen == old, "SERVICE_CHANGED")
            service.act(dict(action="close", operation=book.key, expected=old))
        require(service.row["operation"] == book.key, "MOVE_PENDING")
        if service.row["phase"] == "CLOSING":
            service.freeze(book.key)
        require(service.inspect_state()["ticket"]["phase"] == "FROZEN", "WRITER_PRESENT")
    book.advance("FROZEN")


def panel_power(plan, *, up):
    panel_id = plan["observed"]["panel"]
    require(host.docker("inspect", "-f", "{{.Id}}", "coolify") == panel_id, "SOURCE_CHANGED")
    status = host.docker("inspect", "-f", "{{.State.Status}}", panel_id)
    require(status in ("running", "exited"), "PANEL_STATE")
    if (status == "running") != up:
        require(host.docker("start" if up else "stop", panel_id, timeout=120) == panel_id, "PANEL_STATE")
    if up:
        panel.wait(panel.container, "PANEL_UNHEALTHY")
    else:
        require(host.docker("inspect", "-f", "{{.State.Status}}", panel_id) == "exited", "PANEL_STILL_RUNNING")


def suspended(plan):
    check_panel(plan, running=False)
    ref = plan["observed"]["panel"]
    require(host.docker("inspect", "-f", "{{.State.Status}}", ref) == "exited", "PANEL_STILL_RUNNING")
    require(panel.control.database(panel.instance.QUIET) == "t", "CONTROL_DATABASE_BUSY")


def generation(book, plan):
    suspended(plan)
    target = plan["observed"]
    services, proofs = {}, {}
    captured = int(time.time())
    control = panel.control_copy(target["records"], target["key"], target["database"])
    suspended(plan)
    total = 0
    for row in plan["inventory"]["services"]:
        name = row["slot"]
        service = app(row, plan["apps"][name])
        require(service.row["operation"] == book.key and service.row["phase"] == "FROZEN", "WRITER_PRESENT")
        data = service.export()
        raw = m.binary(data["dump"], m.APP_LIMIT)
        total += len(raw) + data["size"]
        require(total <= m.APP_LIMIT, "GENERATION_LIMIT")
        proofs[name] = dict(proof=data["proof"], command=service.command, dump=digest(raw),
                             config=plan["configs"][name]["config"])
        services[name] = data
    suspended(plan)
    for row in plan["inventory"]["services"]:
        service = app(row, plan["apps"][row["slot"]])
        require(service.inspect_state()["ticket"]["phase"] == "FROZEN", "WRITER_PRESENT")
    schema = m.TYPED_GENERATION if "system" in book.identity else m.GENERATION
    info = dict(schema=schema, operation=book.key, captured=captured, source=book.identity,
                inventory=plan["inventory"], platform=target["platform"], panel=m.fingerprint(control), data=proofs)
    payload = encode(dict(info=info, panel=control, services=services))
    m.validate(payload)
    encrypted = pg.run("/usr/bin/age", "-r", plan["inventory"]["recipient"],
                       data=payload, limit=m.LIMIT + (1 << 20), timeout=180, failure="AGE_FAILED")
    require(encrypted.startswith(b"age-encryption.org/v1\n"), "AGE_FAILED")
    return encrypted


def export(book, plan):
    out = ledger.HOME / (book.key + ".age")
    if book.phase == "SNAPSHOT":
        # An orphan ciphertext has no separate witnessed hash. Do not pair
        # it with a fresh dump or assume that it survived the interruption.
        require(not os.path.lexists(out), "REVIEW_UNCOMMITTED_EXPORT")
        data = generation(book, plan)
        book.checked()
        save(out, data)
        book.advance("STORED", sha256=digest(data))
    data = read(out, m.LIMIT + (1 << 20))
    require(digest(data) == book.log["detail"]["sha256"], "ARCHIVE_MISMATCH")
    return data


def reopen(book, plan, *, abort):
    panel_power(plan, up=True)
    check_panel(plan, running=True)
    for row in plan["inventory"]["services"]:
        initial = plan["apps"][row["slot"]]
        service = app(row, initial)
        seen = service.inspect_state(delay=40)
        if abort and seen == dict(initial, boot=seen["boot"]):
            continue
        require(service.row["operation"] == book.key, "OPERATION_MISMATCH")
        if service.row["phase"] in ("CLOSING", "FROZEN"):
            service.act(dict(action="cancel", expected=seen, operation=book.key))
        if service.row["phase"] == "RETURNING":
            service.open(book.key, False)
        require(service.inspect_state(delay=40)["ticket"]["phase"] == "RETURNED", "CHECK_ORIGINAL")
    check_panel(plan, running=True)
    panel.owner_access()
    panel.panel_tls(book.session["domain"])
    book.advance("CANCELLED" if abort else "CAPTURED")
    book.release_source()


def return_after_boot(book, request):
    """Never resume an old freeze after reboot. Permit only an observed return to the source."""
    writing = request["action"] == "return-source"
    require(book.log and book.log["plan"]["kind"] == "capture", "SOURCE_JOURNAL_REQUIRED")
    plan = book.log["plan"]
    boot = ledger.boot()
    require(plan["inventory"] == request["inventory"]
            and plan["code"] == ledger.code(), "CHECK_SOURCE_AFTER_REBOOT")
    if not book.current and book.phase in ("CAPTURED", "CANCELLED"):
        return dict(reason_code="NO_OP", changes=0, operation=book.key, phase=book.phase)
    check_panel(plan, running=False)
    witnesses = {}
    for row in plan["inventory"]["services"]:
        name = row["slot"]
        old = plan["apps"][name]
        service = app(row, old)
        seen = service.inspect_state(delay=35)
        require(seen == dict(old, boot=seen["boot"]) or (
            book.current and seen["ticket"]["operation"] == book.key
            and seen["ticket"]["phase"] in ("CLOSING", "FROZEN", "RETURNING", "RETURNED")), "OPERATION_MISMATCH")
        witnesses[name] = seen
    sealed = book.phase in ("STORED", "REOPENING", "CAPTURED")
    lost = False
    if sealed:
        try:
            export(book, plan)
        except (OSError, Stop):
            lost = True
    require(boot != plan["boot"] or lost or book.phase == "ABORTING", "CHECK_SOURCE_AFTER_REBOOT")
    state = host.docker("inspect", "-f", "{{.State.Status}}", plan["observed"]["panel"])
    approved = dict(action="return-source", boot=boot, status=book.phase, operation=book.key,
                    observations=witnesses, panel=state, stored=sealed, abandon=lost, claimed=bool(book.current))
    if not writing:
        return dict(reason_code="RETURN_SOURCE_PLAN", plan_id=m.fingerprint(approved),
                    operation=book.key, changes=1, phase=book.phase,
                    next_action="ABANDON_GENERATION" if lost else "RETURN_SOURCE")
    m.approve(approved, request["key"])
    ledger.require_unit(book.key)
    if not book.current:
        require(book.phase == "CLOSING", "CLAIM_LOST")
        book.begin(plan, return_boot=approved["boot"])
    book.checked()
    if book.phase in ("CAPTURED", "CANCELLED") and not lost:
        book.release_source()
    else:
        book.advance("REOPENING" if sealed and not lost else "ABORTING")
        reopen(book, plan, abort=not sealed or lost)
    return dict(reason_code="SOURCE_RETURNED", operation=book.key, changes=1, phase=book.phase)


def capture(book, request):
    key = request.get("key")
    abort = request["action"] == "cancel-capture"
    if request["action"] == "capture-plan":
        plan = preview(book, request["inventory"])
        return dict(reason_code="CAPTURE_PLAN", plan_id=m.fingerprint(plan),
                    services=len(plan["apps"]), stops_panel=True, changes=1)
    if not book.log or book.key != key:
        require(not abort, "PLAN_CHANGED")
        plan = preview(book, request["inventory"])
        m.approve(plan, key)
        book.begin(plan)
    plan = book.log["plan"]
    require(plan["kind"] == "capture" and plan["inventory"] == request["inventory"], "PLAN_CHANGED")
    ledger.require_unit(key)
    if book.phase in ("CAPTURED", "CANCELLED"):
        if book.current:
            book.release_source()
        require((book.phase == "CANCELLED") == abort, "ALREADY_FINISHED")
        if abort:
            return dict(reason_code="CANCELLED", changes=0)
        data = export(book, plan)
        return dict(reason_code="CAPTURED", changes=0, data=m.pack(data), sha256=digest(data))
    if not book.current and book.phase == "CLOSING":
        # No effects are allowed before a paired claim. Check that the
        # original host and all gate witnesses are still exactly the same.
        require(plan["boot"] == ledger.boot() and plan["code"] == ledger.code(), "PLAN_CHANGED")
        check_panel(plan, running=True)
        for row in plan["inventory"]["services"]:
            require(panel.service(row, "source").inspect_state() == plan["apps"][row["slot"]], "SOURCE_CHANGED")
        book.begin(plan)
    book.checked()
    require(plan["boot"] == ledger.boot(), "CHECK_SOURCE_AFTER_REBOOT")
    if abort:
        require(book.phase in ("CLOSING", "FROZEN", "SUSPENDING_PANEL", "SNAPSHOT", "ABORTING"),
                "FINISH_CAPTURE")
        book.advance("ABORTING")
        reopen(book, plan, abort=True)
        return dict(reason_code="CANCELLED", changes=1)
    require(book.phase != "ABORTING", "FINISH_CANCELLATION")
    if book.phase == "CLOSING":
        check_panel(plan, running=True)
        freeze(book, plan)
    if book.phase == "FROZEN":
        check_panel(plan, running=True)
        host.check_queue()
        book.advance("SUSPENDING_PANEL")
    if book.phase == "SUSPENDING_PANEL":
        panel_power(plan, up=False)
        book.advance("SNAPSHOT")
    data = export(book, plan)
    book.advance("REOPENING")
    reopen(book, plan, abort=False)
    return dict(reason_code="CAPTURED", data=m.pack(data), sha256=digest(data), changes=1)
