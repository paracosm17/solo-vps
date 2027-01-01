"""Compare only matching private guest runs. No host or network access."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.topology.lab.v22_measure import CLIENTS, MEMORY_MIB, NAMES, RATE, SECONDS, SETTLE
from scripts.solo_lab import require

PLATFORMS = {"24.04": "ubuntu-24.04", "26.04": "ubuntu-26.04", "13": "debian-13"}
GEOMETRY = {"vcpus": 4, "memory_mib": MEMORY_MIB, "seconds": SECONDS, "rate": RATE, "settle": SETTLE,
            "clients": CLIENTS}
MATCH = ("guest_commit", "docker", "images", "page_reporting", *GEOMETRY)
FIELDS = {"cpu_pct", "ram_mib", "disk_mib", "min_available_mib", "peak_swap_mib"}
# The three original 0f7deae reports under reviews/v2.2-resources predate
# the accelerator field. Only that complete, unmodified series can omit it.
ORIGINAL_SERIES_SHA256 = "2b700fb326ae4d2e769c642c686391bc455c2b9b19307c449f48cf97a4dee08b"


def unique(items):
    row = dict(items)
    require(len(row) == len(items), "Duplicate measurement field")
    return row


def aggregate(rounds, rate):
    fields = FIELDS | ({"p95_ms", "max_late_ms"} if rate else set())
    for row in rounds:
        require(set(row) == fields | {"requests"} and type(row["requests"]) is int
                and row["requests"] == rate * SECONDS, "Incomplete request window")
        require(all(type(row[key]) in (int, float) and math.isfinite(row[key]) and row[key] >= 0
                    for key in fields) and row["cpu_pct"] <= 100
                and 0 < row["min_available_mib"] and 0 < row["disk_mib"] <= 50 * 1024
                and row["min_available_mib"] + row["ram_mib"] <= MEMORY_MIB + 0.1
                and 0 < row["ram_mib"] <= MEMORY_MIB
                and (not rate or (row["p95_ms"] > 0 and row["max_late_ms"] < 1000 / RATE)),
                "Invalid resource measurement")
    values = {key: median(r[key] for r in rounds) for key in fields}
    for key in ("cpu_pct", "ram_mib"):
        values[key + "_range"] = [min(r[key] for r in rounds), max(r[key] for r in rounds)]
    values["min_available_mib"] = min(r["min_available_mib"] for r in rounds)
    values["peak_swap_mib"] = max(r["peak_swap_mib"] for r in rounds)
    if rate:
        values["max_late_ms"] = max(r["max_late_ms"] for r in rounds)
    values["requests"] = sum(r["requests"] for r in rounds)
    return values


def compare(reports):
    require(len(reports) == len(PLATFORMS) and {r["system"] for r in reports} == set(PLATFORMS),
            "Expected one measurement per system")
    if all("accelerator" not in r for r in reports):
        data = json.dumps({r["system"]: r for r in reports}, sort_keys=True, separators=(",", ":"), allow_nan=False)
        require(hashlib.sha256(data.encode()).hexdigest() == ORIGINAL_SERIES_SHA256,
                "Only the published 0f7deae series may omit the accelerator.")
        evidence = "original-series"
    else:
        require(all(r.get("accelerator") == "kvm" for r in reports), "Every report must specify KVM.")
        evidence = "reported-kvm"
    base = reports[0]
    images = base["images"]
    require(re.fullmatch("[0-9a-f]{40}", base["guest_commit"])
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", base["docker"])
            and set(images) == NAMES and all(re.fullmatch("sha256:[0-9a-f]{64}", i) for i in images.values())
            and images["solo-lab-app"] == images["coolify"] and images["solo-lab-db"] == images["coolify-db"],
            "Unrecognized application inventory")
    result = {k: base[k] for k in MATCH if k != "images"}
    result["accelerator_evidence"] = evidence
    result["image_table_sha256"] = hashlib.sha256(json.dumps(images, sort_keys=True).encode()).hexdigest()
    for report in reports:
        require(all(report[k] == base[k] for k in MATCH) and type(report["page_reporting"]) is bool
                and all(type(report[k]) is int and report[k] == v for k, v in GEOMETRY.items()),
                "Different source, geometry, engine, images or load")
        rounds = report["rounds"]
        require(len(rounds) == 6, "Expected three alternating idle and load windows")
        require(re.fullmatch("[A-Za-z0-9.+_-]{1,128}", report["kernel"]), "Invalid kernel release")
        result[PLATFORMS[report["system"]]] = dict(kernel=report["kernel"], idle=aggregate(rounds[::2], 0),
                                                  load=aggregate(rounds[1::2], RATE))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path, nargs=len(PLATFORMS), metavar="resources.json")
    args = parser.parse_args()
    try:
        rows = [json.loads(f.read_bytes(), object_pairs_hook=unique) for f in args.measurements]
        print(json.dumps(compare(rows), indent=2, sort_keys=True, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error) if type(error) is ValueError else "Invalid measurement file")
