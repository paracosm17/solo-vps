"""Arm a fresh host, recheck on a distinct boot, and only then restore trusted bytes."""
import os
from types import SimpleNamespace

from scripts import rebuild_compose as compose
from scripts import portable_init as slots, rebuild_fence as fence, rebuild_journal as ledger
from scripts import rebuild_model as m, rebuild_panel as panel, rebuild_sensor as sensor, stable_host as host
from scripts.existing_common import decode, digest, require


SENSOR_PROFILE = "if (isDev() || coolifyRegistryUrl() !== 'docker.io') exit(5);"


def sensor_image(info):
    # Coolify starts the sensor by tag. Require this exact local resolution
    # before the import and again just before asking it to start the service.
    expected = info["platform"]["images"]["coolify-sentinel"]
    tag = "docker.io/coollabsio/sentinel:" + sensor.version(info["platform"])
    require(host.docker("image", "inspect", "-f", "{{.Id}}", tag) == expected, "SENTINEL_DRIFT")


def sensor_preflight(info):
    sensor_image(info)
    panel.php(SENSOR_PROFILE)


def running_sensor(info):
    ref, image, running = host.docker("inspect", "-f", "{{.Id}} {{.Image}} {{.State.Running}}",
                                      "coolify-sentinel").split()
    require(m.HEX.fullmatch(ref) and image == info["platform"]["images"]["coolify-sentinel"]
            and running == "true", "CHECK_SENSOR")
    return ref


def changed_sensor(book, info):
    previous = book.log["detail"].get("sensor_before")
    require(isinstance(previous, str) and m.HEX.fullmatch(previous), "CHECK_SENSOR")
    ref = running_sensor(info)
    require(ref != previous and panel.images() == info["platform"], "CHECK_SENSOR")
    return ref


def start_sensor(book, info):
    # A known rejection is safe to correct before recording a launch intent.
    # After that boundary, even a lost reply permits observation only.
    sensor_preflight(info)
    # The panel may already have recreated a stalled sensor on boot. Compare
    # with the instance immediately preceding this intent, not the empty host.
    before = running_sensor(info)
    book.advance("BINDING_SENSOR", sensor_before=before)
    require(running_sensor(info) == before, "CHECK_SENSOR")
    sensor_image(info)
    panel.php(SENSOR_PROFILE + "\n" + sensor.START[sensor.version(info["platform"])])


def empty(book, info):
    m.distinct(info["source"], book.identity)
    observed = running_sensor(info)
    panel.inventory([], present=set())
    empty_db, key = panel.database([], empty=True)
    require(not os.path.lexists(panel.instance.DEFAULT_TARGET_MARKER), "TARGET_MARKER_PRESENT")
    require(not os.path.lexists(host.PENDING), "OTHER_WRITER_OR_PROFILE")
    base = host.identify(book.session)
    require(base["version"] == m.VERSION and panel.images() == info["platform"], "IMAGE_DRIFT")
    require(host.private(host.MARKER, 0) == host.marker(book.session["admin"], m.VERSION), "MARKER_DRIFT")
    components = host.components(book.session, base)
    sensor.match(components, info["platform"])
    sensor_preflight(info)
    panel.container()
    panel.panel_tls(book.session["domain"])
    for item in info["inventory"]["services"]:
        for kind in ("image", "postgres"):
            require(host.docker("image", "inspect", "--format", "{{.Id}}", item[kind]) == item[kind],
                    "PRELOAD_IMAGES")
    local = panel.control.target(info["platform"])
    key_id = digest(key.encode())
    require(local["access"]["uuid"] == key_id, "LOCAL_KEY_MISMATCH")
    panel.ssh_access(key, local["access"]["public"])
    # Coolify can replace a stalled sensor during the required isolation
    # reboot. Pin the independently checked image and profile here. Bind the
    # live container ID separately at the actual launch boundary.
    result = dict(empty=empty_db, local=local, key=key_id, env=digest(host.ENV.read_bytes()),
                  panel=panel.container(), agent_image=components["agent_id"])
    require(observed == running_sensor(info), "CHECK_SENSOR")
    return result


def isolated(book):
    fence.verify()
    require(book.phase != "FENCING" and book.current, "ISOLATION_NOT_CONFIRMED")
    require(ledger.boot() != book.log["plan"]["boot"], "REBOOT_REQUIRED")


