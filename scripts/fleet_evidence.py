"""Private owner exports -> closed, address-free facts. Never issue a network request."""
from pathlib import PurePosixPath
import re
import time

from scripts.existing_common import HEX, decode, digest, encode, read, require

SCOPE = "solo-vps.fleet-input.v1"
RECOVERED = ("ubuntu24-amd64-recovered-stable", "ubuntu26-amd64-recovered-stable",
             "debian13-amd64-recovered-stable")
OWNERS = {"edge": "network", "origin": "network", "tunnel": "network",
          "panel": "platform", "workloads": "coolify", "datasets": "backup", "releases": "application"}
GROUPS = ("inventory", "routes", "backups", "operations")
STATES = ("PASS", "FAIL", "UNKNOWN")
COPY_CLASSES = ("management", "edge", "origin", "panel", "postgresql", "roles", "redis",
                "sqlite", "files", "certificates", "applications")
CHECKS = {
    "inventory": ("host_keys", "distinct_hosts", "registration", "stable_receipt", "image",
                  "no_pending", "one_controller", "one_consumer", "edge_without_docker"),
    "routes": ("dns_only", "closed_origin", "panel_private", "reverse_ssh", "restricted_forward",
               "separate_proxy", "host_isolation", "unknown_sni_denied", "h2_421", "header_policy",
               "websocket", "one_label", "ticket_expiry", "withdrawal", "renewal", "tunnel_origin"),
    "backups": ("independent_copy", "separate_keys", "isolated_restore", "no_delivery", "single_writer"),
    "operations": ("legacy_cli", "ansible", "stable", "coolify", "ci", "renewal", "backup"),
}
ROUTES = ("passthrough", "guest", "wildcard", "exception", "panel", "webhook", "assets")
VERSIONS = ("reader", "root", "coolify", "proxy", "sentinel", "application_proxy", "edge_proxy")
MAX_AGE = 900
MAX_COPY_AGE = 86400



def exact(value, fields):
    require(isinstance(value, dict) and set(value) == set(fields), "SCHEMA_MISMATCH")


def number(value, low=0, high=10**10):
    require(type(value) is int and low <= value <= high, "INVALID_RANGE")
    return value


def token(value):
    require(isinstance(value, str) and HEX.fullmatch(value), "MISSING_BINDING")
    return value


def route_summary(routes):
    """Local registry contains routing names, but the observer receives counts and policy only."""
    require(isinstance(routes, list) and 0 < len(routes) <= 2048, "ROUTES_INCOMPLETE")
    counts = dict.fromkeys(ROUTES, 0)
    seen = {}
    for row in routes:
        exact(row, ("host", "kind", "path", "tls", "proxy_v2", "access", "transport", "checks"))
        name, kind, path = row["host"], row["kind"], row["path"]
        require(kind in ROUTES and isinstance(name, str) and len(name) <= 253, "UNSUPPORTED_ROUTE")
        wildcard = kind == "wildcard"
        require(wildcard == name.startswith("*."), "WILDCARD_SCOPE")
        labels = name.removeprefix("*.").split(".")
        require(len(labels) >= 2 and labels[-1].isalpha() and all(
            re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in labels), "INVALID_NAME")
        tunnel = kind in ("panel", "webhook", "assets")
        expected = ("tunnel" if tunnel else "reverse_ssh",
                    "edge" if kind == "exception" else "origin")
        require((row["transport"], row["tls"]) == expected and type(row["proxy_v2"]) is bool and
                (kind == "exception" or row["proxy_v2"] == (kind == "guest")), "ROUTE_POLICY")
        # Public previews and invitation windows are distinct owner policies.
        # access is bound into the independent expected digest, including the hostname.
        allowed = {"panel": ("owner",), "webhook": ("signed",), "assets": ("readonly",),
                   "wildcard": ("one_label_tickets", "one_label_public")}.get(kind, ("public",))
        require(row["access"] in allowed, "ACCESS_POLICY")
        if kind in ("assets", "webhook"):
            require(isinstance(path, str) and re.fullmatch(r"/[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*", path)
                    and not {".", ".."}.intersection(path.split("/")), "PATH_SCOPE")
        else:
            require(path == "/", "PATH_SCOPE")
        for (host, prefix), old in seen.items():
            if host == name:
                require(kind == old and kind in ("assets", "webhook") and
                        not (PurePosixPath(prefix).is_relative_to(path) or PurePosixPath(path).is_relative_to(prefix)),
                        "ROUTE_OVERLAP")
            for maybe, literal in ((name, host), (host, name)):
                if maybe.startswith("*."):
                    require(not literal.endswith(maybe[1:]), "ROUTE_OVERLAP")
                    if literal == maybe[2:]:
                        require("passthrough" in (kind, old), "ROUTE_OVERLAP")
        seen[name, path] = kind
        probes = row["checks"]
        exact(probes, ("certificate", "response", "denied", "trusted_hop"))
        require(all(v in STATES for v in probes.values()), "UNKNOWN_PROBE")
        counts[kind] += 1
    states = {v for r in routes for v in r["checks"].values()}
    return dict(counts=counts, policy=digest(encode(sorted(
        [{k: v for k, v in row.items() if k != "checks"} for row in routes], key=encode))),
                verified="FAIL" if "FAIL" in states else "UNKNOWN" if "UNKNOWN" in states else "PASS")


