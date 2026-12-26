"""Bounded read adapters. No authorization evidence for a future apply."""
import datetime
from ipaddress import ip_address
import re
import xml.etree.ElementTree as ET

import transport as io
from transport import require

PAGES = 32
ACME = "^/[.]well-known/acme-challenge/[^/]+$"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def fields(data, required, optional=()):
    keys = set(required.split())
    require(type(data) is dict and keys <= data.keys() <= keys.union(optional))


def validate(profile):
    fields(profile, "schema mode nodes routes cf s3")
    require(type(profile["schema"]) is int and profile["schema"] == 1)
    nodes, routes = profile["nodes"], profile["routes"]
    require(type(nodes) is dict and 1 <= len(nodes) <= 16 and type(routes) is list and len(routes) <= 64)
    roles, identities, addresses = [], set(), set()
    ingress = "ingress" if profile["mode"] == "mini" else "controller"
    entry_ips = set()
    for alias, row in nodes.items():
        fields(row, "role ip user key known_hosts machine", ("web_ips",))
        require(re.fullmatch("[a-z][a-z0-9-]{0,30}", alias) and
                row["role"] in ("controller", "prod", "ingress"))
        require(re.fullmatch("[a-f0-9]{64}", row["machine"]))
        require("%" not in row["ip"])
        addresses.add(str(ip_address(row["ip"])))
        if row["role"] == ingress:
            entry_ips.add(str(ip_address(row["ip"])))
        if "web_ips" in row:
            extra = row["web_ips"]
            require(row["role"] == ingress and type(extra) is list and 1 <= len(extra) <= 8)
            for value in extra:
                require(type(value) is str and "%" not in value and str(ip_address(value)) == value
                        and value not in entry_ips, "ENTRY_MISMATCH")
                entry_ips.add(value)
        identities.add(row["machine"])
        roles.append(row["role"])
    require(len(nodes) == len(identities) == len(addresses) and roles.count("controller") == 1
            and ((profile["mode"] == "single" and len(nodes) == 1) or
                 (profile["mode"] == "mini" and roles.count("ingress") == 1)), "ROLE_CONFLICT")
    require(all(str(ip_address(n["ip"])) not in entry_ips for n in nodes.values()
                if n["role"] != ingress), "ENTRY_MISMATCH")
    cf = profile["cf"]
    if cf is not None:
        fields(cf, "zone domain account token")
        io.hostname(cf["domain"])
        require(all(re.fullmatch("[a-f0-9]{32}", cf[k]) for k in ("zone", "account")))
        require(re.fullmatch("[A-Za-z0-9_-]{12,256}", cf["token"]))
    names = set()
    for r in routes:
        fields(r, "name policy target", ("tunnel", "origin", "connector", "address", "address6", "acme"))
        base = io.hostname(r["name"].removeprefix("*."))
        require(r["name"] not in names and nodes[r["target"]]["role"] != "ingress")
        names.add(r["name"])
        policy = r["policy"]
        require(policy in ("direct", "cf_proxy", "tunnel_ingress", "tunnel_prod"))
        if cf is None:
            require(policy == "direct", "CF_REQUIRED")
        else:
            require(base == cf["domain"] or base.endswith("." + cf["domain"]))
        if policy.startswith("tunnel"):
            fields(r, "name policy target tunnel origin connector", ("acme",))
            require(type(r.get("acme", False)) is bool)
            require(not r.get("acme") or not r["name"].startswith("*."))
            require(re.fullmatch(UUID, r["tunnel"]) and re.fullmatch(UUID, r["connector"]))
            port = re.fullmatch(r"https://127\.0\.0\.1:(443|[1-9][0-9]{3,4})", r["origin"])
            require(port and (port[1] == "443" or 1024 <= int(port[1]) <= 65535))
            require(policy != "tunnel_ingress" or profile["mode"] == "mini")
        else:
            fields(r, "name policy target address", ("address6",))
            require(r["address"] in entry_ips, "ENTRY_MISMATCH")
            if "address6" in r:
                require(r["address6"] in entry_ips and ip_address(r["address"]).version == 4
                        and ip_address(r["address6"]).version == 6, "ENTRY_MISMATCH")
    for r in routes:
        if r["name"].startswith("*."):
            for other in routes:
                name = other["name"]
                require(name == r["name"] or not name.endswith(r["name"][1:]), "NAME_CONFLICT")
                if name == r["name"][2:]:
                    require(all(other[k] == r[k] for k in ("policy", "target")), "NAME_CONFLICT")
    s3 = profile["s3"]
    if s3 is not None:
        fields(s3, "endpoint bucket style region prefix access_key secret_key max_age",
               ("session_token",))
        io.hostname(s3["endpoint"])
        require(re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)+", s3["prefix"]))
        require(type(s3["max_age"]) is int and 0 < s3["max_age"] <= 31536000)
        require(all(isinstance(s3[k], str) and s3[k] for k in ("access_key", "secret_key")))


