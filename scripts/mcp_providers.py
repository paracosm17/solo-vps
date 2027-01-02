"""Read one owner-selected Actions run or DNS record. No MCP-controlled URL."""
import ipaddress
import re
import socket
from urllib.parse import quote

from scripts.mcp_panel import endpoint, request
from scripts.mcp_store import match, need, now


def validate(config):
    if config["provider"] == "github":
        need(match(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", config["repo"]))
        for key in ("run", "repo_id", "workflow"):
            need(match("[1-9][0-9]{0,19}", config[key]))
        need(match("[0-9a-f]{40}", config["commit"]))
        need(match("[a-zA-Z0-9][a-zA-Z0-9_./-]{0,120}", config["branch"]) and ".." not in config["branch"])
    else:
        need(config["provider"] in ("dns", "cloudflare"))
        if config["provider"] == "cloudflare":
            need(match("[0-9a-f]{32}", config["zone"]))
        name = config["hostname"]
        need(endpoint("https://"+name).hostname == name and "." in name)
        need(str(ipaddress.ip_address(config["expected"])) == config["expected"])
    return config


def verify(store, config):
    provider = validate(config)["provider"]
    headers = {"Accept": "application/json", "User-Agent": "solo-vps/2.4.0"}
    secret = provider+".token"
    if store.exists(secret):
        token = store.read(secret).decode("ascii").strip()
        need(match("[a-zA-Z0-9_.-]{10,512}", token), "CHECK_PROVIDER_ACCESS")
        headers["Authorization"] = "Bearer "+token
    if provider == "github":
        path = "/repos/{repo}/actions/runs/{run}".format(**config)
        _, run = request("https://api.github.com", path, headers)
        need(str(run["id"]) == config["run"] and str(run["workflow_id"]) == config["workflow"]
             and run["repository"]["full_name"] == config["repo"]
             and str(run["repository"]["id"]) == config["repo_id"]
             and str(run["head_repository"]["id"]) == config["repo_id"]
             and run["event"] == "push" and run["head_branch"] == config["branch"]
             and run["head_sha"] == config["commit"] and run["status"] == "completed"
             and run["conclusion"] == "success", "CHECK_CI")
        return dict(source="GITHUB_ACTIONS", commit=config["commit"], run=config["run"],
                    workflow=config["workflow"], branch=config["branch"], observed=now(),
                    result="CI_PASSED", image_provenance="OWNER_VERIFICATION_REQUIRED")
    name = config["hostname"]
    expected = config["expected"]
    family = "AAAA" if ":" in expected else "A"
    if provider == "cloudflare":
        need("Authorization" in headers, "CHECK_PROVIDER_ACCESS")
        path = "/client/v4/zones/"+config["zone"]+"/dns_records?name="+quote(name)+"&type="+family
        _, data = request("https://api.cloudflare.com", path, headers)
        need(data["success"] is True and data["result_info"]["total_count"] == 1, "CHECK_DNS")
        record, = data["result"]
        need(record["name"] == name and record["content"] == expected and record["type"] == family
             and record["proxied"] is config["proxied"], "CHECK_DNS")
    else:
        records = socket.getaddrinfo(name+".", 443, socket.AF_INET6 if family == "AAAA" else socket.AF_INET,
                                     socket.SOCK_STREAM)
        need({r[4][0] for r in records} == {expected}, "CHECK_DNS")
    return dict(result="RECORD_MATCH", family=family, observed=now(), https="UNCHECKED",
                source="CLOUDFLARE" if provider == "cloudflare" else "LOCAL_RESOLVER")


def probe(store, goal):
    if goal == "ci":
        name = "github"
    elif goal in ("setup", "webhook", "website"):
        name = "dns"
    else:
        return None
    spec = store.get(name+".json")
    if spec:
        return verify(store, spec)
    return dict(result="MANUAL", provider=name)
