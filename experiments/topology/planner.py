"""P0. Synthetic snapshots only. No host or provider adapters."""
import hashlib
import json
import re
import sys

LIMIT = 65536
QUALIFIED = "fixture-v1"
GUIDE = {"version": 1, "agents": "/etc/solo-vps/AGENTS.md", "infra": "/etc/solo-vps/INFRA.md"}
POLICIES = {"direct", "cf_proxy", "tunnel_ingress", "tunnel_prod"}
PROOFS = set(("origin_tls renewal ownership wildcard_san dns01 one_label dedicated_zone "
              "edge_wildcard zone_mtls source_filter connector route_binding access "
              "signed_webhook split_addresses shared_sni_acl authority_isolation").split())


class Blocked(Exception):
    pass


def need(ok, reason="INVALID_INPUT"):
    if not ok:
        raise Blocked(reason)


def fields(obj, names):
    need(type(obj) is dict and set(obj) == set(names.split()))


def label(value):
    need(type(value) is str and re.fullmatch("[a-z][a-z0-9-]{0,30}", value))
    return value


def unique(items):
    result = {}
    for key, value in items:
        need(key not in result)
        result[key] = value
    return result


def depth(value, level=1):
    if isinstance(value, (list, dict)):
        need(level <= 12)
        for child in value.values() if isinstance(value, dict) else value:
            depth(child, level + 1)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def response(outcome, reason, action, count=0, **extra):
    return dict(schema="solo-vps.plan.v1", outcome=outcome, reason=reason,
                next=action, changes=count, mutation="NONE", **extra)


