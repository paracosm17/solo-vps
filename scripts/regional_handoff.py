"""Read-only comparison of Coolify inventories with a separate owner mapping."""
import hashlib

from scripts import mcp_host, regional
from scripts.mcp_store import Refused, decode, digest, match, need, now

PIN = r"[0-9a-f]{64}"
SCHEMA = "solo-vps.handoff.v1"
PILOT_SCHEMA = "solo-vps.handoff.v2"
PILOT_FILE = "inventory-pilot.json"


def _pilot_row(catalog, prior):
    regional.fields(prior, "instance time version team local servers resources")
    local = catalog["nodes"][regional.controller(catalog)]["server"]
    need(prior["version"] == "4.7.13" and type(prior["team"]) is int and prior["team"] == catalog["team"]
         and match(PIN, prior["instance"]) and type(prior["time"]) is int and prior["time"] > 0
         and prior["local"] == local and type(prior["servers"]) is list and len(prior["servers"]) == 2
         and all(match(regional.UID, s) for s in prior["servers"]), "CHECK_PILOT_CONTROLLER")
    need(type(prior["resources"]) is dict and len(prior["resources"]) == 1, "CHECK_PILOT")
    key, row = next(iter(prior["resources"].items()))
    regional.fields(row, "uuid server destination network shape")
    need(match(PIN, key) and match(PIN, row["shape"]) and match(regional.UID, row["uuid"])
         and match(regional.UID, row["destination"]) and match(regional.UID, row["server"])
         and set(prior["servers"]) == {local, row["server"]}
         and any(n["role"] == "application" and n["server"] == row["server"]
                 and row["destination"] in n["networks"]
                 and n["networks"][row["destination"]]["name"] == row["network"]
                 for n in catalog["nodes"].values()), "CHECK_PILOT")
    return key, row


def _pilot(catalog, before, after, plan, raw, expected):
    """Pin the exact prior target inventory, including its original serialization."""
    spec = plan["pilot"]
    regional.fields(spec, "sha256 key node policy")
    need(match(PIN, expected) and type(raw) is bytes and
         hashlib.sha256(raw).hexdigest() == expected == spec["sha256"], "CHECK_PILOT_PIN")
    prior = decode(raw)
    key, row = _pilot_row(catalog, prior)
    alias = spec["node"]
    need(match(regional.LABEL, alias) and alias in catalog["nodes"] and alias != before["node"]
         and match(regional.LABEL, spec["policy"]) and key == spec["key"], "CHECK_PILOT")
    node = catalog["nodes"][alias]
    need(node["role"] == "application" and len(after["servers"]) == 3
         and before["local"] not in after["servers"] and prior["instance"] == after["instance"]
         and prior["time"] <= before["time"], "CHECK_PILOT_CONTROLLER")
    need(key not in before["resources"] and after["resources"].get(key) == row, "PILOT_DRIFT")
    placement = regional.selection(catalog, spec["policy"], alias)
    need(placement["mode"] == "site" and row["server"] == node["server"]
         and row["destination"] == placement["destination"]
         and all(type(r) is dict and r.get("uuid") != row["uuid"]
                 for r in before["resources"].values()), "PILOT_DRIFT")
    return key


