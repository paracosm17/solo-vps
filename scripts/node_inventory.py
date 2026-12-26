"""Private, owner-declared topology for one Coolify team. No network or host actions."""
import base64
import hashlib
import ipaddress
import re

from scripts.existing_common import digest, encode, require

ID = re.compile("[a-z][a-z0-9-]{0,31}")
UUID = re.compile("[A-Za-z0-9_-]{12,64}")
ED25519 = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
SUBNETS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
FIELDS = {"name", "cluster", "role"}
WORKER = {"ip", "user", "port", "private_key_uuid", "ssh_host_key", "prepared_until"}


def fingerprint(blob):
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def pin(node):
    if node["role"] != "worker":
        value = node["host_fingerprint"]
        require(re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", value)
                and base64.b64encode(base64.b64decode(value[7:] + "=")).decode() == value[7:] + "=", "HOST_KEY")
        return value
    key = node["ssh_host_key"]
    blob = base64.b64decode(key.removeprefix("ssh-ed25519 "), validate=True)
    require(key == "ssh-ed25519 " + base64.b64encode(blob).decode() and blob.startswith(ED25519)
            and len(blob) == len(ED25519) + 32 and any(blob[len(ED25519):]), "HOST_KEY")
    return fingerprint(blob)


def unique(items, code):
    items = list(items)
    require(len(items) == len(set(items)), code)


def inventory(spec):
    require(set(spec) == {"schema", "team", "controller_uuid", "nodes"}
            and spec["schema"] == "solo-vps.inventory.v1"
            and type(spec["team"]) is int and spec["team"] >= 0 and UUID.fullmatch(spec["controller_uuid"]))
    nodes = spec["nodes"]
    require(type(nodes) is list and 1 <= len(nodes) <= 128)
    workers = []
    for n in nodes:
        require(ID.fullmatch(n["name"]) and ID.fullmatch(n["cluster"]), "ALIAS")
        role = n["role"]
        require(role in ("controller", "ingress", "worker", "planned"), "ROLE")
        if role == "worker":
            require(set(n) == FIELDS | WORKER, "WORKER_FIELDS")
            addr = ipaddress.IPv4Address(n["ip"])
            require(n["ip"] == str(addr) and any(addr in net for net in SUBNETS), "PRIVATE_LINK_REQUIRED")
            require(type(n["port"]) is int and 0 < n["port"] <= 65535 and n["user"] == "root"
                    and UUID.fullmatch(n["private_key_uuid"]) and type(n["prepared_until"]) is int)
            workers.append(n)
        else:
            require(set(n) == (FIELDS if role == "planned" else FIELDS | {"host_fingerprint"}), "ROLE_FIELDS")
    require(sum(n["role"] == "controller" for n in nodes) == 1, "ONE_CONTROLLER")
    unique((n["name"] for n in nodes), "NAME_CONFLICT")
    unique((pin(n) for n in nodes if n["role"] != "planned"), "HOST_CONFLICT")
    unique((n["ip"] for n in workers), "ADDRESS_CONFLICT")
    unique((n["private_key_uuid"] for n in workers), "KEY_REUSED")
    return {n["name"]: n for n in nodes}


def describe(nodes):
    return [{**{k: n[k] for k in FIELDS},
             "panel": {"ingress": "INVENTORY_ONLY", "planned": "NOT_PROVISIONED"}.get(n["role"], "UNCHECKED")}
            for n in nodes.values()]


def example():
    """Synthetic input for the offline demonstration only."""
    return dict(schema="solo-vps.inventory.v1", team=0, controller_uuid="examplepanel01", nodes=[
        dict(name="front", cluster="blue", role="ingress", host_fingerprint=fingerprint(b"front")),
        dict(name="primary", cluster="blue", role="controller", host_fingerprint=fingerprint(b"primary")),
        dict(name="apps", cluster="blue", role="worker", ip="10.23.0.5", port=22, user="root",
             ssh_host_key="ssh-ed25519 " + base64.b64encode(ED25519 + b"x" * 32).decode(),
             private_key_uuid="examplekey01", prepared_until=0),
        dict(name="future", cluster="green", role="planned")])


def binding(spec, node):
    # Owner readiness can be refreshed. It is part of approval, not permanent membership.
    return digest(encode([spec["team"], spec["controller_uuid"],
                          {k: v for k, v in node.items() if k != "prepared_until"}]))