def routes(rows, prod, controller, mode):
    need(type(rows) is list)
    result = {}
    for row in rows:
        fields(row, "kind name policy service target")
        name = row["name"]
        need(type(name) is str and name.isascii())
        name = name.lower().removesuffix(".")
        wild = row["kind"] == "wildcard"
        need(row["kind"] in ("exact", "wildcard") and wild == name.startswith("*."))
        base = name.removeprefix("*.")
        need(not re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", base.split(".")[-1]), "INVALID_NAME")
        need(len(name) <= 253 and "." in base and all(
            re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in base.split(".")), "INVALID_NAME")
        target, policy, service = row["target"], row["policy"], row["service"]
        need(label(target) in prod and type(policy) is str and policy in POLICIES, "ROUTE_INVALID")
        need(mode == "mini" or policy != "tunnel_ingress", "NO_INGRESS")
        need(service in ("panel", "webhook", "app", "demo", "acceptance"))
        if wild:
            need(service in ("demo", "acceptance"), "WILDCARD_SCOPE")
        if service in ("panel", "webhook"):
            need(policy == "tunnel_prod" and (service != "panel" or target == controller),
                 "CONTROL_EXPOSURE")
        need(name not in result, "NAME_CONFLICT")
        result[name] = dict(row, name=name)
    for name in result:
        if name.startswith("*."):
            apex = result.get(name[2:])
            need(not apex or all(apex[key] == result[name][key] for key in ("target", "policy")),
                 "NAME_CONFLICT")
            need(not any(other != name and other.endswith(name[1:])
                         for other in result), "NAME_CONFLICT")
    return result


def protections(table, evidence):
    by_node = {}
    policies = set()
    for row in table.values():
        proofs = evidence[row["name"]]
        policy = row["policy"]
        policies.add(policy)
        by_node.setdefault(row["target"], set()).add(policy)
        required = {"origin_tls", "renewal", "ownership"}
        if row["kind"] == "wildcard":
            required |= {"wildcard_san", "dns01", "one_label", "dedicated_zone"}
            if policy != "direct":
                required.add("edge_wildcard")
        if policy == "cf_proxy":
            required |= {"zone_mtls", "source_filter"}
        if policy.startswith("tunnel_"):
            required |= {"connector", "route_binding"}
        if row["service"] in ("panel", "webhook"):
            required.add("access" if row["service"] == "panel" else "signed_webhook")
        need(required <= proofs, "PROOF_REQUIRED")
    if {"direct", "cf_proxy"} <= policies:
        need(any(all(proof in evidence[name] for name, route in table.items()
                     if route["policy"] in ("direct", "cf_proxy"))
                 for proof in ("split_addresses", "shared_sni_acl")), "SHARED_IP")
    if any(len(group) > 1 for group in by_node.values()):
        need(all("authority_isolation" in evidence[name] for name, route in table.items()
                 if len(by_node[route["target"]]) > 1), "MIXED_BACKEND")


def plan(doc):
    fields(doc, "schema mode prod ingress controller routes observations require_restore")
    need(type(doc["require_restore"]) is bool)
    need(type(doc["schema"]) is int and doc["schema"] == 1, "SCHEMA_UNSUPPORTED")
    mode, ingress, controller = doc["mode"], doc["ingress"], label(doc["controller"])
    need(type(doc["prod"]) is list)
    prod = sorted(label(item) for item in doc["prod"])
    need(len(set(prod)) == len(prod) and controller in prod, "ROLE_CONFLICT")
    need((mode == "single" and ingress is None and len(prod) == 1)
         or (mode == "mini" and label(ingress) not in prod), "ROLE_CONFLICT")
    roles = {node: "controller" if node == controller else "prod" for node in prod}
    if ingress:
        roles[ingress] = "ingress"
    desired = routes(doc["routes"], prod, controller, mode)
    obs = doc["observations"]
    need(obs != [], "OBSERVATION_REQUIRED")
    fields(obs, "generation as_of observed expires version nodes current evidence backup active")
    for key in ("generation", "as_of", "observed", "expires"):
        need(type(obs[key]) is int and 0 <= obs[key] < 2**63)
    need(obs["observed"] <= obs["as_of"] < obs["expires"], "STALE")
    need(obs["version"] == QUALIFIED, "VERSION_UNKNOWN")
    need(obs["active"] is False, "BUSY")
    need(obs["backup"] in ("optional", "verified", "missing", "upload_only", "expired"))
    need(obs["backup"] == "verified" or
         (not doc["require_restore"] and obs["backup"] == "optional"), "RESTORE_REQUIRED")
    nodes = obs["nodes"]
    need(type(nodes) is dict and set(nodes) == set(roles), "BINDING_UNKNOWN")
    for node, row in nodes.items():
        fields(row, "machine pin expected_machine expected_pin role")
        need(row["role"] == roles[node] and label(row["machine"]) == row["expected_machine"]
             and label(row["pin"]) == row["expected_pin"], "BINDING_CHANGED")
    for key in ("machine", "pin"):
        need(len({row[key] for row in nodes.values()}) == len(nodes), "DUPLICATE_ID")
    current = routes(obs["current"], prod, controller, mode)
    need(current.keys() <= desired.keys(), "REMOVAL_UNSUPPORTED")
    for name, old in current.items():
        need(old["policy"] == desired[name]["policy"], "POLICY_CHANGE_UNSUPPORTED")
    evidence = obs["evidence"]
    need(type(evidence) is dict and evidence.keys() == desired.keys(), "MISSING_EVIDENCE")
    verified, bindings = {}, {}
    for name in sorted(evidence):
        item = evidence[name]
        fields(item, "owner revision proofs")
        need(item["owner"] == "managed", "OWNER_CONFLICT")
        need(type(item["revision"]) is int and item["revision"] > 0)
        values = item["proofs"]
        need(type(values) is list and all(type(x) is str for x in values))
        proofs = set(values)
        need(proofs <= PROOFS and len(proofs) == len(values), "INVALID_PROOF")
        verified[name] = proofs
        bindings[name] = dict(item, proofs=sorted(proofs))
    protections(current, verified)
    protections(desired, verified)
    delta = [row for key, row in sorted(desired.items()) if current.get(key) != row]
    normalized = dict(doc, prod=prod, routes=desired, observations=dict(
        obs, current=current, evidence=bindings, as_of=None))
    fingerprint = hashlib.sha256(encode([QUALIFIED, normalized, delta]).encode()).hexdigest()
    return response("SUCCESS" if delta else "NO_OP", "SIMULATION", "REVIEW_PLAN" if delta else "NONE",
                    len(delta), simulation_id=fingerprint, guide=GUIDE), set(roles.values())


def preview(roles):
    lines = {"ingress": "TLS routing only. No Docker or Coolify.",
             "controller": "Application host and Coolify controller. Check reservations.",
             "prod": "Application host managed by the Coolify controller."}
    return {"AGENTS.md": "Solo VPS v1 guide https://github.com/paracosm17/solo-vps | Read /etc/solo-vps/INFRA.md. Check live solo-vps status --json on the operator station. Ansible owns hosts. Coolify owns apps. No permissions granted.",
            "INFRA.md": {role: lines[role] for role in sorted(roles)}}


def evaluate(raw, argv):
    try:
        need(argv in ([], ["--preview"]), "OFFLINE_ONLY")
        need(len(raw) <= LIMIT)
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        depth(doc)
        result, roles = plan(doc)
        if argv:
            result["preview"] = preview(roles)
        code = 0
    except Blocked as exc:
        reason = str(exc)
        result = response("BLOCKED", reason, "SUPPLY_SNAPSHOT" if reason in
                          ("OBSERVATION_REQUIRED", "STALE") else "REVIEW_INPUT")
        code = 2
    except (ValueError, RecursionError):
        result, code = response("BLOCKED", "INVALID_INPUT", "REVIEW_INPUT"), 2
    except Exception:
        result, code = response("FAILED", "INTERNAL", "STOP"), 1
    line = encode(result)
    if len(line) >= 1024:
        return encode(response("FAILED", "OUTPUT_LIMIT", "STOP")), 1
    return line, code


if __name__ == "__main__":
    output, exit_code = evaluate(sys.stdin.buffer.read(LIMIT + 1), sys.argv[1:])
    print(output)
    sys.exit(exit_code)