def check(catalog, before, after, plan, source_manifest, restored_manifest, *, pilot=None, pilot_sha256=None):
    regional.validate(catalog)
    preserve = pilot_sha256 is not None
    need((pilot is not None) == preserve, "CHECK_PILOT_PIN")
    regional.fields(plan, "schema before after catalog files old_fenced new_writes placements" +
                    (" pilot" if preserve else ""))
    need(plan["schema"] == (PILOT_SCHEMA if preserve else SCHEMA) and plan["before"] == digest(before)
         and plan["after"] == digest(after) and plan["catalog"] == digest(catalog), "CHECK_HANDOFF_PINS")
    need(plan["old_fenced"] is True and type(plan["new_writes"]) is bool, "FENCE_OLD_WRITER")
    for item in (before, after):
        regional.fields(item, "node host instance time version team local servers resources")
        need(item["version"] == "4.7.13" and type(item["time"]) is int and item["time"] > 0
             and match(PIN, item["instance"]) and match(PIN, item["host"])
             and type(item["team"]) is int and item["team"] == catalog["team"]
             and item["host"] == digest(catalog["nodes"][item["node"]]["host_key"]), "CHECK_HANDOFF")
        need(type(item["servers"]) is list and item["local"] in item["servers"]
             and all(match(regional.UID, k) for k in item["servers"])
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
    retained = {_pilot(catalog, before, after, plan, pilot, pilot_sha256)} if preserve else set()
    need(type(plan["placements"]) is dict and before["resources"].keys() == plan["placements"].keys()
         and after["resources"].keys() == before["resources"].keys() | retained, "RESOURCE_DRIFT")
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
    result = dict(reason_code="INVENTORIES_MATCH", count=len(plan["placements"]),
                  authority="NONE", route_change=False, evidence="PANEL_SNAPSHOTS_AND_OWNER_MANIFESTS",
                  return_authorized=False, next="RECONCILE_WRITES" if plan["new_writes"] else "VERIFY_EXTERNAL_FENCES")
    if preserve:
        result.update(reason_code="INVENTORIES_MATCH_WITH_PILOT", preserved=1,
                      after_total=len(after["resources"]), pilot_sha256=pilot_sha256,
                      pilot_evidence="PINNED_PANEL_METADATA_ONLY", plan_sha256=digest(plan))
    return result


def action(store, stage, source=None, round_id=None, pilot_sha256=None):
    need(pilot_sha256 is None or (stage == "verify" and match(PIN, pilot_sha256)), "CHECK_PILOT_PIN")
    need(round_id is None or (stage in ("after", "verify") and
         match(r"[a-z][a-z0-9-]{0,23}", round_id)), "CHECK_ROUND")
    extra = "-" + round_id if round_id else ""
    need(store.exists("cluster.json"), "BIND_CLUSTER")
    c = regional.validate(store.get("cluster.json"))
    if stage == "verify":
        need(source is None)
        need(pilot_sha256 is not None or not (store.exists(PILOT_FILE) or store.exists("preserve"+extra+".json")),
             "CHECK_PILOT_PIN")
        plan = "preserve" if pilot_sha256 else "handoff"
        files = [store.get(k+".json") for k in ("before", "after"+extra, plan+extra, "source-manifest", "restore-manifest"+extra)]
        need(all(files), "HANDOFF_REQUIRED")
        if pilot_sha256:
            need(store.exists(PILOT_FILE), "CHECK_PILOT_PIN")
            return check(c, *files, pilot=store.read(PILOT_FILE), pilot_sha256=pilot_sha256)
        return check(c, *files)
    if stage == "pilot":
        need(source is None and not store.exists("before.json"), "CHECK_PILOT")
        alias = regional.controller(c)
    elif stage == "before":
        need(source in c["nodes"] and c["nodes"][source]["role"] == "application", "CHOOSE_OLD_CONTROLLER")
        alias = source
    elif stage == "after":
        need(not source and store.exists("before.json"), "HANDOFF_REQUIRED")
        alias = regional.controller(c)
    else:
        raise Refused("INVALID_INPUT")
    n = c["nodes"][alias]
    output = PILOT_FILE if stage == "pilot" else stage+extra+".json"
    need(not store.exists(output), "SNAPSHOT_EXISTS")
    row = mcp_host.probe(alias, store.get("panel.json") or {}, "inventory",
                         dict(team=c["team"]), n["host_key"])
    need(row["version"] == "4.7.13" and row["resources"], "CHECK_INVENTORY")
    if stage == "pilot":
        _pilot_row(c, row)
        need(abs(row["time"] - now()) <= 60, "REFRESH_OBSERVATION")
    else:
        row.update(node=alias, host=digest(n["host_key"]))
    if stage == "after":
        for name, node in c["nodes"].items():
            if node["role"] == "ingress":
                continue
            seen = mcp_host.probe(name, store.get("panel.json") or {}, "networks",
                                  node["networks"], node["host_key"])
            need(seen["observed"] == node["networks"] and abs(seen["time"] - now()) <= 60, "CHECK_NETWORK")
    store.put(output, row)
    return dict(reason_code="CAPTURED", stage=stage, sha256=digest(row), count=len(row["resources"]),
                catalog=digest(c), authority="NONE")
