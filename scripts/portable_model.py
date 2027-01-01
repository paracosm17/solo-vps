"""One application, two approved services and a single durable direction decision."""
import ipaddress
import re

from scripts import worker_model
from scripts.existing_common import HEX, digest, encode, require
from scripts.node_inventory import ID, UUID, pin

FORMAT = "solo-vps.portable.v1"
PROFILE = "solo-vps.portable.v2"
OPEN = ("PRIMARY", "ACTIVE", "RETURNED")
SOURCE = (*OPEN, "CLOSING", "FROZEN", "RELEASED", "RETURNING")
DEST = ("EMPTY", "RESERVED", "STAGED", "OPENING", "ACTIVE", "CANCELLED")
ZERO = "0" * 64
LIMIT = 64 * 1024 * 1024
COUNT = 4096
UID = 10001


def system(doc, side):
    endpoint = doc[side]
    if doc["schema"] == FORMAT:
        require("system" not in endpoint, "ENDPOINT")
        return "ubuntu-24.04-amd64"
    require(doc["schema"] == PROFILE and isinstance(endpoint.get("system"), str)
            and endpoint["system"] in worker_model.SYSTEMS, "ENDPOINT")
    return endpoint["system"]


def profile(doc, lab):
    require(isinstance(doc, dict) and doc.get("schema") in (FORMAT, PROFILE)
            and set(doc) - {"containerd"} == {"schema", "app", "image", "postgres", "recipient", "source", "target"}
            and ID.fullmatch(doc["app"]), "MOVE_PROFILE")
    images = [doc]
    if "containerd" in doc:
        pins = doc["containerd"]
        require(doc["schema"] == PROFILE and type(pins) is dict and set(pins) == {"side", "image", "postgres"}
                and pins["side"] in ("source", "target"), "IMAGE_ID")
        images.append(pins)
    for name in ("source", "target"):
        endpoint = doc[name]
        fields = {"host", "port", "ssh_host_key", "service", "slot"}
        if doc["schema"] == PROFILE:
            fields.add("system")
        require(isinstance(endpoint, dict) and set(endpoint) == fields
                and UUID.fullmatch(endpoint["service"]) and ID.fullmatch(endpoint["slot"]), "ENDPOINT")
        system(doc, name)
        address = ipaddress.IPv4Address(endpoint["host"])
        require(str(address) == endpoint["host"] and type(endpoint["port"]) is int
                and 1 <= endpoint["port"] <= 65535 and
                (str(address) == "127.0.0.1" if lab else not (
                    address.is_loopback or address.is_link_local or address.is_multicast
                    or address.is_unspecified or address.is_reserved)), "ADDRESS")
        pin(dict(role="worker", ssh_host_key=endpoint["ssh_host_key"]))
    first, second = doc["source"], doc["target"]
    require(first["ssh_host_key"] != second["ssh_host_key"] and first["service"] != second["service"]
            and (first["host"], first["port"]) != (second["host"], second["port"]), "DISTINCT_HOSTS_REQUIRED")
    ids = [row[k] for row in images for k in ("image", "postgres")]
    require(all(isinstance(value, str) and re.fullmatch("sha256:[a-f0-9]{64}", value) for value in ids)
            and len(set(ids)) == len(ids), "IMAGE_ID")
    require(re.fullmatch("age1[a-z0-9]{58}", doc["recipient"]), "RECIPIENT")
    return doc


def ticket(phase, generation, operation=ZERO, proof=ZERO):
    return dict(schema=FORMAT, phase=phase, generation=generation, operation=operation, proof=proof)


def validate(record):
    require(isinstance(record, dict) and set(record) == set(ticket("", "")) and record["schema"] == FORMAT
            and record["phase"] in SOURCE + DEST
            and all(isinstance(record[k], str) and HEX.fullmatch(record[k]) for k in ("generation", "operation", "proof"))
            and record["generation"] != ZERO, "RECEIPT_INVALID")
    phase = record["phase"]
    require((record["operation"] == ZERO) == (phase in ("PRIMARY", "EMPTY"))
            and (record["proof"] == ZERO) == (phase in ("PRIMARY", "EMPTY", "CLOSING", "RESERVED")),
            "RECEIPT_INVALID")
    return record


def operation(spec, code, first, second):
    require(first["machine"] != second["machine"], "DISTINCT_HOSTS_REQUIRED")
    return digest(encode([FORMAT, spec, code, *[
        [entry["machine"], entry["deployment"], entry["ticket"]["generation"]]
        for entry in (first, second)]]))


def progress(first, second, op):
    """Infer progress from both durable receipts, never a local resume flag."""
    source, target = (validate(x["ticket"]) for x in (first, second))
    a, b = source["phase"], target["phase"]
    if a in OPEN and source["operation"] != op:
        require(b == "EMPTY" or (b == "RESERVED" and target["operation"] == op), "TARGET_OCCUPIED")
        return "PLANNED" if b == "EMPTY" else "RESERVED"
    require(source["operation"] == target["operation"] == op, "OPERATION_DRIFT")
    if b not in ("RESERVED", "CANCELLED"):
        require(source["proof"] == target["proof"], "DATA_DRIFT")
    phases = {
        ("RETURNED", "RESERVED"): "WITHDRAWING",
        ("CLOSING", "RESERVED"): "CLOSING",
        ("FROZEN", "RESERVED"): "COPYING",
        ("FROZEN", "STAGED"): "STAGED",
        ("RELEASED", "STAGED"): "RELEASED",
        ("RELEASED", "OPENING"): "OPENING",
        ("RELEASED", "ACTIVE"): "PRIVATE_READY",
        ("RETURNING", "RESERVED"): "RETURNING",
        ("RETURNING", "STAGED"): "RETURNING",
        ("RETURNING", "CANCELLED"): "RETURNING",
        ("RETURNED", "CANCELLED"): "RETURNED",
    }
    require((a, b) in phases, "INCONSISTENT_RECEIPTS")
    if b == "CANCELLED":
        require(source["proof"] == target["proof"], "DATA_DRIFT")
    return phases[a, b]


STEPS = {
    "stage": ("PLANNED", "RESERVED", "CLOSING", "COPYING", "STAGED"),
    "activate": ("STAGED", "RELEASED", "OPENING", "PRIVATE_READY"),
    "return": ("RESERVED", "WITHDRAWING", "CLOSING", "COPYING", "STAGED", "RETURNING", "RETURNED"),
}


def decision(action, op, state, pair):
    steps = STEPS[action]
    require(state in steps, "DIRECTION_LOCKED")
    # Approve one observed transition. Changed gates or guest boots need a fresh plan.
    return digest(encode([action, op, state, pair])), state == steps[-1]
