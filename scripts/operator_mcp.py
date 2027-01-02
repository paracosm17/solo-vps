"""Local Solo MCP stdio endpoint and the equivalent owner CLI."""
import argparse
import getpass
import hashlib
import json
from pathlib import Path
import sys
import warnings

from scripts import mcp_tools as tools, regional
from scripts.mcp_panel import Panel, PROTOCOLS, endpoint
from scripts.mcp_store import UID, Refused, Store, decode, digest, encode, match, need, public

DEFAULT = Path.home() / ".local/share/solo-vps/mcp"
LIMIT = 65536
INFO = "Начните с solo_start · Start with solo_start · 请先调用 solo_start"


def safe(store, name, args):
    try:
        return dict(ok=True, **tools.invoke(store, name, args))
    except Refused as e:
        return dict(ok=False, reason_code=str(e), manual=tools.MANUAL)
    except Exception:
        return dict(ok=False, reason_code="CHECK_CONNECTION_OR_STATE", manual=tools.MANUAL)


class Protocol:
    def __init__(self, store):
        self.store = store
        self.stage = "new"

    def handle(self, request):
        rid = None
        def error(code, message):
            return dict(jsonrpc="2.0", id=rid, error=dict(code=code, message=message))

        if type(request) is not dict or request.get("jsonrpc") != "2.0" or type(request.get("method")) is not str:
            return error(-32600, "Invalid Request")
        method = request["method"]
        if "id" not in request:
            if method == "notifications/initialized" and self.stage == "initializing":
                self.stage = "ready"
            return None
        value = request["id"]
        if type(value) not in (int, str) or (type(value) is str and len(value) > 160):
            return error(-32600, "Invalid Request")
        rid = value
        params = request.get("params", {})
        if type(params) is not dict:
            return error(-32602, "Invalid params")
        if method == "initialize":
            if self.stage != "new" or not isinstance(params.get("protocolVersion"), str):
                return error(-32600, "Invalid Request")
            version = params["protocolVersion"]
            self.stage = "initializing"
            result = dict(protocolVersion=version if version in PROTOCOLS else PROTOCOLS[0],
                          capabilities=dict(tools={"listChanged": False}),
                          serverInfo=dict(name="solo-vps", version="2.4.1"), instructions=INFO)
        elif method == "ping":
            result = {}
        elif self.stage != "ready":
            return error(-32002, "Not initialized")
        elif method == "tools/list":
            result = dict(tools=tools.definitions())
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if type(name) is not str or name not in tools.TOOLS or type(args) is not dict:
                return error(-32602, "Invalid params")
            body = safe(self.store, name, args)
            result = dict(content=[dict(type="text", text=encode(body).decode().strip())],
                          structuredContent=body, isError=not body["ok"])
        else:
            return error(-32601, "Method not found")
        return dict(jsonrpc="2.0", id=rid, result=result)


def serve(store):
    protocol = Protocol(store)
    while raw := sys.stdin.buffer.readline(LIMIT + 1):
        try:
            if len(raw) > LIMIT:
                while raw and not raw.endswith(b"\n"):
                    raw = sys.stdin.buffer.readline(LIMIT)
                raise ValueError()
            response = protocol.handle(decode(raw))
        except (ValueError, RecursionError, Refused):
            response = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error"))
        if response is not None:
            sys.stdout.buffer.write(encode(response))
            sys.stdout.buffer.flush()
    return 0


def ask(prompt):
    need(sys.stdin.isatty(), "PRIVATE_TERMINAL_REQUIRED")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt).encode("ascii")


def select(rows, explicit, code):
    ids = [r["uuid"] for r in rows if explicit is None or r["uuid"] == explicit]
    need(len(ids) == 1 and match(UID, ids[0]), code)
    return ids[0]


