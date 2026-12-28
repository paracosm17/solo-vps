"""Advisor reads local files or local counters. No scheduler, remote client or apply path."""
import os
from pathlib import Path
import secrets
import time

from scripts import advisor_schema as schema, advisor_model as model, advisor_sample as local
from scripts.existing_common import decode, lock, read, reply, require, same_directory, workspace
from scripts.node_inventory import example, inventory, pin


def parser(commands):
    cli = commands.add_parser("advisor", help="compare measured application destinations without moving them")
    modes = cli.add_subparsers(dest="action", required=True)
    for name, help_text in (
            ("demo", "simulate a private placement comparison"),
            ("prepare", "make an incomplete request from a private node registry"),
            ("sample", "sample CPU, RAM and the declared application filesystem locally"),
            ("compare", "evaluate one private round without network or writes")):
        sub = modes.add_parser(name, help=help_text, allow_abbrev=False)
        sub.add_argument("--json", action="store_true", help="results use JSON by default, argument errors go to stderr")
        if name in ("prepare", "compare"):
            sub.add_argument("--registry", type=Path, required=True, help="private registry.json")
        if name in ("sample", "compare"):
            sub.add_argument("--round", required=True, help="round from the trusted preparation")
        if name == "sample":
            sub.add_argument("--storage-dir", action="append", required=True,
                             help="existing absolute data directory, repeat for other workload paths")
            sub.add_argument("--single-filesystem", required=True, action="store_true",
                             help="owner confirms all storage for this estimate is on this one filesystem")
            sub.add_argument("--seconds", type=int, default=30, help="5 to 120 seconds, one reading per second")
        if name == "compare":
            sub.add_argument("--state", type=Path, required=True, help="dedicated private solo-advisor directory")


def example_round():
    """One fixture for the public demo, guide and fault tests. No external inputs."""
    now, key = 1735689600, "b" * 64
    spec = example()
    request = schema.create(spec, key, now - 90)
    nodes = inventory(spec)
    request["policy"].update(current="primary", currency="EUR", budget=6000, transfer_gib=200, minimum_saving=200,
                             workload=dict(cpu_m=400, ram_mib=768, disk_mib=4096),
                             growth=dict(cpu_m=100, ram_mib=256, disk_mib=512),
                             reserve=dict(cpu_m=200, ram_mib=512, disk_mib=1024),
                             vantage="client", timeout_ms=1500, limit_ms=180)
    request["panel"].update(observed=now - 20, states={"primary": "CONTROLLER", "apps": "REGISTERED"})
    hosts = request["hosts"]
    hosts["front"]["fixed"] = 400
    total = dict(cpu_m=2000, ram_mib=4096, disk_mib=40960)
    free = dict(cpu_m=1300, ram_mib=2400, disk_mib=24576)
    hosts["future"].update(fixed=800, included_gib=1000, overage=1,
                           forecast=dict(total=total.copy(), available=free.copy(), p95_ms=40))
    readings = {}
    for name, price, allowance, latency in (("primary", 1600, 50, 82), ("apps", 1200, 200, 57)):
        hosts[name].update(fixed=price, included_gib=allowance, overage=4, review="READY", reviewed=now - 15,
            timing=dict(round=key, node=name, started=now - 40, observed=now - 12, probe="https", vantage="client",
                        timeout_ms=1500, values=[latency] * 19 + [latency + 60]))
        readings[name] = dict(schema=schema.HOST, round=key, host=schema.host_id(pin(nodes[name]), key),
                              observed=now - 10, seconds=15, samples=16, scope="ONE_LOCAL_FILESYSTEM",
                              total=total.copy(), available=free.copy())
    return spec, request, readings, key, now


def compare(path, registry, key):
    state = workspace(path, "solo-advisor")
    require(not registry.is_relative_to(state), "SEPARATE_INVENTORY")
    with lock(state) as fd:
        declared = read(registry)
        spec = decode(declared)
        nodes = inventory(spec)
        names = {"sample-" + name + ".json": name for name, node in nodes.items() if node["role"] in schema.CURRENT}
        present = set(os.listdir(fd))
        require("request.json" in present and present <= set(names) | {"request.json"}, "ROUND_FILES")
        inputs = {k: read(state / k, 2 << 20 if k == "request.json" else 4096) for k in present}
        request = decode(inputs["request.json"])
        evidence = {name: decode(inputs[k]) for k, name in names.items() if k in inputs}
        same_directory(state, fd)
        require(present == set(os.listdir(fd)) and declared == read(registry)
                and all(content == read(state / k, len(content)) for k, content in inputs.items()), "ROUND_CHANGED")
        same_directory(state, fd)
    return model.compare(spec, request, evidence, key, int(time.time()))


def execute(args):
    if args.action == "demo":
        result = model.compare(*example_round())
        result.update(outcome=result["reason_code"], reason_code="SIMULATED", source="SIMULATED")
        return result
    if args.action == "prepare":
        request = schema.create(decode(read(args.registry)), secrets.token_hex(32), int(time.time()))
        return dict(reason_code="INPUT_REQUIRED", request=request, live_probe=False, changes=0, authority="NONE")
    key = schema.generation(args.round)
    if args.action == "sample":
        return dict(reason_code="SAMPLED", sample=local.sample(key, args.seconds, args.storage_dir),
                    live_probe=True, local_only=True, changes=0, authority="NONE")
    require(args.action == "compare", "UNSUPPORTED")
    return compare(args.state, args.registry, key)


def command(args):
    return reply("advisor", lambda: execute(args))
