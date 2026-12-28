"""Disposable panel only. Replace one planned row with a new, independently pinned worker."""
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, "/opt/solo-lab/nodes")
import nodes_guest as lab
from scripts.node_inventory import inventory
from scripts.existing_common import decode, encode, read, save

need = lab.need
ALIAS = "future"
ROW = dict(name=ALIAS, cluster="green", role="planned")
ROOT = Path("/opt/solo-lab/extra")


def cli(state, action, *args, want, code=0):
    import subprocess
    proc = subprocess.run([lab.HERE / "bin/solo-vps", "nodes", action, "--state", state, *args],
                          timeout=100, capture_output=True)
    row = decode(proc.stdout)
    need(proc.returncode == row["exit_code"] == code and row["reason_code"] == want,
         "unexpected " + action + " result " + row["reason_code"])
    return row


def files(state):
    return {p.name: (p.stat().st_ino, p.stat().st_ctime_ns, read(p)) for p in state.iterdir()
            if p.name.endswith(".json")}


def compare_old(state, records):
    current = decode(read(state / "registrations.json"))
    need(all(current[name] == record for name, record in records.items()), "existing enrollment changed")
    return current


def promote(state):
    profile = decode(sys.stdin.buffer.read())
    need(set(profile) == {"name", "role", "cluster", "ip", "port", "ssh_host_key"}
         and profile["role"] == "worker" and profile["name"] == ALIAS and profile["cluster"] == "green"
         and profile["ip"] == "192.168.246.1" and profile["port"] == 2222, "extra worker identity")
    before = read(state / "registry.json")
    spec = decode(before)
    nodes = inventory(spec)
    records = decode(read(state / "registrations.json"))
    need(nodes[ALIAS] == ROW and nodes["apps"]["cluster"] == "blue" and set(records) == {"apps"}
         and records["apps"]["uuid"] and len(nodes) == 4, "expected one enrollment")
    old = files(state)
    need(not os.path.lexists(ROOT / "key-request"), "inspect prior key request")
    api = lab.bootstrap(state)
    status = cli(state, "status", want="OBSERVED")
    need(all(row.get("usable", True) and row.get("reachable", True) for row in status["nodes"]), "not ready")
    for alias in ("front", ALIAS):
        cli(state, "plan", "--node", alias, "--validate", want="WORKER_ONLY", code=2)
    need(files(state) == old, "planning changed membership")
    # A lost response cannot be retried by repeating this lab step.
    save(ROOT / "key-request", b"one test key for the green worker\n")
    key = lab.add_key(api, ALIAS, ROOT / "deploy")
    # The synthetic owner supplies the public profile and a dedicated panel key.
    # The CLI never promotes an inventory role automatically.
    nodes[ALIAS].update(profile, user="root", private_key_uuid=key, prepared_until=int(time.time()) + 600)
    inventory(spec)
    save(state / "registry.json", encode(spec), previous=before)
    print("PASS ingress and future rejected, dedicated key and prepared profile declared")


def register(state):
    records = decode(read(state / "registrations.json"))
    need(set(records) == {"apps"} and records["apps"]["uuid"], "do not repeat an unknown registration")
    args = ("--node", ALIAS, "--validate")
    before = files(state)
    intent = cli(state, "plan", *args, want="REGISTER_WORKER")
    need(intent["changes"] == 1 and intent["cluster"] == "green", "worker plan")
    commit = (*args, "--exclusive", "--approve-plan")
    cli(state, "apply", *commit, records["apps"]["plan"], want="PLAN_CHANGED", code=2)
    need(files(state) == before and len(lab.Panel(state).request("servers")) == 2, "foreign approval")
    cli(state, "apply", *commit, intent["plan_id"], want="REGISTERED")
    current = compare_old(state, records)
    need(set(current) == {"apps", ALIAS} and current[ALIAS]["uuid"] != records["apps"]["uuid"],
         "expected a distinct worker")
    for name, stamp in before.items():
        if name != "registrations.json":
            need(files(state).get(name) == stamp, "other files changed")
    print("PASS approved addition, preserved first receipt and dispatch, old plan rejected")


def verify(state):
    before = files(state)
    for _ in range(30):
        rows = lab.Panel(state).request("servers")
        need(len(rows) == 3 and {s["name"] for s in rows if s["ip"] != "host.docker.internal"} == {"apps", ALIAS},
             "unexpected server set")
        if all(s["is_usable"] and s["is_reachable"] for s in rows):
            break
        time.sleep(4)
    else:
        raise RuntimeError("both workers must be ready")
    records = decode(read(state / "registrations.json"))
    for name in ("apps", ALIAS):
        args = ("--node", name, "--validate")
        plan = cli(state, "plan", *args, want="NO_OP")
        need(plan["changes"] == 0 and plan["plan_id"] == records[name]["plan"], "repeat plan")
        result = cli(state, "apply", *args, "--exclusive", "--approve-plan", plan["plan_id"], want="NO_OP")
        need(result["changes"] == 0, "unnecessary enrollment")
    cli(state, "plan", "--node", "front", want="WORKER_ONLY", code=2)
    cli(state, "status", want="OBSERVED")
    need(files(state) == before, "repeat wrote inventory or receipts")
    print("PASS three usable servers, two NO_OP and unchanged registry, ingress excluded")


if __name__ == "__main__":
    os.umask(0o077)
    _, token, action = sys.argv
    lab.check_guest(token)
    state = lab.canonical_state()
    if action == "ids":
        rows = lab.Panel(state).request("applications")
        names = ("worker-demo", "extra-demo")
        ids = [next(a["uuid"] for a in rows if a["name"] == name) for name in names]
        need(len(set(ids)) == 2 and sum(a["name"] in names for a in rows) == 2, "distinct applications")
        sys.stdout.buffer.write(encode(ids))
    elif action == "deploy":
        verify(state)
        save(ROOT / "deployment-request", b"one test deployment to the green worker\n")
        lab.deploy(state, extra=True)
    else:
        {"promote": promote, "register": register, "verify": verify, "refresh": lab.bootstrap}[action](state)
