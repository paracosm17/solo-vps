"""Private two-guest lab. Exercise v1 and explicitly bound v2 workers."""
import json
import os
import stat
import sys

import pair as p
import nodes_pair as nodes
import v11_history as history
import v13_accept as accept
import v13_worker as worker
from v22_agent import revision
from scripts import worker_model

need = p.lab.require
NOBLE = "ubuntu-24.04-amd64"
RESOLUTE = "ubuntu-26.04-amd64"
TRIXIE = "debian-13-amd64"


def boot(first, panel_system="26.04"):
    occupied = ("prod", "edge", "current", "pair.sock", ".guest", "copy.age", "copy.agekey", "migrated.age")
    need(not any(os.path.lexists(p.HOME / x) for x in occupied), "Existing guest or pair backup")
    bases = {v: p.lab.image(p.HOME, v) for v in dict.fromkeys((panel_system, first))}
    for node, version in (("prod", panel_system), ("edge", first)):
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
    cases = [dict(correct, schema=worker_model.PROFILE, system=other)
             for other in worker_model.SYSTEMS if other != system]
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


def drained():
    status = worker.call("status")
    need(status["node"] == "apps" and status["phase"] == "RETIRED", "worker not retired")
    nodes.guest("archived")
    for query in ("ps -aq", "volume ls -q"):
        result = p.invoke("edge", "sudo -n /usr/bin/docker --host unix:///run/docker.sock " + query)
        need(result.stdout == b"", "retired worker occupied")


def replace(first, second):
    spec = worker_model.validate(json.loads((worker.state() / "worker.json").read_text()), lab=True)
    schema = worker_model.FORMAT if first == NOBLE else worker_model.PROFILE
    need(spec["name"] == "apps" and spec["schema"] == schema and worker_model.system(spec) == first,
         "unexpected replacement order")
    # Check again here even when the caller has run the full drain procedure.
    drained()
    worker.reboot()
    drained()
    print("PASS retired worker reboot, empty Docker and archived enrollment", flush=True)
    accept.replace(worker_model.SYSTEMS[second][1])


def sequence(steps):
    first, second, controller = NOBLE, RESOLUTE, "26.04"
    if steps[:1] == ["--resolute-first"]:
        first, second, steps = RESOLUTE, NOBLE, steps[1:]
    elif steps[:1] == ["--debian"]:
        first, second, controller, steps = TRIXIE, TRIXIE, "13", steps[1:]
    actions = {"boot": lambda: boot(worker_model.SYSTEMS[first][1], controller), "panel": panel,
               "patch11": lambda: history.patch("4.7.11"), "patch13": lambda: history.patch("4.7.13"),
               "original": lambda: identity("apps", None if first == NOBLE else first),
               "replace": lambda: replace(first, second),
               "replacement": lambda: identity("replacement", None if second == NOBLE else second)}
    need(steps and all(arg in actions for arg in steps), "unknown step")
    for step in steps:
        actions[step]()


if __name__ == "__main__":
    need(not sys.flags.optimize and os.getuid() == os.geteuid() != 0, "isolated lab only")
    need(os.environ.get("SOLO_LAB_SMALL_PAIR") == "1", "set the pair geometry explicitly")
    history.LEGACY = p.BASE = revision()
    sequence(sys.argv[1:])