def hosts(profile, probe):
    versions, exposed, guides, docker_versions = set(), 0, 0, set()
    for node in profile["nodes"].values():
        data = probe(node)
        fields(data, "machine os release arch local bound docker socket guide engine")
        require(data["machine"] == node["machine"], "IDENTITY_CHANGED")
        require(data["os"] == "ubuntu" and data["release"] in ("24.04", "26.04")
                and data["arch"] == "x86_64", "VERSION_UNKNOWN")
        for key in ("local", "bound"):
            require(type(data[key]) is list and all(type(p) is int for p in data[key]), "HOST_PARTIAL")
        require(all(type(data[k]) is bool for k in ("docker", "socket", "guide")), "HOST_PARTIAL")
        ingress = node["role"] == "ingress"
        require(not (set(data["bound"]) & {8000, 6001, 6002}), "MANAGEMENT_BIND")
        if profile["mode"] == "mini" and not ingress and set(data["bound"]) & {80, 443}:
            exposed += 1
        require(not (data["docker"] or data["socket"]) if ingress else data["docker"] and data["socket"],
                "DOCKER_ROLE")
        versions.add(data["release"])
        if not ingress:
            require(re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", data["engine"]),
                    "VERSION_UNKNOWN")
            docker_versions.add(data["engine"])
        guides += data["guide"]
    return dict(nodes=len(profile["nodes"]), ubuntu=sorted(versions), prod_web_binds=exposed,
                docker_packages=sorted(docker_versions), coolify_runtime="UNKNOWN", guides=guides)


def records(get, zone):
    pages, total, seen, rows = None, None, set(), []
    for page in range(1, PAGES + 1):
        doc = get(f"/zones/{zone}/dns_records?page={page}&per_page=100&order=name")
        batch, info = doc["result"], doc["result_info"]
        require(all(type(info[k]) is int for k in ("page", "count", "total_count", "total_pages"))
                and type(batch) is list and info["page"] == page and info["count"] == len(batch)
                and len(batch) <= 100, "CF_PARTIAL")
        if pages is None:
            pages, total = info["total_pages"], info["total_count"]
        require(1 <= pages <= PAGES and pages == info["total_pages"] and total == info["total_count"]
                and (batch or total == 0), "CF_PARTIAL")
        for row in batch:
            require(isinstance(row["id"], str) and row["id"] and row["id"] not in seen, "CF_PARTIAL")
            seen.add(row["id"])
            rows.append(row)
        if page == pages:
            require(len(rows) == total, "CF_PARTIAL")
            return rows
    raise io.Stop("CF_PARTIAL")


def tunnel(get, account, r):
    path = "/accounts/" + account + "/cfd_tunnel/" + r["tunnel"]
    detail = get(path)["result"]
    require(detail["id"] == r["tunnel"] and detail["status"] == "healthy"
            and detail["connections"]
            and all(c.get("client_id") == r["connector"] and c.get("is_pending_reconnect") is False
                    for c in detail["connections"]), "CONNECTOR_UNKNOWN")
    result = get(path + "/configurations")["result"]
    require(result["tunnel_id"] == r["tunnel"], "TUNNEL_CONFLICT")
    config = result["config"]
    acme_seen = False
    for rule in config["ingress"]:
        name = rule.get("hostname", "").lower()
        if name == r["name"]:
            options = {**(config.get("originRequest") or {}), **(rule.get("originRequest") or {})}
            if (r.get("acme") and not acme_seen and rule.get("path") == ACME
                    and rule["service"] == "http://127.0.0.1:80"
                    and options.get("httpHostHeader", name) == name):
                acme_seen = True
                continue
            require(acme_seen == r.get("acme", False)
                    and not rule.get("path") and rule["service"] == r["origin"]
                    and options.get("noTLSVerify", False) is False
                    and options.get("originServerName") == r["name"]
                    and options.get("httpHostHeader", name) == name, "ORIGIN_CONFLICT")
            return
        require(name and name != "*" and not (name.startswith("*.") and r["name"].endswith(name[1:]))
                and not (r["name"].startswith("*.") and name.endswith(r["name"][1:])),
                "TUNNEL_SHADOWED")
    raise io.Stop("TUNNEL_MISSING")