def header(entry, group, public):
    extra = {"inventory": ("versions", "projects", "applications", "platform", "owners", "expected_routes", "policy"),
             "routes": ("routes",), "backups": ("copies",), "operations": ()}[group]
    exact(entry, ("schema", "group", "pair", "generation", "observed", "source", "coverage", "checks", *extra))
    require(entry["schema"] == SCOPE and entry["group"] == group and entry["source"] in ("REPORTED", "SIMULATED")
            and entry["coverage"] in ("COMPLETE", "PARTIAL", "QUOTA", "DENIED", "UNKNOWN"), "SCHEMA_MISMATCH")
    token(entry["pair"])
    token(entry["generation"])
    number(entry["observed"], 1)
    checks = entry["checks"]
    exact(checks, CHECKS[group])
    require(all(v in STATES for v in checks.values()), "UNKNOWN_PROBE")
    if group == "inventory":
        exact(entry["versions"], VERSIONS)
        require(all(isinstance(v, str) and re.fullmatch(r"(?:[0-9]{1,5}\.){2}[0-9]{1,5}|UNKNOWN", v)
                    for v in entry["versions"].values()), "VERSION_UNKNOWN")
        require(entry["platform"] in RECOVERED and entry["owners"] == OWNERS,
                "PROFILE_UNSUPPORTED")
        token(entry["policy"])
        exact(entry["expected_routes"], ROUTES)
        for n in entry["expected_routes"].values():
            number(n, 0, 2048)
        number(entry["projects"], 1, 10000)
        number(entry["applications"], 1, 100000)
    elif group == "routes" and public:
        report = entry["routes"]
        exact(report, ("counts", "verified", "policy"))
        token(report["policy"])
        exact(report["counts"], ROUTES)
        require(report["verified"] in STATES and sum(number(n, 0, 2048)
                for n in report["counts"].values()) <= 2048, "INVALID_RANGE")
    elif group == "backups":
        exact(entry["copies"], COPY_CLASSES)
        for item in entry["copies"].values():
            if public:
                exact(item, ("captured", "restored", "proof"))
                require(item["proof"] in STATES, "UNKNOWN_COPY")
            else:
                exact(item, ("captured", "restored", "snapshot", "external", "isolated", "verified"))
                for key in ("snapshot", "external", "isolated"):
                    if item[key] is not None:
                        token(item[key])
                require(item["verified"] in STATES, "UNKNOWN_COPY")
            for field in ("captured", "restored"):
                number(item[field])


def adapt(folder):
    result = {}
    for group in GROUPS:
        entry = decode(read(folder / (group + ".json"), 2**21))
        header(entry, group, False)
        if group == "routes":
            entry["routes"] = route_summary(entry["routes"])
        if group == "backups":
            for name, row in entry["copies"].items():
                values = {row[k] for k in ("snapshot", "external", "isolated")}
                proof = ("FAIL" if len(values - {None}) > 1 or row["verified"] == "FAIL"
                         else "UNKNOWN" if None in values else row["verified"])
                entry["copies"][name] = dict(captured=row["captured"], restored=row["restored"], proof=proof)
        result[group] = entry
    return result


def evaluate(data, now=None):
    now = int(time.time()) if now is None else now
    exact(data, GROUPS)
    gaps = []
    age = {}
    for group in GROUPS:
        row = data[group]
        header(row, group, True)
        age[group] = now - row["observed"]
        if not 0 <= age[group] <= MAX_AGE:
            gaps.append(group + (".future" if age[group] < 0 else ".stale"))
        if row["coverage"] != "COMPLETE":
            gaps.append(group + "." + row["coverage"])
        gaps.extend(group + "." + k + "." + v for k, v in row["checks"].items() if v != "PASS")
    for key in ("pair", "generation", "source"):
        require(len({row[key] for row in data.values()}) == 1, "MIXED_GENERATION")
    inventory = data["inventory"]
    versions = inventory["versions"]
    if ("UNKNOWN" in versions.values() or not re.fullmatch(r"4\.7\.[0-9]{2,5}", versions["coolify"])
            or int(versions["coolify"][4:]) <= 11):
        gaps.append("inventory.version")
    routes = data["routes"]["routes"]
    if routes["verified"] != "PASS":
        gaps.append("routes.probes." + routes["verified"])
    if (routes["counts"]["panel"] != 1 or not routes["counts"]["passthrough"]
            or routes["counts"] != inventory["expected_routes"] or routes["policy"] != inventory["policy"]):
        gaps.append("routes.inventory.FAIL")
    copies = data["backups"]["copies"]
    for name, row in copies.items():
        code = row["proof"]
        if code == "PASS":
            if not 0 < row["captured"] <= row["restored"] <= data["backups"]["observed"]:
                code = "UNKNOWN"
            elif now - row["captured"] > MAX_COPY_AGE:
                code = "stale"
        if code != "PASS":
            gaps.append("backups." + name + "." + code)
    baseline = digest(encode([inventory["pair"], inventory["platform"], inventory["owners"],
                              versions, routes["policy"], routes["counts"], inventory["projects"], inventory["applications"]]))
    return dict(source=inventory["source"], age_seconds=age, versions=versions, owners=OWNERS,
                projects=inventory["projects"], applications=inventory["applications"],
                routes=routes["counts"], backup_total=len(copies),
                backup_checks=len(copies)-sum(k.count(".") == 2 and k.split(".")[1] in copies
                                               for k in gaps if k.startswith("backups.")), gaps=sorted(gaps),
                baseline=baseline, plan_id=digest(encode(data)))
