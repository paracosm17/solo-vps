"""Narrow Streamable HTTP client. No redirect, proxy, cookies, or provider text in output."""
import base64
import http.client
import re
import ssl
import time
from urllib.parse import urlsplit

from scripts.mcp_store import UID, Refused, decode, encode, match, need

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
VERSIONS = ("4.7.10", "4.7.13")
READ = {"get_infrastructure_overview", "get_environment", "get_project", "list_destinations",
        "get_application", "list_env_keys", "get_deployment", "list_deployments"}
WRITE = {"create_application", "manage_application", "manage_env", "control", "deploy"}
LIMIT = 2 ** 20


def endpoint(url):
    p = urlsplit(url)
    need(p.scheme == "https" and p.hostname and match(r"[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]", p.hostname)
         and ".." not in p.hostname and url == "https://" + p.hostname + (f":{p.port}" if p.port else "")
         and p.port != 0, "CHECK_ENDPOINT")
    return p


def request(origin, path, headers, body=None, ca=None):
    target = endpoint(origin)
    ctx = ssl.create_default_context(cadata=ca)
    client = http.client.HTTPSConnection(target.hostname, target.port or 443, timeout=45, context=ctx)
    try:
        start = time.monotonic()
        client.request("GET" if body is None else "POST", path, body=body, headers=headers)
        response = client.getresponse()
        need(response.status in (200, 202), "ACCESS_DENIED" if response.status in (401, 403)
             else "RATE_LIMIT" if response.status == 429 else "CHECK_PANEL_CONNECTION")
        typ = response.headers.get_content_type()
        need(typ in ("application/json", "text/event-stream") or response.status == 202, "CHECK_PROTOCOL")
        buf = bytearray()
        while len(buf) <= LIMIT:
            need(time.monotonic() - start < 60, "CHECK_TIMEOUT")
            chunk = response.read1(min(65536, LIMIT + 1 - len(buf)))
            if not chunk:
                break
            buf.extend(chunk)
            if typ == "text/event-stream":
                for event in bytes(buf).replace(b"\r\n", b"\n").split(b"\n\n")[:-1]:
                    payload = b"\n".join(line[5:].lstrip() for line in event.splitlines()
                                         if line.startswith(b"data:"))
                    if payload:
                        return response.headers, decode(payload)
        need(len(buf) <= LIMIT and typ != "text/event-stream", "CHECK_PROTOCOL")
        return response.headers, decode(bytes(buf)) if buf else None
    finally:
        client.close()


def container_request(client, headers, body):
    from scripts import mcp_host, regional
    alias = regional.controller(client.cluster)
    host_key = client.cluster["nodes"][alias]["host_key"]
    need(all(isinstance(v, str) and "\n" not in v and "\r" not in v for v in headers.values()))
    q = dict(instance=client.instance, window=getattr(client, "window", None), headers=[k+": "+v for k, v in headers.items()], body=body.decode())
    result = mcp_host.probe(alias, client.ssh_options, "local_rpc", q, host_key)
    need(match("[a-f0-9]{64}", result["instance"]) and client.instance in (None, result["instance"]),
         "PANEL_CHANGED")
    client.instance = result["instance"]
    code, meta, payload = result["response"]
    need(code in (200, 202), "ACCESS_DENIED" if code in (401, 403) else "CHECK_PANEL_CONNECTION")
    response = {}
    if "mcp-session-id" in meta:
        response["Mcp-Session-Id"] = meta["mcp-session-id"]
    raw = base64.b64decode(payload, validate=True)
    typ = meta.get("content-type", "").split(";", 1)[0].strip()
    if code == 202 and not raw:
        return response, None
    if typ == "text/event-stream":
        events = raw.replace(b"\r\n", b"\n").split(b"\n\n")
        need(not events[-1].strip(), "CHECK_PROTOCOL")
        chunks = [b"\n".join(line[5:].lstrip() for line in event.splitlines()
                             if line.startswith(b"data:")) for event in events[:-1]]
        raw, = [chunk for chunk in chunks if chunk]
    else:
        need(typ == "application/json", "CHECK_PROTOCOL")
    return response, decode(raw)


