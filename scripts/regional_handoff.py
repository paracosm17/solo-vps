"""Read-only comparison of two Coolify inventories with a separate owner mapping."""
from scripts import mcp_host, regional
from scripts.mcp_store import Refused, digest, match, need, now

PIN = r"[0-9a-f]{64}"
SCHEMA = "solo-vps.handoff.v1"


def check(catalog, before, after, plan, source_manifest, restored_manifest):
    regional.validate(catalog)
    regional.fields(plan, "schema before after catalog files old_fenced new_writes placements")
    need(plan["schema"] == SCHEMA and plan["before"] == digest(before)
         and plan["after"] == digest(after) and plan["catalog"] == digest(catalog), "CHECK_HANDOFF_PINS")
    need(plan["old_fenced"] is True and type(plan["new_writes"]) is bool, "FENCE_OLD_WRITER")
    for item in (before, after):
        regional.fields(item, "node host instance time version team local servers resources")
        need(item["version"] == "4.7.13" and type(item["time"]) is int and item["time"] > 0
             and match(PIN, item["instance"]) and match(PIN, item["host"])
             and type(item["team"]) is int and item["team"] == catalog["team"]
             and item["host"] == digest(catalog["nodes"][item["node"]]["host_key"]), "CHECK_HANDOFF")
        need(item["local"] in item["servers"] and all(match(regional.UID, k) for k in item["servers"])
             and regional.distinct(item["servers"]) and type(item["resources"]) is dict and item["resources"],
             "CHECK_INVENTORY")
    controller = regional.controller(catalog)
    need(catalog["nodes"][before["node"]]["role"] == "application"
         and after["node"] == controller and before["host"] != after["host"]
         and before["local"] != after["local"] and before["instance"] != after["instance"]
         and before["servers"] == [before["local"]]
         and after["local"] == catalog["nodes"][controller]["server"]
         and set(after["servers"]) == {n["server"] for n in catalog["nodes"].values() if n["role"] != "ingress"},
         "CHECK_CONTROLLER")
    need(before["time"] <= after["time"] <= now()+30 and now()-after["time"] <= 900, "REFRESH_OBSERVATION")
    need(before["resources"].keys() == after["resources"].keys() == plan["placements"].keys(), "RESOURCE_DRIFT")
    need(type(source_manifest) is dict and source_manifest.keys() == before["resources"].keys()
         and all(match(PIN, h) for h in source_manifest.values())
         and digest(source_manifest) == plan["files"] == digest(restored_manifest), "RESTORE_MISMATCH")
    networks, origins = {}, {}
    for key, route in plan["placements"].items():
        regional.fields(route, "policy node destination")
        alias = regional.choose(catalog, route["policy"], node=route["node"])
        node = catalog["nodes"][alias]
        chosen = regional.selection(catalog, route["policy"], alias)
        old, new = (i["resources"][key] for i in (before, after))
        for row in (old, new):
            regional.fields(row, "uuid server destination network shape")
            need(match(PIN, key) and match(PIN, row["shape"]) and match(regional.UID, row["uuid"])
                 and match(regional.UID, row["destination"]), "CHECK_RESOURCE")
        need(old["server"] == before["local"] and new["server"] == node["server"]
             and new["destination"] == route["destination"] == chosen["destination"]
             and new["network"] == node["networks"][chosen["destination"]]["name"]
             and new["shape"] == old["shape"], "PLACEMENT_DRIFT")
        origin = (alias, old["destination"])
        network = (alias, new["destination"])
        need(networks.setdefault(origin, network) == network and
             origins.setdefault(network, origin) == origin, "NETWORK_DRIFT")
    for item in (before, after):
        by_uuid, by_name = {}, {}
        for r in item["resources"].values():
            name = (r["server"], r["network"])
            uid = r["destination"]
            need(match("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", r["network"]) and
                 by_uuid.setdefault(uid, name) == name and by_name.setdefault(name, uid) == uid,
                 "NETWORK_DRIFT")
        need(regional.distinct([v["uuid"] for v in item["resources"].values()]), "RESOURCE_DRIFT")
    return dict(reason_code="INVENTORIES_MATCH", count=len(plan["placements"]),
                authority="NONE", route_change=False, evidence="PANEL_SNAPSHOTS_AND_OWNER_MANIFESTS",
                return_authorized=False, next="RECONCILE_WRITES" if plan["new_writes"] else "VERIFY_EXTERNAL_FENCES")


def action(store, stage, source=None, round_id=None):
    need(round_id is None or (stage in ("after", "verify") and
         match(r"[a-z][a-z0-9-]{0,23}", round_id)), "CHECK_ROUND")
    extra = "-" + round_id if round_id else ""
    need(store.exists("cluster.json"), "BIND_CLUSTER")
    c = regional.validate(store.get("cluster.json"))
    if stage == "verify":
        need(source is None)
        files = [store.get(k+".json") for k in ("before", "after"+extra, "handoff"+extra, "source-manifest", "restore-manifest"+extra)]
        need(all(files), "HANDOFF_REQUIRED")
        return check(c, *files)
    if stage == "before":
        need(source in c["nodes"] and c["nodes"][source]["role"] == "application", "CHOOSE_OLD_CONTROLLER")
        alias = source
    elif stage == "after":
        need(not source and store.exists("before.json"), "HANDOFF_REQUIRED")
        alias = regional.controller(c)
    else:
        raise Refused("INVALID_INPUT")
    n = c["nodes"][alias]
    need(not store.exists(stage+extra+".json"), "SNAPSHOT_EXISTS")
    row = mcp_host.probe(alias, store.get("panel.json") or {}, "inventory",
                         dict(team=c["team"]), n["host_key"])
    need(row["version"] == "4.7.13" and row["resources"], "CHECK_INVENTORY")
    row.update(node=alias, host=digest(n["host_key"]))
    if stage == "after":
        for name, node in c["nodes"].items():
            if node["role"] == "ingress":
                continue
            seen = mcp_host.probe(name, store.get("panel.json") or {}, "networks",
                                  node["networks"], node["host_key"])
            need(seen["observed"] == node["networks"] and abs(seen["time"] - now()) <= 60, "CHECK_NETWORK")
    store.put(stage+extra+".json", row)
    return dict(reason_code="CAPTURED", stage=stage, sha256=digest(row), count=len(row["resources"]),
                catalog=digest(c), authority="NONE")
