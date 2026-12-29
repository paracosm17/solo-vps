"""Private two-guest lab. Replace a v1 Noble worker with a v2 Resolute worker."""
import json
import os
import stat
import sys

import pair as p
import v11_history as history
import v13_accept as accept
import v13_worker as worker
from v22_agent import revision
from scripts import worker_model

need = p.lab.require
NOBLE = "ubuntu-24.04-amd64"
RESOLUTE = "ubuntu-26.04-amd64"


def boot():
    need(not any(os.path.lexists(p.HOME / x) for x in ("prod", "edge", "current", "pair.sock", ".guest")),
         "Active or unfinished guest")
    bases = {v: p.lab.image(p.HOME, v) for v in ("24.04", "26.04")}
    for node, version in (("prod", "26.04"), ("edge", "24.04")):
        base, digest = bases[version]
        p.start(node, base)
        p.pin(node)
        print("Verified", node, version, digest, flush=True)


def panel():
    for node in p.NODES:
        p.pin(node)
    p.provision(local_pack=True)
    p.fixture("probe")


def untouched():
    p.invoke("edge", """set -eu
for name in /var/lib/solo-vps/operation-guard /etc/solo-vps-worker /etc/solo-vps /run/docker.sock; do
    test ! -e "$name" && test ! -L "$name" || exit 2
done
if getent passwd ops >/dev/null; then exit 3; else test "$?" = 2; fi""", root=True)


def identity(alias, profile):
    worker.init(alias, system=profile)
    path = worker.state() / "worker.json"
    need(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_nlink == 1, "profile file")
    original = path.read_bytes()
    correct = worker_model.validate(json.loads(original), lab=True)
    system = worker_model.system(correct)
    need(system == (profile or NOBLE), "wrong profile")
    command = '. /etc/os-release; printf "%s %s %s" "$ID" "$VERSION_ID" "$VERSION_CODENAME"'
    need(tuple(p.invoke("edge", command, root=True).stdout.decode().split()) == worker_model.SYSTEMS[system],
         "wrong guest release")
    untouched()
    other = RESOLUTE if system == NOBLE else NOBLE
    cases = [dict(correct, schema=worker_model.PROFILE, system=other)]
    if system != NOBLE:
        cases.append({k: v for k, v in dict(correct, schema=worker_model.FORMAT).items() if k != "system"})
    for wrong in cases:
        altered = json.dumps(wrong).encode()
        path.write_bytes(altered)
        try:
            need(worker.call("prepare-plan", code=2)["reason_code"] == "UNSUPPORTED_HOST", "wrong plan result")
            result = worker.approved("prepare", "0" * 64, code=2)
            need(result["reason_code"] == "UNSUPPORTED_HOST", "wrong apply result")
            untouched()
        finally:
            need(path.read_bytes() == altered, "concurrent profile change")
            path.write_bytes(original)
    need(worker.call("prepare-plan")["changes"] > 0, "missing valid plan")
    untouched()
    print("PASS mismatched systems refused before claim", system, len(cases), flush=True)


if __name__ == "__main__":
    need(not sys.flags.optimize and os.getuid() == os.geteuid() != 0, "isolated lab only")
    need(os.environ.get("SOLO_LAB_SMALL_PAIR") == "1", "set the pair geometry explicitly")
    history.LEGACY = p.BASE = revision()
    actions = {"boot": boot, "panel": panel, "patch11": lambda: history.patch("4.7.11"),
               "patch13": lambda: history.patch("4.7.13"), "original": lambda: identity("apps", None),
               "replace": lambda: accept.replace("26.04"), "replacement": lambda: identity("replacement", RESOLUTE)}
    need(sys.argv[1:] and all(arg in actions for arg in sys.argv[1:]), "unknown step")
    for step in sys.argv[1:]:
        actions[step]()