class Panel:
    def __init__(self, store):
        from scripts import regional
        self.instance = None
        self.cluster = store.get("cluster.json")
        profile = store.get("profile.json") or {}
        self.panel = store.get("panel.json")
        need(self.panel, "CONNECT_COOLIFY")
        self.ssh_options = self.panel
        if self.cluster is not None:
            regional.validate(self.cluster)
            from scripts.mcp_store import digest
            need(self.panel.get("catalog") == digest(self.cluster)
                 and (not profile or profile.get("catalog") == digest(self.cluster)), "CATALOG_CHANGED")
        else:
            need(not profile.get("catalog") and "catalog" not in self.panel, "BIND_CLUSTER")
        self.token = store.read("coolify.token").decode("ascii").strip()
        need(match(r"[1-9][0-9]{0,18}\|[A-Za-z0-9_-]{16,220}", self.token), "CHECK_TOKEN")
        self.ca = store.read("ca.pem").decode("ascii") if store.exists("ca.pem") else None
        self.headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                        "Authorization": "Bearer " + self.token}
        self.seq = 0
        self.tools = {}
        result = self.rpc("initialize", dict(protocolVersion=PROTOCOLS[0], capabilities={},
                                             clientInfo=dict(name="solo-vps", version="2.4.0")))
        need(result["serverInfo"]["name"] == "Coolify" and result["protocolVersion"] in PROTOCOLS[:3]
             and "tools" in result["capabilities"], "CHECK_PROTOCOL")
        self.headers["MCP-Protocol-Version"] = result["protocolVersion"]
        self.rpc("notifications/initialized", {}, notify=True)
        args = {}
        for _ in range(10):
            page = self.rpc("tools/list", args)
            for item in page["tools"]:
                name = item["name"]
                need(name not in self.tools and type(item["inputSchema"]) is dict, "CHECK_PROTOCOL")
                self.tools[name] = item["inputSchema"].get("properties", {})
            cursor = page.get("nextCursor")
            if cursor is None:
                break
            need(isinstance(cursor, str) and 0 < len(cursor) <= 1024, "CHECK_PROTOCOL")
            args = {"cursor": cursor}
        else:
            raise Refused("CHECK_PROTOCOL")
        self.overview = self.call("get_infrastructure_overview")
        self.version = self.overview["coolify_version"]
        need(self.version in VERSIONS, "CHECK_PANEL_VERSION")

    def rpc(self, method, params, notify=False):
        self.seq += 1
        doc = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            doc["id"] = self.seq
        if self.cluster is not None:
            headers, response = container_request(self, self.headers, encode(doc))
        else:
            headers, response = request(self.panel["origin"], "/mcp", self.headers, encode(doc), self.ca)
        sid = headers.get("Mcp-Session-Id")
        if sid is not None:
            need(match(r"[!-~]{1,256}", sid) and self.headers.get("Mcp-Session-Id", sid) == sid, "CHECK_PROTOCOL")
            self.headers["Mcp-Session-Id"] = sid
        if notify:
            need(response is None, "CHECK_PROTOCOL")
            return
        need(type(response) is dict and response.get("jsonrpc") == "2.0"
             and type(response.get("id")) is int and response["id"] == self.seq
             and "error" not in response and type(response.get("result")) is dict, "CHECK_PROTOCOL")
        return response["result"]

    def supports(self, name, action=None):
        return name in self.tools and (action is None or action in self.tools[name].get("action", {}).get("enum", []))

    def call(self, name, **args):
        need(name in READ | WRITE and self.supports(name, args.get("action") if name != "control" else None),
             "CHECK_PROJECT_RIGHTS")
        reply = self.rpc("tools/call", {"name": name, "arguments": args})
        need(reply.get("isError", False) is False, "PANEL_REFUSED")
        part, = reply["content"]
        need(part["type"] == "text", "CHECK_PROTOCOL")
        result = decode(part["text"].encode())
        need(type(result) is dict and "data" in result and not (result.get("_pagination") or {}).get("next"),
             "CHECK_VISIBILITY")
        return result["data"]

    def inventory(self):
        def ids(rows):
            need(len(rows) <= 100 and all(match(UID, r["uuid"]) for r in rows), "CHECK_VISIBILITY")
            return [r["uuid"] for r in rows]
        return dict(version=self.version, projects=ids(self.overview["projects"]),
                    servers=ids(self.overview["servers"]), tools=sorted(self.tools.keys() & (READ | WRITE)),
                    visibility="TOKEN_SCOPE", source="COOLIFY_MCP")

    def environment(self, profile):
        server = profile["server"]
        project = profile["project"]
        environment = profile["environment"]
        rows = [r for r in self.overview["servers"] if r["uuid"] == server]
        need(len(rows) == 1 and rows[0]["is_reachable"] is True and rows[0]["is_usable"] is True,
             "CHECK_SERVER_VISIBILITY")
        need(sum(p["uuid"] == project for p in self.overview["projects"]) == 1, "CHECK_PROJECT")
        if "list_destinations" in self.tools:
            dests = self.call("list_destinations", server_uuid=server)
            need(sum(d["uuid"] == profile["destination"] and d["server_uuid"] == server
                     for d in dests) == 1, "CHECK_DESTINATION")
        env = self.call("get_environment", project_uuid=project, environment_name_or_uuid=environment,
                        sample_per_type=100)
        need(env["uuid"] == environment and env["project"]["uuid"] == project
             and env["truncated"]["applications"] is False
             and type(env["counts"]["applications"]) is int
             and len(env["applications"]) == env["counts"]["applications"], "CHECK_VISIBILITY")
        rows = [a for a in env["applications"] if a["name"] == profile["name"]]
        need(len(rows) <= 1, "AMBIGUOUS_APPLICATION")
        if not rows:
            return None
        uuid = rows[0]["uuid"]
        need(match(UID, uuid), "CHECK_BINDING")
        app = self.call("get_application", uuid=uuid)
        need(app["uuid"] == uuid and app["name"] == profile["name"] and app["build_pack"] == "dockerimage"
             and not app["fqdn"] and not app["ports_mappings"], "CHECK_BINDING")
        keys = self.call("list_env_keys", resource="application", uuid=uuid)
        need(keys["uuid"] == uuid and keys["resource"] == "application", "CHECK_BINDING")
        prod = [k for k in keys["keys"] if k["is_preview"] is False and k["key"] == profile["variable"]]
        need(len(prod) <= 1 and (not prod or (prod[0]["is_runtime"] is True and prod[0]["is_buildtime"] is False
                                             and prod[0]["is_literal"] is True)), "CHECK_SECRET_FLAGS")
        return dict(uuid=uuid, image=image(app), secret_key=bool(prod))

    def deployment(self, uuid, job):
        need(match(UID, job), "CHECK_JOB")
        row = self.call("get_deployment", uuid=job)
        need(row["deployment_uuid"] == job and row["application_uuid"] == uuid
             and row["is_mcp"] is True and row["status"] in
             ("queued", "in_progress", "finished", "failed", "cancelled-by-user", "cancelled"), "CHECK_JOB")
        return row["status"]


def image(row):
    name, tag = row["docker_registry_image_name"], row["docker_registry_image_tag"]
    if re.fullmatch(r"[a-f0-9]{64}", tag) and name.endswith("@sha256"):
        return name + ":" + tag
    need(match(r"sha256-[a-f0-9]{64}", tag), "PIN_IMAGE")
    return name + "@sha256:" + tag[7:]
