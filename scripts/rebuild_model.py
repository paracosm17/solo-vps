"""Strict private inventory, a bounded generation and operation-specific approvals."""
import base64
import ipaddress
from pathlib import Path
import re
import time

from scripts import portable_files, worker_model
from scripts.existing_common import HEX, decode, digest, encode, require
from scripts.node_inventory import ID, UUID, pin

FORMAT = "solo-vps.rebuild.v1"
GENERATION = "solo-vps.rebuild.generation.v1"
TYPED_GENERATION = "solo-vps.rebuild.generation.v2"
LEGACY_SYSTEM = "ubuntu-24.04-amd64"
LIMIT = 128 << 20
APP_LIMIT = 64 << 20
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
PLATFORM = ("coolify", "coolify-db", "coolify-redis", "coolify-proxy-error-pages", "coolify-proxy", "coolify-sentinel")
VERSION = "4.7.10"
FAILED_CHECKS = ("SERVICE_READ_TIMEOUT", "READ_TIMEOUT", "CHECK_SENSOR", "SENSOR_NETWORK",
                 "SENTINEL_STALE", "PRIVATE_TLS", "CHECK_WRITER", "EVIDENCE_CHANGED", "OTHER")
ROOT = Path(__file__).resolve().parents[1]


def exact(obj, fields):
    require(type(obj) is dict and set(obj) == set(fields.split()), "INVALID_DOCUMENT")


def endpoint(value, lab):
    exact(value, "schema host port ssh_host_key")
    address = ipaddress.IPv4Address(value["host"])
    require(value["schema"] == FORMAT and str(address) == value["host"]
            and type(value["port"]) is int and 1 <= value["port"] <= 65535
            and (str(address) == "127.0.0.1" if lab else not (
                address.is_loopback or address.is_link_local or address.is_multicast
                or address.is_unspecified or address.is_reserved)), "ENDPOINT")
    pin(dict(role="worker", ssh_host_key=value["ssh_host_key"]))
    return value


def owner(value):
    exact(value, "schema recipient services")
    services = value["services"]
    require(value["schema"] == FORMAT and re.fullmatch("age1[a-z0-9]{58}", value["recipient"])
            and type(services) is list and 1 <= len(services) <= 4, "INVENTORY_REQUIRED")
    for row in services:
        exact(row, "slot service image postgres")
        require(ID.fullmatch(row["slot"]) and UUID.fullmatch(row["service"])
                and all(IMAGE.fullmatch(row[k]) for k in ("image", "postgres"))
                and row["image"] != row["postgres"], "SERVICE_PROFILE")
    require(all(len({v[k] for v in services}) == len(services) for k in ("slot", "service")),
            "DUPLICATE_SERVICE")
    require(services == sorted(services, key=lambda v: v["slot"]), "SORT_BY_SLOT")
    return value


def binary(value, size=LIMIT):
    require(isinstance(value, str) and len(value) <= 2 * size, "BLOB_SIZE")
    raw = base64.b64decode(value, validate=True)
    require(0 < len(raw) <= size and base64.b64encode(raw).decode() == value, "BLOB_ENCODING")
    return raw


def pack(value):
    return base64.b64encode(value).decode()


def fingerprint(value):
    return digest(encode(value))


def network_name(ssh_key):
    return digest(ssh_key.encode())


def validate_report(info):
    exact(info, "schema operation captured source inventory platform panel data")
    require(info["schema"] in (GENERATION, TYPED_GENERATION) and HEX.fullmatch(info["operation"])
            and type(info["captured"]) is int and 0 < info["captured"] <= int(time.time()) + 60, "GENERATION")
    host = info["source"]
    keys = "machine installation pin domain"
    exact(host, keys + (" system" if info["schema"] == TYPED_GENERATION else ""))
    require(all(HEX.fullmatch(host[k]) for k in keys.split()), "HOST_IDENTITY")
    if info["schema"] == TYPED_GENERATION:
        require(isinstance(host["system"], str) and host["system"] in worker_model.SYSTEMS, "HOST_MISMATCH")
    services = owner(info["inventory"])["services"]
    exact(info["platform"], "version images")
    require(info["platform"]["version"] == VERSION and set(info["platform"]["images"]) == set(PLATFORM)
            and all(IMAGE.fullmatch(image) for image in info["platform"]["images"].values()), "PLATFORM")
    require(HEX.fullmatch(info["panel"]) and set(info["data"]) == {row["slot"] for row in services},
            "INCOMPLETE_GENERATION")
    for item in info["data"].values():
        exact(item, "proof command dump config")
        require(all(HEX.fullmatch(field) for field in item.values()), "PROOF")
    return info


def validate(data):
    require(len(data) <= LIMIT, "GENERATION_LIMIT")
    doc = decode(data)
    exact(doc, "info panel services")
    info = validate_report(doc["info"])
    panel = doc["panel"]
    exact(panel, "dump environment marker key uuid records")
    require(fingerprint(panel) == info["panel"] and UUID.fullmatch(panel["uuid"])
            and HEX.fullmatch(panel["records"]) and binary(panel["dump"], 24 << 20).startswith(b"PGDMP")
            and binary(panel["environment"], 1 << 20) and binary(panel["marker"], 4096)
            and HEX.fullmatch(panel["key"]), "PANEL_MISMATCH")
    require(set(doc["services"]) == set(info["data"]), "INCOMPLETE_GENERATION")
    total = 0
    for slot, item in doc["services"].items():
        exact(item, "size files proof db dump")
        _, size = portable_files.contents(item["files"])
        raw = binary(item["dump"], APP_LIMIT)
        total += size + len(raw)
        expected = info["data"][slot]
        require(type(item["size"]) is int and item["size"] == size and raw.startswith(b"PGDMP")
                and digest(raw) == expected["dump"] and HEX.fullmatch(item["db"])
                and item["proof"] == expected["proof"] == portable_files.proof(item["db"], item["files"]),
                "DATA_MISMATCH")
    require(total <= APP_LIMIT and encode(doc) == data, "GENERATION_LIMIT")
    return doc


def distinct(old, new):
    require(old.get("system", LEGACY_SYSTEM) == new.get("system", LEGACY_SYSTEM), "HOST_MISMATCH")
    require(all(old[k] != new[k] for k in ("installation", "machine", "pin")), "NEW_MACHINE_REQUIRED")
    require(old["domain"] == new["domain"], "DASHBOARD_DOMAIN")


def approve(plan, key):
    require(key and HEX.fullmatch(key) and key == fingerprint(plan), "PLAN_CHANGED")