def isolation(book, request):
    info = m.validate_report(request["info"])
    m.distinct(info["source"], book.identity)
    archive = request["sha256"]
    require(m.HEX.fullmatch(archive), "ARCHIVE_MISMATCH")
    key = request.get("key")
    if book.log:
        require(book.log["plan"]["kind"] == "restore" and book.log["plan"]["archive"] == archive
                and book.log["plan"]["generation"] == m.fingerprint(info), "DIFFERENT_RECOVERY")
        plan = book.log["plan"]
        if book.phase != "FENCING":
            fence.verify()
            if key:
                m.approve(plan, key)
            return dict(reason_code="NO_OP", plan_id=book.key, changes=0, phase=book.phase)
    else:
        fence.clear()
        plan = dict(book.common("restore"), archive=archive, generation=m.fingerprint(info), target=empty(book, info))
    if request["action"] == "isolate-plan":
        require(not book.log, "CHECK_ISOLATION")
        return dict(reason_code="ISOLATE_PLAN", changes=1, plan_id=m.fingerprint(plan),
                    reboot_required=True, incoming="SSH_ONLY", outgoing="QUARANTINE")
    m.approve(plan, key)
    ledger.require_unit(key)
    require(ledger.boot() == plan["boot"] and empty(book, info) == plan["target"], "TARGET_CHANGED")
    if not book.current:
        book.begin(plan)
    book.checked()
    fence.install()
    fence.verify()
    book.advance("ISOLATED", evidence=info)
    return dict(reason_code="ISOLATED", changes=1, plan_id=key, phase=book.phase, next_action="REBOOT_AND_RECHECK")


def resumption(book, info):
    """Only reauthorize the forward path once every slot is known to be staged."""
    require(book.phase in ("STAGED", "OPENING"), "REVIEW_REBOOT")
    isolated(book)
    detail = book.log["detail"]
    require(m.fingerprint(info) == m.fingerprint(detail["evidence"]), "DIFFERENT_RECOVERY")
    observed = staged(book, info)
    return dict(phase=book.phase, previous=detail["approval"], observed=m.fingerprint(observed))


def consent(book, info):
    plan = book.log["plan"]
    detail = book.log["detail"]
    current = ledger.boot()
    scope = dict(action="restore", reservation=book.key, boot=current,
                 archive=plan["archive"], source_fenced=True)
    if detail.get("renewal") and detail.get("renewed_boot") == current:
        scope["renewal"] = detail["renewal"]
    if (book.phase != "PRIVATE_VERIFIED" and detail.get("approval")
            and detail["approval"] != m.fingerprint(scope)):
        require(detail.get("renewed_boot") != current, "APPROVAL_MISMATCH")
        scope["renewal"] = resumption(book, info)
        return m.fingerprint(scope), scope["renewal"]
    return m.fingerprint(scope), None


def restore_plan(book, request):
    info = m.validate_report(request["info"])
    require(book.current and book.log and book.log["plan"]["kind"] == "restore", "ISOLATION_REQUIRED")
    plan = book.log["plan"]
    require(request["sha256"] == plan["archive"] and m.fingerprint(info) == plan["generation"]
            and ledger.code() == plan["code"], "DIFFERENT_RECOVERY")
    m.distinct(info["source"], book.identity)
    isolated(book)
    if book.phase == "ISOLATED":
        require(empty(book, info) == plan["target"], "TARGET_CHANGED")
    require(book.phase != "IMPORTING_PANEL", "INSPECT_PARTIAL_IMPORT")
    action, renewal = consent(book, info)
    reason = "RESTORE_PLAN" if book.phase != "PRIVATE_VERIFIED" else "RECHECK_REQUIRED"
    return dict(reason_code="REAUTHORIZE_OPENING" if renewal else reason,
                operation=book.key, plan_id=action, changes=int(book.phase != "PRIVATE_VERIFIED"), phase=book.phase,
                services=len(info["data"]), private_only=True, public_handoff=False)


def init_slot(name, generation):
    args = SimpleNamespace(slot=name, mode="target", action="init-plan")
    args.approve_plan = slots.initialize(args)["plan_id"]
    args.action = "init"
    slots.initialize(args, generation=generation)


