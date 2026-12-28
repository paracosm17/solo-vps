"""Typed, local placement observations. Never store a credential or grant authority."""
from scripts.existing_common import HEX, digest, encode, require
from scripts.node_inventory import inventory, pin

REQUEST = "solo-vps.placement.v1"
HOST = "solo-vps.capacity.v1"
VIEW = "solo-vps.placement-view.v1"
LIFETIME = 900
DIM = ("cpu_m", "ram_mib", "disk_mib")
LIMITS = {"cpu_m": 16_384_000, "ram_mib": 1 << 32, "disk_mib": 1 << 44}
MONEY = 10**12
# Owner evidence: one exact inventory and one generation. Addresses and pins never leave it.
CURRENT = ("controller", "worker")


def exact(item, fields, reason="INVALID_OBSERVATION"):
    require(type(item) is dict and set(item) == set(fields), reason)
    return item


def number(value, high, low=0, reason="INVALID_NUMBER"):
    require(type(value) is int and low <= value <= high, reason)
    return value


def generation(value):
    require(isinstance(value, str) and HEX.fullmatch(value) and value != "0" * 64, "ROUND_REQUIRED")
    return value


def identity(spec, key):
    return digest(encode([VIEW, generation(key), spec]))


def host_id(fingerprint, key):
    return digest(encode([HOST, generation(key), fingerprint]))


def resources(row, *, positive=False):
    exact(row, DIM, "RESOURCE_SHAPE")
    for name, cap in LIMITS.items():
        number(row[name], cap, int(positive), "RESOURCE_RANGE")
    return row


def bundle(total, available):
    resources(total, positive=True)
    resources(available)
    require(all(available[k] <= total[k] for k in DIM), "INVALID_CAPACITY")
    return dict(total=total, available=available)


def observation(when, first, now):
    number(when, 1 << 40, 1)
    require(when <= now, "FUTURE_READING")
    require(first <= when and now - when < LIFETIME, "STALE_READING")


def projection(spec, nodes, rows, key, now):
    """Only called on a successful, explicitly requested round of nodes status."""
    require(set(nodes) == {v["name"] for v in rows} and len(rows) == len(nodes), "INVENTORY_DRIFT")
    states = {}
    for row in rows:
        name = row["name"]
        role = nodes[name]["role"]
        require(role == row["role"] and row["cluster"] == nodes[name]["cluster"], "INVENTORY_DRIFT")
        if role in CURRENT:
            ready = "CONTROLLER" if role == "controller" else "REGISTERED"
            status = row["panel"]
            require(status == ready or (role == "worker" and status == "ABSENT"), "PANEL_PENDING")
            states[name] = status if status == "ABSENT" or (
                row.get("usable") is True and row.get("reachable") is True) else "UNAVAILABLE"
    return dict(schema=VIEW, source="COOLIFY", round=key, inventory=identity(spec, key), observed=now,
                states=states)


def zero():
    return dict.fromkeys(DIM, 0)


def create(spec, key, now):
    """Offer an incomplete template. The operator must supply every permission and estimate."""
    nodes = inventory(spec)
    key = generation(key)
    policy = dict(current=None, clusters=sorted({n["cluster"] for n in nodes.values()}),
                  allow_controller=False, workload=zero(), resident_in_sample=zero(), growth=zero(), reserve=zero(),
                  probe="https", vantage=None, timeout_ms=None, limit_ms=None,
                  currency=None, budget=None, transfer_gib=None, minimum_saving=None)
    states, hosts = {}, {}
    for name, node in sorted(nodes.items()):
        role = node["role"]
        row = dict(role=role, cluster=node["cluster"], fixed=None)
        if role != "ingress":
            row.update(included_gib=None, overage=None)
        if role in CURRENT:
            states[name] = "UNKNOWN"
            row.update(review="UNKNOWN", reviewed=None, timing=None)
        if role == "planned":
            row.update(forecast=None)
        hosts[name] = row
    review = dict(schema=VIEW, source="OWNER", round=key, inventory=identity(spec, key),
                  observed=None, states=states)
    return dict(schema=REQUEST, round=key, created=now, inventory=identity(spec, key),
                policy=policy, hosts=hosts, panel=review)


def capacity(row, node, key, start, now):
    exact(row, ("schema", "round", "host", "observed", "seconds", "samples", "total", "available", "scope"),
          "INVALID_SAMPLE")
    require(row["schema"] == HOST and row["round"] == key and node["role"] in CURRENT, "MIXED_ROUND")
    require(row["host"] == host_id(pin(node), key), "WRONG_HOST")
    number(row["seconds"], 120, 5)
    require(row["scope"] == "ONE_LOCAL_FILESYSTEM" and type(row["samples"]) is int
            and row["samples"] == row["seconds"] + 1, "PARTIAL_SAMPLE")
    observation(row["observed"], start, now)
    require(row["observed"] - row["seconds"] >= start, "STALE_READING")
    return bundle(row["total"], row["available"])