def bind(store, args):
    need(not store.exists("profile.json"), "PROFILE_EXISTS")
    panel = Panel(store)
    project = select(panel.overview["projects"], args.project, "CHOOSE_PROJECT")
    c = store.get("cluster.json")
    extra = {}
    if c:
        name = regional.choose(c, args.name, args.region, args.node)
        extra = regional.selection(c, args.name, name)
        need(args.ssh == extra["ssh"] and args.server in (None, extra["server"])
             and args.destination in (None, extra["destination"]), "CHECK_BINDING")
        args.server, args.destination = extra["server"], extra["destination"]
        if extra["mode"] == "site":
            need(not args.variable, "CHECK_MODE")
    else:
        need(not getattr(args, "node", None), "BIND_CLUSTER")
    server = select(panel.overview["servers"], args.server, "CHOOSE_SERVER")
    envs = panel.call("get_project", uuid=project)["environments"]
    environment = select(envs, args.environment, "CHOOSE_ENVIRONMENT")
    destination = args.destination
    if not destination:
        destination = select(panel.call("list_destinations", server_uuid=server), None, "CHOOSE_DESTINATION")
    p = dict(project=project, server=server, destination=destination, environment=environment,
                            region=args.region, regions=[args.region], role="application", mode="poll",
                            name=args.name, image=args.image, ssh=args.ssh, variable=args.variable or ("" if extra.get("mode") == "site" else "BOT_TOKEN"),
                            exclusive=args.exclusive, triggers=1, migration=False)
    p.update(extra)
    tools.validate(p)
    if args.ssh_config:
        config = args.ssh_config.resolve(strict=True)
        p.update(ssh_config=str(config), ssh_config_sha256=hashlib.sha256(config.read_bytes()).hexdigest())
    if c:
        config = {k: v for k, v in panel.panel.items() if k.startswith("ssh_")}
        need(not args.ssh_config or all(p.get(k) == config.get(k) for k in ("ssh_config", "ssh_config_sha256")),
             "CHECK_SSH_PIN")
        p.update(config)
    app = panel.environment(p)
    need((app["uuid"] if app else None) == args.app, "BIND_EXISTING_APPLICATION")
    signer = public(args.owner_key.read_bytes())
    facts = tools.mcp_host.observe(panel, regional.resolve(store, p))
    need(facts["uuid"] == args.app and facts["control"] is True, "CHECK_BINDING")
    if app:
        need(app["image"] == p["image"], "PIN_IMAGE")
        # A configured image has no verified deployment in this profile yet.
        store.put("binding", regional.binding(p, args.app))
    store.put("owner.pub", (signer+"\n").encode())
    store.put("profile.json", p)
    return dict(reason_code="BOUND", **p)


class Pending:
    """Check proposed credentials before replacing a working connection."""
    def __init__(self, base, **files):
        self.base = base
        self.files = files

    def get(self, name):
        return self.files[name] if name in self.files else self.base.get(name)

    def exists(self, name):
        return name in self.files or self.base.exists(name)

    def read(self, name):
        return self.files[name] if name in self.files else self.base.read(name)

    def commit(self):
        for name, value in self.files.items():
            self.base.put(name, value)


def provider(store, args):
    from scripts import mcp_providers
    name = args.provider
    keys = ("repo", "repo_id", "workflow", "run", "commit", "branch") if name == "github" else (
        "hostname", "expected", "zone", "proxied")
    config = mcp_providers.validate(dict(provider=name, **{k: vars(args)[k] for k in keys}))
    pending = Pending(store)
    if name == "cloudflare" or (name == "github" and args.private):
        token = ask("Токен чтения / Read token / 只读令牌 > ")
        need(match("[a-zA-Z0-9_.-]{10,512}", token.decode()), "CHECK_PROVIDER_ACCESS")
        pending.files[name+".token"] = token
    result = mcp_providers.verify(pending, config)
    pending.commit()
    store.put(("github" if name == "github" else "dns")+".json", config)
    return result