def verify_slot(name, generation):
    folder = slots.BASE / name
    gate = folder / "gate"
    files = folder / "files"
    slots.protected(gate)
    slots.protected(files)
    row = panel.portable_target.durable_gate(gate / "state.json")
    templates = slots.templates(False)
    require(set(os.listdir(gate)) == {*templates, "state.json"}
            and all(panel.portable_target.root_file(gate / key) == value for key, value in templates.items())
            and set(os.listdir(folder)) == {"gate", "files"}
            and (row["phase"] != "EMPTY" or not os.listdir(files)), "GATE_DRIFT")
    require(row["generation"] == generation, "SLOT_CHANGED")
    return row


def approved_compose(row, info, *, running):
    expected = info["data"][row["slot"]]
    require(compose.witness(row, running=running) ==
            {k: expected[k] for k in ("command", "config")}, "SERVICE_CONFIG_CHANGED")


def staged(book, info):
    observations = {}
    rows = info["inventory"]["services"]
    generations = book.log["detail"]["slots"]
    panel.inventory(rows, present=set(generations))
    for row in rows:
        name = row["slot"]
        approved_compose(row, info, running=True)
        current = verify_slot(name, generations[name])
        require(current["phase"] in ("STAGED", "OPENING", "ACTIVE") and current["operation"] == book.key
                and current["proof"] == info["data"][name]["proof"], "HISTORY_CHANGED")
        app = panel.service(row, "target")
        require(app.command == info["data"][name]["command"], "SERVICE_CHANGED")
        observations[name] = app.inspect_state(delay=40)
        if book.phase == "STAGED":
            require(current["phase"] == "STAGED", "HISTORY_CHANGED")
    return observations


def open_services(book, doc):
    info = doc["info"]
    rows = info["inventory"]["services"]
    generations = book.log["detail"]["slots"]
    staged(book, info)
    if book.phase == "STAGED":
        book.advance("OPENING")
    for row in rows:
        book.checked()
        isolated(book)
        verify_sensor(book, info)
        app = panel.service(row, "target")
        name = row["slot"]
        require(app.row["generation"] == generations[name] and app.row["operation"] == book.key
                and app.row["proof"] == info["data"][name]["proof"]
                and app.command == info["data"][name]["command"], "SERVICE_CHANGED")
        state = app.inspect_state(delay=40)
        if app.row["phase"] == "STAGED":
            app.act(dict(action="accept", expected=state, operation=book.key))
        if app.row["phase"] == "OPENING":
            app.open(book.key, True)
        require(app.inspect_state(delay=55)["ticket"]["phase"] == "ACTIVE", "APPLICATION_HEALTH")


def prepare_slots(book, doc):
    # Prepare every empty gate before asking the panel to deploy any service.
    entries = dict(book.log["detail"].get("slots", {}))
    for row in doc["info"]["inventory"]["services"]:
        name = row["slot"]
        if name not in entries:
            isolated(book)
            book.checked()
            generation = m.fingerprint(["replacement-slot", name, book.key])
            if not os.path.lexists(slots.BASE / name):
                init_slot(name, generation)
            # The generation is bound to this operation before slot publication.
            require(verify_slot(name, generation)["phase"] == "EMPTY", "TARGET_OCCUPIED")
            entries[name] = generation
            book.advance("PREPARING_SERVICES", slots=dict(entries))
        require(verify_slot(name, entries[name])["phase"] == "EMPTY", "TARGET_OCCUPIED")
    panel.inventory(doc["info"]["inventory"]["services"], present=set())
    # Validate and render every saved service before launching the first.
    for row in doc["info"]["inventory"]["services"]:
        isolated(book)
        book.checked()
        compose.saved(row)
        panel.service_action(row, render=True)
        approved_compose(row, doc["info"], running=False)
    book.advance("STARTING_SERVICE", deployed=[], starting=None)


def start_services(book, doc):
    rows = doc["info"]["inventory"]["services"]
    for row in rows:
        name = row["slot"]
        detail = book.log["detail"]
        if name in detail["deployed"]:
            continue
        require(verify_slot(name, detail["slots"][name])["phase"] == "EMPTY", "TARGET_OCCUPIED")
        isolated(book)
        if detail["starting"] is None:
            panel.inventory(rows, present=set(detail["deployed"]))
            approved_compose(row, doc["info"], running=False)
            require(verify_slot(name, detail["slots"][name])["phase"] == "EMPTY", "TARGET_OCCUPIED")
            book.advance("STARTING_SERVICE", starting=name)
            # No second deploy after a lost reply. The panel owns its job.
            panel.service_action(row, start=True)
        else:
            require(detail["starting"] == name, "UNRESOLVED_DEPLOYMENT")
        panel.wait(lambda: panel.service_ready(row), "CHECK_PANEL_DEPLOYMENT")
        approved_compose(row, doc["info"], running=True)
        app = panel.service(row, "target")
        require(app.command == doc["info"]["data"][name]["command"], "SERVICE_CHANGED")
        book.advance("STARTING_SERVICE", deployed=[*detail["deployed"], name], starting=None)
    book.advance("IMPORTING_DATA")


