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


SERVICES = ("solo-worker-filter.service", "solo-worker-ssh.service")


def exclusive_filter():
    # Other privileged firewall writers must be excluded for the entire window.
    # The stock loader can flush the table on boot, even if it is empty now.
    result = subprocess.run(["systemctl", "show", "-p", "LoadState,ActiveState,UnitFileState", "nftables.service"],
                            env=ENV, capture_output=True, text=True, timeout=15)
    state = dict(line.split("=", 1) for line in result.stdout.splitlines())
    if result.returncode not in (0, 4) or state.get("ActiveState") != "inactive":
        return False
    return (state.get("LoadState") == "not-found" or
            (result.returncode == 0 and state.get("LoadState") in ("loaded", "masked")
             and state.get("UnitFileState") in ("masked", "disabled")))


def unit_state(name):
    result = subprocess.run(["systemctl", "show", "-p",
                             "FragmentPath,DropInPaths,NeedDaemonReload,ActiveState,UnitFileState", name],
                            env=ENV, capture_output=True, text=True, timeout=15, check=True)
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


def approved(name, state):
    return (name in SERVICES and state.get("FragmentPath") == "/etc/systemd/system/" + name
            and state.get("DropInPaths") == "" and state.get("NeedDaemonReload") == "no")


def before_start(filter_sha, ssh_sha, policy_sha=None):
    if not exclusive_filter():
        return False
    for name, expected in zip(SERVICES, (filter_sha, ssh_sha)):
        state = unit_state(name)
        if not approved(name, state):
            return False
        path = Path(state["FragmentPath"])
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            return False
        if name == SERVICES[0] and policy_sha and state.get("ActiveState") != "active":
            return False
    if policy_sha:
        content = Path("/etc/solo-vps-worker/inbound.nft").read_bytes()
        return hashlib.sha256(content).hexdigest() == policy_sha and matches(content)
    return True


if __name__ == "__main__":
    if os.geteuid() or len(sys.argv) not in (3, 4) or not before_start(*sys.argv[1:]):
        sys.exit("worker service or policy mismatch")