def cmd(store, args):
    a = args.command
    if a == "config":
        executable = str(Path(__file__).resolve().parents[1] / "bin/solo-vps")
        return dict(mcpServers={"solo-vps": dict(command=executable, args=["mcp", "--state", str(store.path), "serve"])})
    if a == "handoff":
        from scripts import regional_handoff
        with store.lock():
            return regional_handoff.action(store, args.stage, args.source, args.round, args.pilot_sha256)
    if a == "cluster":
        with store.lock(create=bool(args.file)):
            if args.file:
                from scripts.mcp_store import private
                need(not any(store.exists(k) for k in ("panel.json", "profile.json", "cluster.json")), "PROFILE_EXISTS")
                need(private(args.file).st_size <= 65536, "CHECK_CATALOG")
                catalog = regional.validate(decode(args.file.read_bytes()))
                store.put("cluster.json", catalog)
            need(store.exists("cluster.json"), "BIND_CLUSTER")
            return regional.report(store.get("cluster.json"), args.live, args.workload, store.get("panel.json"))
    if a in ("start", "connections", "status", "plan", "apply", "operation"):
        kwargs = {k: v for k, v in vars(args).items() if k in ("goal", "action", "image", "operation", "region", "node") and v is not None}
        return safe(store, "solo_"+a, kwargs)
    with store.lock(create=a in ("connect", "provider")):
        if a == "connect":
            endpoint(args.panel)
            need(not store.exists("panel.json") or store.get("panel.json")["origin"] == args.panel,
                 "NEW_PROFILE_REQUIRED")
            token = ask("Coolify · токен / token / 令牌 > ")
            need(match(r"[1-9][0-9]{0,18}\|[A-Za-z0-9_-]{16,220}", token.decode()), "CHECK_TOKEN")
            connection = dict(origin=args.panel)
            if store.exists("cluster.json"):
                need(not args.ca, "USE_PINNED_SSH")
                connection.update(catalog=digest(regional.validate(store.get("cluster.json"))))
                if args.ssh_config:
                    config = args.ssh_config.resolve(strict=True)
                    connection.update(ssh_config=str(config), ssh_config_sha256=hashlib.sha256(config.read_bytes()).hexdigest())
                need(not store.exists("panel.json") or connection == store.get("panel.json"), "NEW_PROFILE_REQUIRED")
            else:
                need(not getattr(args, "ssh_config", None), "BIND_CLUSTER")
            pending = Pending(store, **{"panel.json": connection, "coolify.token": token})
            if args.ca:
                ca = args.ca.read_bytes()
                need(len(ca) <= 65536 and b"PRIVATE KEY" not in ca, "CHECK_CA")
                need(not store.exists("panel.json") or
                     (store.exists("ca.pem") and store.read("ca.pem") == ca), "NEW_PROFILE_REQUIRED")
                pending.files["ca.pem"] = ca
            inventory = Panel(pending).inventory()
            pending.commit()
            return inventory
        if a == "provider":
            return provider(store, args)
        need(store.exists("panel.json"), "CONNECT_COOLIFY")
        if a == "bind":
            return bind(store, args)
        if a == "inventory":
            panel = Panel(store)
            data = panel.inventory()
            if args.server:
                data["destinations"] = [d["uuid"] for d in panel.call("list_destinations", server_uuid=args.server)]
            if args.project:
                envs = panel.call("get_project", uuid=args.project)["environments"]
                data["environments"] = [e["uuid"] for e in envs]
            return data
        if a == "secret":
            need(store.exists("profile.json"), "BIND_APPLICATION")
            need(store.get("profile.json")["mode"] == "poll", "CHECK_MODE")
            secret = ask("Бот / Bot / 机器人 > ")
            need(match(r"[A-Za-z0-9_.:+/=-]{8,512}", secret.decode()), "CHECK_SECRET")
            store.put("variable", secret)
            return dict(reason_code="STAGED_LOCALLY")
        card = store.plan(args.operation)
        if a == "close":
            return tools.review_partial(store, args.operation,
                                        args.signature.read_bytes() if args.signature else None)
        if a == "revoke":
            store.put(args.operation+".revoked", dict(revoked=True))
            return dict(reason_code="REVOKED", submitted=store.exists(args.operation+".receipt"))
        if a == "import-signature":
            sig = args.signature.read_bytes()
            need(len(sig) < 8192 and sig.startswith(b"-----BEGIN SSH SIGNATURE-----"), "INVALID_SIGNATURE")
            store.put(args.operation+".json.sig", sig)
            store.authorize(card)
            return dict(reason_code="SIGNED")
        if a == "review":
            return card
        raise Refused("INVALID_INPUT")