def cloudflare(profile, get):
    cf = profile["cf"]
    zone = get("/zones/" + cf["zone"])["result"]
    require(zone["id"] == cf["zone"] and zone["name"] == cf["domain"]
            and zone["status"] == "active" and zone["account"]["id"] == cf["account"]
            and zone["paused"] is False, "ZONE_CONFLICT")
    rows = records(get, cf["zone"])
    tunnels = 0
    for r in profile["routes"]:
        name, policy = r["name"], r["policy"]
        relevant = [row for row in rows if row["type"] in ("A", "AAAA", "CNAME", "HTTPS", "SVCB")]
        require(not any(row["type"] == "NS" and row["name"].lower() != cf["domain"]
                        and (name == row["name"].lower() or name.endswith("." + row["name"].lower()))
                        for row in rows), "DNS_DELEGATED")
        if name.startswith("*."):
            require(not any(row["name"].lower().endswith(name[1:]) and row["name"].lower() != name
                            for row in rows), "DNS_OVERLAP")
        found = [row for row in relevant if row["name"].lower() == name]
        require(len(found) == (2 if "address6" in r else 1), "DNS_CONFLICT")
        require(all(row["proxied"] is (policy != "direct") for row in found), "PROXY_CONFLICT")
        record = found[0]
        if policy.startswith("tunnel"):
            require(record["type"] == "CNAME" and
                    record["content"].lower().removesuffix(".") == r["tunnel"] + ".cfargotunnel.com",
                    "TUNNEL_CONFLICT")
            tunnel(get, cf["account"], r)
            tunnels += 1
        else:
            expected = {("AAAA" if ":" in r["address"] else "A", r["address"])}
            if "address6" in r:
                expected.add(("AAAA", r["address6"]))
            require({(row["type"], row["content"]) for row in found} == expected, "DNS_CONFLICT")
    return dict(names=len(profile["routes"]), tunnels=tunnels, records=len(rows),
                origin_reachability="UNKNOWN", connector_placement="UNKNOWN" if tunnels else "SKIPPED")


def objects(profile, request, now):
    prefix = profile["prefix"]
    marker, seen, keys, latest = None, set(), set(), None
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    for page in range(PAGES):
        params = {"list-type": "2", "prefix": prefix, "max-keys": "100"}
        if marker:
            params["continuation-token"] = marker
        raw, _ = request(profile, "GET", params=params)
        text = raw.decode("utf-8")
        require("<!" not in text, "S3_PARTIAL")
        root = ET.fromstring(text)
        batch = root.findall(ns + "Contents")
        require(root.tag == ns + "ListBucketResult" and root.findtext(ns + "Name") == profile["bucket"]
                and root.findtext(ns + "ContinuationToken") == marker
                and root.findtext(ns + "Prefix") == prefix and len(batch) <= 100
                and root.findtext(ns + "KeyCount") == str(len(batch))
                and root.find(ns + "CommonPrefixes") is None, "S3_PARTIAL")
        for entry in batch:
            key = entry.findtext(ns + "Key")
            require(key.startswith(prefix) and key not in keys and not set(key.split("/")) & {".", ".."},
                    "S3_PARTIAL")
            keys.add(key)
            size = int(entry.findtext(ns + "Size"))
            require(size >= 0, "S3_PARTIAL")
            if size == 0:
                continue
            when = datetime.datetime.fromisoformat(entry.findtext(ns + "LastModified").replace("Z", "+00:00"))
            require(when.tzinfo is not None and when.timestamp() <= now, "CLOCK_UNKNOWN")
            latest = max(latest or (), (when.timestamp(), key, size, entry.findtext(ns + "ETag")))
        truncated = root.findtext(ns + "IsTruncated")
        if truncated == "false":
            require(root.find(ns + "NextContinuationToken") is None, "S3_PARTIAL")
            break
        marker = root.findtext(ns + "NextContinuationToken")
        require(truncated == "true" and marker and marker not in seen and batch, "S3_PARTIAL")
        seen.add(marker)
    else:
        raise io.Stop("S3_LIMIT")
    require(latest, "S3_EMPTY")
    when, key, size, etag = latest
    _, head = request(profile, "HEAD", key=key)
    require(etag and head.get("ETag") == etag and head.get("Content-Length") == str(size),
            "S3_CHANGED")
    require(now - when <= profile["max_age"], "STALE")
    return dict(objects=len(keys), metadata="VISIBLE", latest_object="RECENT",
                backup_freshness="UNKNOWN", restore="UNKNOWN")
