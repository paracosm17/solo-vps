"""Shared CLI/MCP application workflow. One controller, one explicitly bound consumer."""
import hashlib
from pathlib import Path
import secrets

from scripts import mcp_host, mcp_providers, regional
from scripts.mcp_panel import Panel
from scripts.mcp_store import (
    DIGEST, LABEL, OP, REPO, SCHEMA, UID, Refused, digest, match, need, now, public,
)

GOALS = ["setup", "poll", "webhook", "website", "private-repo", "ci", "backup", "nat-link"]
ACTIONS = ["launch", "stop", "rollback"]
MANUAL = "https://docs.solo-vps.smisla.net/mcp/"
TOOLS = {
    "solo_start": ("Начать задачу · Start here · 开始任务", {"goal": GOALS}, []),
    "solo_connections": ("Подключения · Required connections · 所需连接", {"goal": GOALS}, []),
    "solo_cluster": ("Мониторинг узлов · Node monitoring · 节点监测", {"workload": LABEL}, []),
    "solo_status": ("Проверить состояние · Check current state · 查看当前状态",
                    {"region": regional.REGION, "node": LABEL}, []),
    "solo_plan": ("Составить план · Review deployment · 查看部署计划",
                  {"region": regional.REGION, "node": LABEL, "action": ACTIONS, "image": REPO + "@" + DIGEST}, []),
    "solo_apply": ("Выполнить подписанный план · Apply a signed plan · 执行已签名计划", {"operation": OP}, ["operation"]),
    "solo_operation": ("Сверить без повтора · Reconcile without retry · 核对且不重试", {"operation": OP}, ["operation"]),
}
CONNECTIONS = {
    "setup": ["CONSOLE", "PIN_SSH", "PANEL_DNS_MANUAL_OR_PROVIDER", "PANEL_OWNER", "COOLIFY_MCP_AFTER_SETUP"],
    "poll": ["REVIEWED_IMAGE", "COOLIFY_MCP", "PIN_SSH", "PRIVATE_BOT_CREDENTIAL", "OUTBOUND"],
    "webhook": ["REVIEWED_IMAGE", "DNS_MANUAL_OR_PROVIDER", "VERIFY_HTTPS", "VERIFY_REQUEST_SIGNATURE"],
    "website": ["REVIEWED_IMAGE", "DNS_MANUAL_OR_PROVIDER", "VERIFY_HTTPS"],
    "private-repo": ["CHECK_COOLIFY_GITHUB_APP_FIRST", "SELECTED_REPOSITORY", "CHECK_BUILD_ACCESS"],
    "ci": ["GITHUB_ACTIONS_READ", "ONE_TRIGGER", "GHCR_DIGEST"],
    "backup": ["OFFSITE_PREFIX", "RETENTION_POLICY", "ISOLATED_RESTORE"],
    "nat-link": ["ENTRY_HOST_PIN", "DEDICATED_KEY", "LOOPBACK_ONLY", "SERVICE_TLS_PIN"],
}
FINAL = {"RUNNING", "STOPPED", "FAILED", "REVIEWED"}


def definitions():
    def spec(rule):
        if type(rule) is list:
            return dict(type="string", enum=rule)
        return dict(type="string", pattern="^"+rule+"$", maxLength=320)
    return [dict(name=name, description=description,
                 inputSchema=dict(type="object", properties={k: spec(v) for k, v in fields.items()},
                                  additionalProperties=False, required=required),
                 annotations=dict(readOnlyHint=name in ("solo_start", "solo_connections", "solo_status", "solo_cluster"),
                                  destructiveHint=name == "solo_apply", openWorldHint=True))
            for name, (description, fields, required) in TOOLS.items()]


def arguments(name, args):
    need(name in TOOLS and type(args) is dict)
    _, fields, required = TOOLS[name]
    need(set(required) <= args.keys() <= fields.keys())
    for k, v in args.items():
        rule = fields[k]
        need(type(v) is str and len(v) <= 320 and (v in rule if type(rule) is list else match(rule, v)))


