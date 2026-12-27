#!/usr/bin/python3 -IB
"""Compare live rules and the intended policy rendered by the same nft binary."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}


def rules(raw):
    return [{kind: {k: v for k, v in data.items() if k != "handle"}}
            for item in json.loads(raw)["nftables"] for kind, data in item.items() if kind != "metainfo"]


def matches(policy):
    expected = subprocess.run(["unshare", "--net", "/bin/sh", "-ec",
                               "nft -f -; nft -s -j list table inet solo_worker"],
                              input=policy, env=ENV, check=True, capture_output=True, timeout=15)
    actual = subprocess.run(["nft", "-s", "-j", "list", "table", "inet", "solo_worker"],
                            env=ENV, check=True, capture_output=True, timeout=15)
    return rules(expected.stdout) == rules(actual.stdout)


if __name__ == "__main__":
    content = Path("/etc/solo-vps-worker/inbound.nft").read_bytes()
    if (os.geteuid() or len(sys.argv) != 2 or hashlib.sha256(content).hexdigest() != sys.argv[1]
            or not matches(content)):
        sys.exit("worker policy mismatch")
