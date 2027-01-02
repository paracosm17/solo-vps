"""Owner-provided placement constraints. No discovery, defaults or implicit migration."""
import base64
import ipaddress
from concurrent.futures import ThreadPoolExecutor

from scripts.mcp_store import LABEL, UID, digest, match, need, now, public

SCHEMA = "solo-vps.regional.v1"
REGION = "[A-Z]{2}"
MODE = ("site", "poll")
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def fields(row, keys):
    need(type(row) is dict and row.keys() == set(keys.split()), "CHECK_CATALOG")


def distinct(items):
    return len(items) == len(set(items))


def labels(items, pattern=LABEL):
    need(type(items) is list and items and all(match(pattern, x) for x in items)
         and distinct(items), "CHECK_CATALOG")


def validate(c):
    fields(c, "schema team nodes stores policies")
    need(c["schema"] == SCHEMA and type(c["team"]) is int and c["team"] >= 0, "CHECK_CATALOG")
    nodes, stores, policies = (c[k] for k in ("nodes", "stores", "policies"))
    for mapping in (nodes, stores, policies):
        need(type(mapping) is dict and 1 <= len(mapping) <= 64, "CHECK_CATALOG")
        labels(list(mapping))
    need(all(match(REGION, r) for r in stores.values()), "CHECK_CATALOG")
    roles = []
    for n in nodes.values():
        role = n["role"]
        roles.append(role)
        need(role in ("ingress", "controller", "application"), "BLOCK_HOST_ROLE")
        keys = "role region host_key"
        if role != "ingress":
            keys += " server destination networks"
            if "extra_destinations" in n:
                keys += " extra_destinations"
                labels(n["extra_destinations"], UID)
            destinations = [n["destination"], *n.get("extra_destinations", [])]
            networks = n["networks"]
            need(type(networks) is dict and networks.keys() == set(destinations), "CHECK_NETWORK")
            for net in networks.values():
                fields(net, "name id")
                need(match("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", net["name"]) and
                     net["name"] not in ("host", "bridge", "none") and
                     match("[a-f0-9]{64}", net["id"]), "CHECK_NETWORK")
            for field in ("name", "id"):
                need(distinct([network[field] for network in networks.values()]), "DUPLICATE_NETWORK")
            need(all(match(UID, n[k]) for k in ("server", "destination")), "CHECK_BINDING")
        if role == "application":
            keys += " ip port login key key_sha256 transport"
            if "server_role" in n:
                keys += " server_role"
                need(n["server_role"] in ("deployment", "both"), "CHECK_SERVER_ROLE")
            if n["transport"] == "nat":
                keys += " relay"
                relay = n["relay"]
                fields(relay, "login interface panel_ip")
                need(match("solo-peer-[a-z0-9]{1,16}", relay["login"]) and
                     match("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", relay["interface"])
                     and relay["panel_ip"] != n["ip"] and type(n["port"]) is int and n["port"] > 1023
                     and any(ipaddress.IPv4Address(relay["panel_ip"]) in net for net in PRIVATE)
                     and str(ipaddress.IPv4Address(relay["panel_ip"])) == relay["panel_ip"], "CHECK_RELAY")
            else:
                need(n["transport"] == "direct", "CHECK_TRANSPORT")
            need(match("[a-f0-9]{64}", n["key_sha256"]), "CHECK_BINDING")
            need(match(UID, n["key"]) and match("[a-z_][a-z0-9_-]{0,30}", n["login"]), "CHECK_BINDING")
            address = ipaddress.IPv4Address(n["ip"])
            need(str(address) == n["ip"] and any(address in net for net in PRIVATE)
                 and type(n["port"]) is int and 1 <= n["port"] <= 65535, "PRIVATE_ENDPOINT_REQUIRED")
        fields(n, keys)
        need(match(REGION, n["region"]), "CHECK_REGION")
        key = public(n["host_key"].encode("ascii"))
        raw = base64.b64decode(key.split()[1], validate=True)
        need(key == n["host_key"] and any(raw[-32:]), "CHECK_SSH_PIN")
    need(roles.count("controller") == roles.count("ingress") == 1, "CHECK_ROLES")
    for field in ("host_key", "server", "destination", "key", "key_sha256", "ip"):
        need(distinct([n[field] for n in nodes.values() if field in n]), "DUPLICATE_NODE")
    pools = {alias: [n["destination"], *n.get("extra_destinations", [])]
             for alias, n in nodes.items() if n["role"] != "ingress"}
    need(distinct([d for group in pools.values() for d in group]), "DUPLICATE_DESTINATION")
    relays = [n for n in nodes.values() if "relay" in n]
    need(distinct([n["port"] for n in relays]) and
         distinct([n["relay"]["login"] for n in relays]), "DUPLICATE_RELAY")
    for rules in policies.values():
        fields(rules, "mode nodes regions backup_regions store" +
               (" destinations" if "destinations" in rules else ""))
        need(rules["mode"] in (*MODE, "managed"), "CHECK_MODE")
        labels(rules["nodes"])
        for k in ("regions", "backup_regions"):
            labels(rules[k], REGION)
        need(rules["store"] in stores and stores[rules["store"]] in rules["backup_regions"],
             "BLOCK_BACKUP_REGION")
        need(all(alias in nodes and nodes[alias]["role"] != "ingress"
                 and nodes[alias]["region"] in rules["regions"] for alias in rules["nodes"]),
             "BLOCK_PLACEMENT")
        if "destinations" in rules:
            mapping = rules["destinations"]
            need(type(mapping) is dict and mapping.keys() == set(rules["nodes"]) and
                 all(value in pools[name] for name, value in mapping.items()), "CHECK_DESTINATION")
        else:
            need(all(len(pools[name]) == 1 for name in rules["nodes"]), "CHOOSE_DESTINATION")
    return c