def validate(p):
    for k in ("project", "environment", "server", "destination"):
        need(match(UID, p[k]), "CHECK_BINDING")
    need(match(LABEL, p["name"]) and match(r"[A-Z]{2}", p["region"]) and
         (match(r"[A-Z][A-Z0-9_]{1,63}", p["variable"]) if p["mode"] == "poll"
          else p["variable"] == "" and bool(p.get("catalog"))) and
         match(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", p["ssh"]) and
         match(REPO+"@"+DIGEST, p["image"]) and len(p["image"]) <= 255)
    need(p["role"] == "application", "BLOCK_HOST_ROLE")
    need(type(p["regions"]) is list and p["region"] in p["regions"], "BLOCK_PLACEMENT")
    need(p["mode"] in regional.MODE and p["exclusive"] is True, "VERIFY_SINGLE_CONSUMER")
    need(p["migration"] is False, "REVIEW_RECOVERY")
    need(type(p["triggers"]) is int and p["triggers"] == 1, "REVIEW_TRIGGERS")
    return p


def connections(goal, store):
    def configured(name):
        return bool(store and store.exists(name+".json"))

    def hint(name, scope, fallback, path, connected=False):
        return dict(provider=name, scope=scope, alternative=fallback, guide=path,
                    configured_locally=connected, verified=False)

    hints = []
    if goal == "poll" or (goal == "website" and store and store.exists("cluster.json")):
        hints.append(hint("Coolify", "MCP_READ_THEN_WRITE_DEPLOY", "OWNER_PANEL",
                          "https://coolify.io/docs/mcp/setup", configured("panel")))
    if goal in ("setup", "webhook", "website"):
        hints.append(hint("DNS", "ONE_RECORD_READ", "LOCAL_RESOLVER",
                          "https://developers.cloudflare.com/agents/model-context-protocol/cloudflare/servers-for-cloudflare/",
                          configured("dns")))
    if goal in ("private-repo", "ci"):
        hints.append(hint("GitHub", "SELECTED_REPOSITORY" if goal == "private-repo" else "ACTIONS_READ",
                          "OWNER_REVIEWS_SOURCE", "https://github.com/github/github-mcp-server",
                          goal == "ci" and configured("github")))
    return hints


def onboarding(goal, store=None):
    p = store.get("profile.json") if store else None
    configured = bool(store and store.exists("panel.json"))
    status = "BIND_APPLICATION" if configured else "CONNECT_COOLIFY"
    if p:
        p = validate(regional.resolve(store, p))
        status = "CHECK_LIVE_STATUS"
    if goal != "poll":
        status = CONNECTIONS[goal][0]
    active = store.active() if store else None
    if active and active["phase"] not in FINAL:
        status = "RECONCILE_ONLY"
    topic = {"nat-link": "nat-link", "backup": "backups-restic", "setup": "setup"}.get(goal, "mcp")
    site = bool(p and p["mode"] == "site" and goal == "website")
    if site:
        status = "RECONCILE_ONLY" if active and active["phase"] not in FINAL else "CHECK_LIVE_STATUS"
    return dict(goal=goal, required=CONNECTIONS[goal], next=status, authority="NONE",
                connections=connections(goal, store), observed=now(), live_probe=False,
                agent_can_install_plugins=False, credentials="OWNER_TERMINAL_ONLY",
                binding={k: p[k] for k in ("project", "server", "environment", "destination")} if p else None,
                last_phase=active["phase"] if active else None,
                last_checked=active["checked"] if active else None,
                panel_configured=configured, runtime="UNKNOWN", source="LOCAL_PROFILE",
                target=p["name"] if p else None, region=p["region"] if p else None,
                last_operation=active["operation"] if active else None,
                manual="https://docs.solo-vps.smisla.net/"+topic+"/",
                automatic=site or (goal == "poll" and (not p or p["mode"] == "poll")),
                placement=regional.options(p["cluster"], p["name"]) if p and p.get("cluster") else None, public_endpoint_required=goal in ("website", "webhook", "setup"))


def selected(store, region=None, node=None):
    raw = store.get("profile.json")
    need(raw, "BIND_APPLICATION")
    return validate(regional.resolve(store, raw, region, node))


def snapshot(store, p=None):
    if not p and not store.exists("profile.json"):
        panel = Panel(store)
        return panel, panel.inventory()
    p = p or selected(store)
    if p.get("catalog"):
        need(digest(store.get("cluster.json")) == p["catalog"], "CATALOG_CHANGED")
    panel = Panel(store)
    app = panel.environment(p)
    f = mcp_host.observe(panel, p)
    need(f["uuid"] == (app["uuid"] if app else None) and f["control"] is True, "CHECK_APPLICATION")
    expected = store.get("binding")
    if expected:
        need(app and expected["uuid"] == app["uuid"], "CHECK_BINDING")
    if app:
        need(app["image"].split("@")[0] == p["image"].split("@")[0]
             and match(REPO+"@"+DIGEST, app["image"]) and app["secret_key"] == f["secret"], "CHECK_APPLICATION")
    need(type(f["running"]) is int and f["running"] in (0, 1)
         and (not f["running"] or (app and f["runtime"] == app["image"] and f["verified"] is True)),
         "CHECK_RUNTIME")
    need(type(f["queue"]) is int and f["queue"] >= 0, "CHECK_QUEUE")
    need(type(f["capacity"]) is bool and type(f["secret"]) is bool, "CHECK_HOST_PROBE")
    facts = dict(name=p["name"], region=p["region"], uuid=f["uuid"], panel=panel.version, capacity=f["capacity"],
                 secret_set=f["secret"], queue=f["queue"], running=f["running"], image=app["image"] if app else None,
                 delivery="UNVERIFIED", source="COOLIFY_MCP_AND_HOST", visibility="BOUND_APPLICATION",
                 fingerprint=digest(f), instance=f["instance"], latest=f["latest"], team=f["team"], actor=f["actor"])
    if p.get("catalog"):
        facts.update(node=p["node"], mode=p["mode"], backup_region=p["backup_region"],
                     backup_store=p["backup_store"], backup_verified=False)
        node = p["cluster"]["nodes"][p["node"]]
        if node["role"] == "application":
            facts.update(server_role=node.get("server_role", "deployment"), source_build=False)
        need(p["mode"] == "poll" or not f["secret"], "CHECK_APPLICATION")
    if f["latest"]:
        need(match(UID, f["latest"]), "CHECK_JOB")
    need(match("[0-9]+", f["team"]) and match("[0-9]+", f["actor"]), "CHECK_ROLE")
    panel.facts = f
    return panel, facts


def identity(p, panel):
    return digest([p, panel.panel, panel.facts["team"], panel.facts["actor"], panel.facts["panel"],
                   panel.version, panel.token, panel.ca, sorted(panel.facts["abilities"])])


def credential(store):
    value = store.read("variable").decode("ascii").strip() if store.exists("variable") else ""
    need(match(r"[A-Za-z0-9_.:+/=-]{8,512}", value), "SET_SECRET_PRIVATELY")
    return value


def rights(panel, step):
    facts = panel.facts
    tool, action, permission, subject = {
        "CREATE": ("create_application", "docker_image", "write", "create"),
        "VARIABLE": ("manage_env", "create", "write", "write"),
        "IMAGE": ("manage_application", "update", "write", "write"),
        "STOP": ("control", None, "deploy", "deploy"),
        "DEPLOY": ("deploy", None, "deploy", "deploy"),
    }[step]
    need(panel.supports(tool, action) and permission in facts["abilities"]
         and facts[subject] is True, "CHECK_PROJECT_RIGHTS")


def executor():
    return digest([hashlib.sha256(path.read_bytes()).hexdigest() for path in
                   (Path(__file__).with_name(k + ".py") for k in
                    ("mcp_store", "mcp_tools", "operator_mcp", "mcp_host", "mcp_panel", "mcp_providers", "regional", "nat_link"))])


def prepare(store, action, requested=None, region=None, node=None):
    p = selected(store, region, node)
    panel, state = snapshot(store, p)
    need(state["queue"] == 0, "WATCH_OPERATION")
    current = state["image"]
    binding = store.get("binding", {})
    need(not state["uuid"] or binding.get("uuid") == state["uuid"], "BIND_EXISTING_APPLICATION")
    if action == "rollback":
        target = binding.get("last") if binding.get("last") != current else binding.get("previous")
        need(not requested and target, "NO_PREVIOUS_IMAGE")
    else:
        target = requested or current or p["image"]
    need(match(REPO+"@"+DIGEST, target) and target.split("@")[0] == p["image"].split("@")[0]
         and len(target) <= 255, "PIN_IMAGE")
    if action == "stop":
        need(not requested and current, "CHECK_APPLICATION")
        steps = ["STOP"] if state["running"] else []
    elif state["running"]:
        need(target == current, "STOP_FIRST")
        steps = []
    else:
        need(state["capacity"] is True, "CHECK_CAPACITY")
        steps = ["CREATE"] if not current else ["IMAGE"] if current != target else []
        if p["variable"] and not state["secret_set"]:
            steps.append("VARIABLE")
        steps.append("DEPLOY")
    if not steps:
        return dict(reason_code="NO_CHANGE", observation=state, changes=0)
    for step in steps:
        if current or step == "CREATE":
            rights(panel, step)
    if not current:
        need(panel.supports("deploy") and (not p["variable"] or panel.supports("manage_env", "create"))
             and "deploy" in panel.facts["abilities"], "CHECK_PROJECT_RIGHTS")
    variable = digest(credential(store)) if "VARIABLE" in steps else None
    ci = mcp_providers.probe(store, "ci") if action == "launch" else None
    if ci:
        ci.pop("observed", None)
    fields = ["project", "environment", "server", "destination", "name", "region"]
    if p.get("catalog"):
        fields.extend(("node", "mode", "catalog", "backup_region", "backup_store"))
    return dict(schema=SCHEMA, action=action, steps=steps, target=target, observation=state, executor=executor(), ci=ci,
                binding={k: p[k] for k in fields},
                endpoint=panel.panel["origin"], profile=identity(p, panel), owner=digest(public(store.read("owner.pub"))),
                credential=variable, variable=p["variable"], migration=False, trigger="SOLO_ONLY",
                exclusive_consumer_required=p["mode"] == "poll", exclusive_panel_window_until_verified=True, public_port=False, dns_changes=False, new_paid_resources=False,
                recovery="STOP_THIS_APPLICATION" if not current else "APPROVE_PREVIOUS_IMAGE_SEPARATELY",
                verification="CHECK_JOB_INSTANCE_AND_IMAGE", delivery="VERIFY_SEPARATELY")


def plan(store, action="launch", image=None, region=None, node=None):
    active = store.active()
    need(not active or active["phase"] in FINAL, "RECONCILE_ONLY")
    card = prepare(store, action, image, region, node)
    if not card.get("steps"):
        return card
    t = now()
    op = secrets.token_hex(16)
    card.update(operation=op, issued=t, expires=t+600)
    store.put(op+".json", card)
    store.put("latest", dict(operation=op, sha256=digest(card)))
    # The signer sees the canonical file. Do not send credential fingerprints to the client.
    return dict(reason_code="OWNER_SIGNATURE_REQUIRED", **{k: v for k, v in card.items()
                if k not in ("credential", "profile", "owner", "executor")})


def persist(store, row, phase, **fields):
    row.update(phase=phase, checked=now(), **fields)
    store.put(row["operation"]+".receipt", row)
    store.put("active", {"operation": row["operation"]})


def write(panel, step, p, card, uuid, variable):
    if step == "CREATE":
        body = {k+"_uuid": p[k] for k in ("project", "environment", "server", "destination")}
        body.update(name=p["name"], ports_exposes="8080", autogenerate_domain=False, instant_deploy=False,
                    is_auto_deploy_enabled=False, is_preview_deployments_enabled=False,
                    docker_registry_image_name=card["target"])
        result = panel.call("create_application", action="docker_image", data=body)
        need(match(UID, result["uuid"]) and not result.get("domains"), "CHECK_CREATE")
        return result["uuid"]
    if step == "VARIABLE":
        panel.call("manage_env", action="create", resource="application", uuid=uuid,
                   data=dict(key=p["variable"], value=variable, is_literal=True, is_preview=False,
                             is_runtime=True, is_buildtime=False))
    elif step == "IMAGE":
        name, tag = card["target"].split("@")
        panel.call("manage_application", action="update", uuid=uuid,
                   data=dict(docker_registry_image_name=name, docker_registry_image_tag=tag.replace(":", "-")))
    elif step == "DEPLOY":
        result = panel.call("deploy", uuid=uuid)
        need(result["ok"] is True and result["application_uuid"] == uuid
             and match(UID, result["deployment_uuid"]), "CHECK_DEPLOY")
        return result["deployment_uuid"]
    elif step == "STOP":
        result = panel.call("control", resource="application", action="stop", uuid=uuid, confirm=True)
        need(result["ok"] is True and result["uuid"] == uuid and result["action"] == "stop", "CHECK_STOP")


def apply(store, operation):
    card = store.plan(operation)
    if store.exists(operation+".receipt"):
        return reconcile(store, operation)
    active = store.active()
    need(not active or active["phase"] in FINAL, "RECONCILE_ONLY")
    store.authorize(card)
    action = card["action"]
    node = card["binding"].get("node")
    current = prepare(store, action, card["target"] if action == "launch" else None, node=node)
    need(encode_equal(current, {k: v for k, v in card.items() if k not in ("operation", "issued", "expires")}), "REPLAN")
    p = selected(store, node=node)
    base = card["observation"]
    row = dict(operation=operation, uuid=base["uuid"], job=None, delivery="UNVERIFIED")
    for pos, step in enumerate(card["steps"]):
        panel, state = snapshot(store, p)
        need(identity(p, panel) == card["profile"] and not state["queue"], "REPLAN")
        if not pos:
            need(encode_equal(state, base), "REPLAN")
        else:
            need(state["uuid"] == row["uuid"] and state["image"] == card["target"] and not state["running"]
                 and state["latest"] == base["latest"] and state["secret_set"] == (step == "DEPLOY" and bool(p["variable"]))
                 and state["capacity"], "RECONCILE_ONLY")
        rights(panel, step)
        variable = credential(store) if step == "VARIABLE" else None
        if variable is not None:
            need(digest(variable) == card["credential"], "REPLAN")
        store.authorize(card)
        persist(store, row, "INTENT", step=step)
        try:
            # A slow durable write must not carry approval past its expiry.
            store.authorize(card)
            panel.window = [card["issued"], card["expires"]]
            result = write(panel, step, p, card, row["uuid"], variable)
            if step == "CREATE":
                row["uuid"] = result
                store.put("binding", regional.binding(p, result))
            if step == "DEPLOY":
                row["job"] = result
            persist(store, row, "WATCH" if step in ("DEPLOY", "STOP") else "PARTIAL")
        except Exception:
            return dict(reason_code="RECONCILE_ONLY", receipt=row)
    return dict(reason_code="WATCH_OPERATION", receipt=row)


def encode_equal(a, b):
    return digest(a) == digest(b)


def reconcile(store, operation):
    card = store.plan(operation)
    row = store.get(operation+".receipt")
    need(row and row["operation"] == operation, "NO_INTENT")
    if row["phase"] in FINAL:
        return dict(reason_code="RECEIPT", receipt=row, historical=True)
    need(store.get("active", {}).get("operation") == operation, "CHECK_STATE")
    profile = selected(store, node=card["binding"].get("node"))
    panel, state = snapshot(store, profile)
    if row["phase"] != "WATCH":
        return dict(reason_code="RECONCILE_ONLY", receipt=row, observation=state)
    # Only the approved panel instance can finalize a pending request.
    need(identity(profile, panel) == card["profile"]
         and row["uuid"] == state["uuid"] and state["image"] == card["target"], "CHECK_BINDING")
    if row["step"] == "STOP":
        if not state["running"] and not state["queue"]:
            persist(store, row, "STOPPED")
    else:
        status = panel.deployment(row["uuid"], row["job"])
        if status in ("failed", "cancelled-by-user", "cancelled"):
            persist(store, row, "FAILED")
        elif status == "finished" and not state["queue"] and state["running"] == 1:
            need(state["latest"] == row["job"] and state["image"] == card["target"]
                 and state["instance"] and state["instance"] != card["observation"]["instance"], "CHECK_RUNTIME")
            binding = store.get("binding")
            before = binding.get("last")
            if before and before != card["target"]:
                binding["previous"] = before
            binding["last"] = card["target"]
            store.put("binding", binding)
            persist(store, row, "RUNNING")
    return dict(reason_code=row["phase"], receipt=row, observation=state)


def review_partial(store, operation, signature=None):
    """Owner-only reconciliation. No panel write. No automatic attribution."""
    plan = store.plan(operation)
    row = store.active()
    need(row and row["operation"] == operation and row["phase"] not in FINAL, "CHECK_STATE")
    profile = selected(store, node=plan["binding"].get("node"))
    panel, facts = snapshot(store, profile)
    need(facts["queue"] == 0 and not facts["running"], "VERIFY_STOPPED")
    need(facts["uuid"] == row["uuid"] or (row["step"] == "CREATE" and row["uuid"] is None
         and facts["image"] == plan["target"]), "CHECK_BINDING")
    need({k: profile[k] for k in plan["binding"]} == plan["binding"]
         and panel.panel["origin"] == plan["endpoint"] and facts["team"] == plan["observation"]["team"],
         "CHECK_BINDING")
    record = dict(schema=SCHEMA, action="CLOSE_AFTER_MANUAL_REVIEW", operation=operation,
                  receipt=digest(row), binding=plan["binding"], owner=plan["owner"], observation=facts,
                  previous_requests_settled=True, no_retry=True)
    file = operation+".close.json"
    if signature is None:
        issued = now()
        record.update(issued=issued, expires=issued+300)
        store.put(file, record)
        return record
    card = store.get(file)
    need(card and card["issued"] <= now() < card["expires"] <= card["issued"] + 300
         and encode_equal(record, {k: v for k, v in card.items() if k not in ("issued", "expires")}), "REPLAN")
    store.verify(card, signature)
    need(card["issued"] <= now() < card["expires"], "EXPIRED")
    if facts["uuid"] and not store.exists("binding"):
        store.put("binding", regional.binding(profile, facts["uuid"]))
    store.put(operation+".revoked", dict(revoked=True))
    persist(store, row, "REVIEWED", uuid=facts["uuid"])
    return dict(reason_code="REVIEWED", changes=0)


def invoke(store, name, args):
    arguments(name, args)
    if name in ("solo_start", "solo_connections") and not store.path.exists():
        return onboarding(args.get("goal", "poll"))
    with store.lock():
        if name in ("solo_start", "solo_connections"):
            goal = args.get("goal", "poll")
            result = onboarding(goal, store)
            if name == "solo_connections":
                proof = mcp_providers.probe(store, goal)
                result["verification"] = proof
                result["live_probe"] = bool(proof and proof.get("observed"))
                if result["live_probe"]:
                    result["connections"][0]["verified"] = True
            return result
        if name == "solo_cluster":
            need(store.exists("cluster.json"), "BIND_CLUSTER")
            return regional.report(store.get("cluster.json"), True, args.get("workload"), store.get("panel.json"))
        if name == "solo_status":
            panel, facts = snapshot(store, selected(store, **args) if args else None)
            return dict(reason_code="OBSERVED", observed=now(), expires=now()+60, **facts)
        if name == "solo_plan":
            return plan(store, **args)
        if name == "solo_apply":
            return apply(store, **args)
        return reconcile(store, **args)