def stage_services(book, doc):
    rows = doc["info"]["inventory"]["services"]
    detail = book.log["detail"]
    panel.inventory(rows, present=set(detail["deployed"]))
    for row in rows:
        name = row["slot"]
        service = panel.service(row, "target")
        require(service.command == doc["info"]["data"][name]["command"]
                and service.row["generation"] == detail["slots"][name], "SERVICE_CHANGED")
        isolated(book)
        book.checked()
        if service.row["phase"] == "EMPTY":
            service.act(dict(action="reserve", expected=service.inspect_state(), operation=book.key))
        require(service.row["operation"] == book.key, "HISTORY_CHANGED")
        if service.row["phase"] == "RESERVED":
            service.act(dict(action="restore", expected=service.inspect_state(), operation=book.key,
                             proof=doc["info"]["data"][name]["proof"], data=doc["services"][name]))
        require(service.inspect_state()["ticket"]["phase"] == "STAGED"
                and service.row["proof"] == doc["info"]["data"][name]["proof"], "DATA_MISMATCH")
    book.advance("STAGED")


def verified_panel(book, doc):
    return panel.check_restored(book.session, doc, book.log["plan"]["target"]["local"],
                                book.log["detail"]["previous_key"])


def live_check(book, info, records):
    isolated(book)
    rows = info["inventory"]["services"]
    verified_panel(book, {"info": info, "panel": records})
    panel.inventory(rows, present=set(book.log["detail"]["slots"]))
    for item in rows:
        name = item["slot"]
        approved_compose(item, info, running=True)
        app = panel.service(item, "target")
        current = app.inspect_state(delay=15)["ticket"]
        require(app.command == info["data"][name]["command"] and current["phase"] == "ACTIVE"
                and current["generation"] == book.log["detail"]["slots"][name]
                and current["operation"] == book.key and current["proof"] == info["data"][name]["proof"],
                "CHECK_WRITER")
    verify_sensor(book, info)
    isolated(book)


def apply(book, request, doc):
    args = restore_plan(book, request)
    require(args["plan_id"] == request["key"] and request["info"] == doc["info"], "PLAN_CHANGED")
    ledger.require_unit(book.key)
    book.checked()
    previous = digest(m.binary(doc["panel"]["environment"], 128))
    local = book.log["plan"]["target"]["local"]
    if args["reason_code"] == "REAUTHORIZE_OPENING":
        # Do not repeat panel import or a service deployment. Only continue the
        # already-staged writers, with a new approval bound to this exact boot.
        verified_panel(book, doc)
        approved, renewal = consent(book, doc["info"])
        require(renewal and approved == args["plan_id"], "PLAN_CHANGED")
        book.advance(book.phase, approval=approved, renewal=renewal, renewed_boot=ledger.boot())
    if book.phase == "ISOLATED":
        def recheck():
            book.checked()
            require(restore_plan(book, request) == args, "PLAN_CHANGED")
        def checkpoint(phase, **observed):
            book.advance(phase, approval=args["plan_id"], previous_key=previous, **observed)
        panel.install_panel(doc, local, checkpoint, recheck)
    require(book.log["detail"]["previous_key"] == previous, "KEY_HISTORY")
    panel.control.history(dict(APP_KEY=local["current"], APP_PREVIOUS_KEYS=previous))
    if book.phase == "PANEL_IMPORTED":
        isolated(book)
        panel.start_proxy()
        panel.wait(lambda: verified_panel(book, doc), "CHECK_RESTORED_PANEL", attempts=30)
        isolated(book)
        start_sensor(book, doc["info"])
    if book.phase == "BINDING_SENSOR":
        isolated(book)
        ref = changed_sensor(book, doc["info"])
        bind_sensor(book, ref)
        require(running_sensor(doc["info"]) == ref, "CHECK_SENSOR")
        bound = max(panel.control.sensor_clock(panel.control.LocalDatabase()))
        book.advance("SENSOR_STARTED", sensor_after=ref, sensor_bound=bound)
    if book.phase == "SENSOR_STARTED":
        panel.wait(lambda: verify_sensor(book, doc["info"]), "CHECK_PRIVATE_HEARTBEAT", attempts=75)
        book.advance("PREPARING_SERVICES")
    isolated(book)
    verified_panel(book, doc)
    if book.phase == "PREPARING_SERVICES":
        prepare_slots(book, doc)
    if book.phase == "STARTING_SERVICE":
        start_services(book, doc)
    if book.phase == "IMPORTING_DATA":
        stage_services(book, doc)
    if book.phase in ("STAGED", "OPENING"):
        open_services(book, doc)
    require(book.phase in ("OPENING", "PRIVATE_VERIFIED"), "CHECK_PHASE")
    records = {name: doc["panel"][name] for name in ("records", "uuid", "key")}
    live_check(book, doc["info"], records)
    if book.phase == "OPENING":
        book.advance("PRIVATE_VERIFIED", evidence=doc["info"], records=records)
    return verified(book, args["changes"])