def controller(c):
    return next(alias for alias, n in c["nodes"].items() if n["role"] == "controller")


def policy(c, workload):
    need(workload in c["policies"], "BLOCK_PLACEMENT")
    return c["policies"][workload]


def choose(c, workload, region=None, node=None):
    records = policy(validate(c), workload)
    names = [name for name in records["nodes"] if (node is None or node == name)
             and (region is None or region == c["nodes"][name]["region"])]
    need(names, "BLOCK_PLACEMENT")
    need(len(names) == 1, "CHOOSE_NODE")
    return names[0]


def selection(c, workload, name):
    n = c["nodes"][choose(c, workload, node=name)]
    rules = policy(c, workload)
    return dict(node=name, region=n["region"], server=n["server"], destination=rules.get("destinations", {}).get(name, n["destination"]),
                regions=rules["regions"], mode=rules["mode"], ssh=controller(c),
                backup_store=rules["store"], backup_region=c["stores"][rules["store"]],
                catalog=digest(c))


def resolve(store, profile, region=None, node=None):
    """Keep the original single-host path independent from regional credentials."""
    if not profile.get("catalog"):
        need(region is None and node is None and not store.exists("cluster.json"), "BIND_CLUSTER")
        return profile
    c = validate(store.get("cluster.json"))
    need(digest(c) == profile["catalog"], "CATALOG_CHANGED")
    binding = store.get("binding")
    if binding:
        need(binding.get("node") and binding["catalog"] == digest(c), "CHECK_BINDING")
        assigned = binding["node"]
        need((node is None or node == assigned) and
             (region is None or region == c["nodes"][assigned]["region"]), "MIGRATION_REQUIRED")
        node = assigned
    if node is None and region is None:
        node = profile["node"]
    selected = choose(c, profile["name"], region, node)
    return dict(profile, **selection(c, profile["name"], selected), cluster=c)


def binding(p, uuid):
    row = dict(uuid=uuid)
    if p.get("catalog"):
        row.update(node=p["node"], catalog=p["catalog"])
    return row


def options(c, name):
    rules = policy(c, name)
    return dict(workload=name, mode=rules["mode"], choices=[
        dict(node=a, region=c["nodes"][a]["region"]) for a in rules["nodes"]],
        backup_store=rules["store"], backup_region=c["stores"][rules["store"]],
        policy_source="OWNER", backup_verified=False)


def report(c, live=False, name=None, profile=None):
    validate(c)
    from scripts import mcp_host

    def inspect(pair):
        alias, n = pair
        row = dict(node=alias, region=n["region"], role=n["role"], status="DECLARED")
        if live:
            try:
                row.update(mcp_host.sample(alias, n, profile or {}))
                row["status"] = "OBSERVED"
            except Exception:
                row["status"] = "UNAVAILABLE"
        return row

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(inspect, c["nodes"].items()))
    finished = now()
    for i, row in enumerate(rows):
        if row["status"] == "OBSERVED" and abs(row["time"] - finished) > 60:
            rows[i] = dict(node=row["node"], region=row["region"], role=row["role"], status="STALE")
    complete = live and all(r["status"] == "OBSERVED" for r in rows)
    return dict(schema=SCHEMA, authority="NONE", catalog=digest(c), nodes=rows,
                placement=options(c, name) if name else None, live_probe=live,
                reason_code=("OBSERVED" if complete else "PARTIAL") if live else "DECLARED",
                observed=finished if live else None, deploy_verified=False)