def main(argv=None, parser_class=argparse.ArgumentParser):
    class Parser(parser_class):
        def error(self, message):
            raise Refused("INVALID_INPUT")

    parser = Parser(prog="solo-vps mcp", allow_abbrev=False, description=INFO)
    parser.add_argument("--state", type=Path, default=DEFAULT)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("config", "serve", "secret"):
        sub.add_parser(name)
    handoff = sub.add_parser("handoff", allow_abbrev=False)
    handoff.add_argument("stage", choices=("pilot", "before", "after", "verify"))
    handoff.add_argument("--source")
    handoff.add_argument("--round")
    handoff.add_argument("--pilot-sha256")
    cluster = sub.add_parser("cluster", allow_abbrev=False)
    cluster.add_argument("--file", type=Path)
    cluster.add_argument("--workload")
    cluster.add_argument("--live", action="store_true")
    status = sub.add_parser("status", allow_abbrev=False)
    for name in ("start", "connections"):
        sub.add_parser(name).add_argument("--goal", choices=tools.GOALS)
    connect = sub.add_parser("connect", allow_abbrev=False)
    connect.add_argument("--panel", required=True)
    connect.add_argument("--ca", type=Path)
    connect.add_argument("--ssh-config", type=Path)
    providers = sub.add_parser("provider", allow_abbrev=False)
    providers.add_argument("provider", choices=("github", "cloudflare", "dns"))
    for name in ("repo", "repo-id", "workflow", "run", "commit", "branch", "hostname", "expected", "zone"):
        providers.add_argument("--"+name)
    providers.add_argument("--proxied", action="store_true")
    providers.add_argument("--private", action="store_true")
    inventory = sub.add_parser("inventory")
    bind_args = sub.add_parser("bind", allow_abbrev=False)
    for key in ("project", "server"):
        inventory.add_argument("--"+key)
        bind_args.add_argument("--"+key)
    for key in ("environment", "destination", "app"):
        bind_args.add_argument("--"+key)
    for key in ("name", "region", "ssh", "image"):
        bind_args.add_argument("--"+key, required=True)
    bind_args.add_argument("--ssh-config", type=Path)
    bind_args.add_argument("--owner-key", type=Path, required=True)
    bind_args.add_argument("--variable")
    bind_args.add_argument("--node")
    bind_args.add_argument("--exclusive", required=True, action="store_true")
    plan = sub.add_parser("plan", allow_abbrev=False)
    plan.add_argument("--action", choices=tools.ACTIONS)
    plan.add_argument("--image")
    for action in (plan, status):
        action.add_argument("--node")
        action.add_argument("--region")
    close = sub.add_parser("close")
    close.add_argument("operation")
    close.add_argument("--signature", type=Path)
    for name in ("apply", "operation", "review", "revoke", "import-signature"):
        c = sub.add_parser(name)
        c.add_argument("operation")
        if name == "import-signature":
            c.add_argument("signature", type=Path)
    try:
        args = parser.parse_args(argv)
        store = Store(args.state)
        if args.command == "serve":
            return serve(store)
        reply = cmd(store, args)
    except Refused as e:
        reply = dict(ok=False, reason_code=str(e))
    except Exception:
        reply = dict(ok=False, reason_code="CHECK_CONNECTION_OR_STATE")
    print(json.dumps(reply, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0 if reply.get("ok", True) else 2