def verified(book, changes=0):
    return dict(reason_code="PRIVATE_VERIFIED", changes=changes, quarantine=True, public_handoff=False,
                source_fencing="OWNER_ATTESTED", phase=book.phase, operation=book.key, rollback=False,
                services=len(book.log["detail"]["slots"]), next_action="REVIEW_EXTERNAL_HANDOFF")


def sensor_witness(book, info):
    """Keep the approved container across boots and the same process across each check."""
    ref = running_sensor(info)
    require(ref == book.log["detail"].get("sensor_after"), "CHECK_SENSOR")
    started = host.docker("inspect", "-f", "{{.State.StartedAt}}", ref)
    proxy = host.docker("inspect", "-f", "{{.Id}}", "coolify-proxy")
    name = "solo-rebuild-" + book.key[:16]
    net, = decode(host.docker("network", "inspect", name))
    require(m.HEX.fullmatch(proxy) and proxy != ref and net["Name"] == name
            and net["Internal"] and net["Driver"] == "bridge" and net["Labels"] == {"solo.rebuild": book.key}
            and set(net["Containers"]) == {proxy, ref}, "SENSOR_NETWORK")
    for member in (proxy, ref):
        links = decode(host.docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", member))
        link = links.get(name, {})
        require(link.get("NetworkID") == net["Id"]
                and (book.session["domain"] in (link.get("Aliases") or [])) == (member == proxy),
                "SENSOR_NETWORK")
    return ref, started, proxy, net["Id"]


def verify_sensor(book, info):
    before = sensor_witness(book, info)
    sensor.verify(before[0], info["platform"], book.session["domain"])
    host.check_queue(before[1])
    # A dump from a machine with a fast clock must not count as a fresh report.
    detail = book.log["detail"]
    imported, bound = detail.get("sensor_imported"), detail.get("sensor_bound")
    require(type(imported) is int and type(bound) is int and imported >= 0 and bound > 0, "SENSOR_CLOCK")
    reported, now = panel.control.sensor_clock(panel.control.LocalDatabase(), started=before[1])
    require(max(imported, bound) < reported <= now, "SENTINEL_STALE")
    require(before == sensor_witness(book, info), "CHECK_SENSOR")
    return True


def bind_sensor(book, ref):
    """Give the fresh Sentinel a private way to reach the pinned dashboard."""
    name = "solo-rebuild-" + book.key[:16]
    domain = book.session["domain"]
    if name not in host.docker("network", "ls", "--format", "{{.Name}}").splitlines():
        host.docker("network", "create", "--internal", "--label", "solo.rebuild=" + book.key, name)
    members = [host.docker("inspect", "-f", "{{.Id}}", "coolify-proxy"), ref]
    for index, container in enumerate(members):
        net, = decode(host.docker("network", "inspect", name))
        require(net["Internal"] and net["Driver"] == "bridge" and net["Labels"] == {"solo.rebuild": book.key}
                and set(net["Containers"]) <= set(members), "SENSOR_NETWORK")
        if container not in net["Containers"]:
            args = ["--alias", domain] if index == 0 else []
            host.docker("network", "connect", *args, name, container)
    net, = decode(host.docker("network", "inspect", name))
    require(net["Internal"] and set(net["Containers"]) == set(members), "SENSOR_NETWORK")
