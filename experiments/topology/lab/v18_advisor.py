"""Exercise local counters and a real two-node status projection on disposable guests."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shlex
import subprocess as sp
import tempfile
import time

import pair as p
import v13_worker as worker
import v18_path as path

need = p.lab.require
NODES = {"primary": "prod", "apps": "edge"}
REGISTRY = "/root/.local/share/solo-nodes"
CLI = "/opt/solo-lab/nodes/bin/solo-vps"


def local(mode, *args, want):
    result = sp.run([p.ROOT / "bin/solo-vps", "advisor", mode, *args, "--json"],
                    timeout=15, capture_output=True)
    doc = json.loads(result.stdout)
    need(doc["schema"] == "solo-vps.advisor.v1" and doc["reason_code"] == want
         and doc["exit_code"] == result.returncode, "unexpected local decision " + doc["reason_code"])
    return doc


def code_proof(reader="/opt/solo-lab/nodes"):
    """The panel reader, guest probes and comparison must use the same tracked sources."""
    def git(*args):
        return sp.check_output(["git", *args], cwd=p.ROOT, timeout=20)
    revision = git("rev-parse", "HEAD").decode().strip()
    need(not git("--no-optional-locks", "status", "--porcelain", "--untracked-files=all", "--", "scripts", "bin/solo-vps"),
         "dirty controller sources")
    paths = git("ls-tree", "-r", "--name-only", revision, "--", "scripts", "bin/solo-vps").decode().splitlines()
    need("scripts/operator_nodes.py" in paths and "scripts/operator_advisor.py" in paths, "missing sources")
    checks = "".join(f"{hashlib.sha256((p.ROOT / name).read_bytes()).hexdigest()}  {name}\n" for name in paths)
    verify = "cd " + shlex.quote(reader) + " && sha256sum --check --quiet --strict -"
    p.invoke("prod", "sudo -n sh -ec " + shlex.quote(verify), checks.encode(), timeout=20)
    return revision, len(paths)


def witness():
    """Compare the complete panel registry and actual guest processes, without saving their values."""
    rows = [worker.witness()]
    for guest in p.NODES:
        work = p.lab.owned(p.work(guest))
        rows.append((work / "pins").read_bytes())
        base = """set -eu
root=$(sudo -n docker info --format '{{.DockerRootDir}}')
test "$root" = /var/lib/docker
test -d /var/lib/containerd
ids=$(sudo -n docker ps -aq --no-trunc)
test -n "$ids"
sudo -n docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}} {{json .HostConfig.PortBindings}}' $ids
sudo -n sha256sum /etc/ssh/ssh_host_ed25519_key.pub
"""
        if guest == "prod":
            base += f"""sudo -n bash -ec 'cd {REGISTRY} && sha256sum registry.json registrations.json dispatch-*.json
cd /var/lib/solo-vps/operation-guard
test ! -e reservation.json
sha256sum setup.json stable.json'
"""
        rows.append(sorted(p.invoke(guest, base).stdout.splitlines()))
    return rows


def trusted(key, cli=CLI, *, hosts=NODES):
    result = p.invoke("prod", "sudo -n " + shlex.quote(cli) + " nodes status --state " + REGISTRY +
                      " --advisor-round " + shlex.quote(key), check=False, timeout=120)
    answer = json.loads(result.stdout)
    need(result.returncode == 0 and answer["reason_code"] == "OBSERVED", "panel " + answer["reason_code"])
    view = answer["advisor"]
    expected = {name: "CONTROLLER" if node == "prod" else "REGISTERED" for name, node in hosts.items()}
    need(view["source"] == "COOLIFY" and view["states"] == expected, "unavailable or incomplete inventory")
    return view


def sample(node, key):
    archive = sp.check_output(["git", "archive", "HEAD", "scripts", "bin/solo-vps"], cwd=p.ROOT, timeout=15)
    cmd = """set -eu
umask 077
area=$(mktemp -d)
trap 'rm -rf -- "$area"' EXIT
tar -x -C "$area" -f -
cd "$area"
idle() {
    awk '/^cpu /{print $5,$2+$3+$4+$5+$6+$7+$8+$9}' /proc/stat
}
resource() {
    awk '/^MemTotal:|^MemAvailable:/ {print int($2/1024)}' /proc/meminfo
    stat -f -c '%S %b %a' /var/lib/docker
}
key=""" + shlex.quote(key) + """
ln -s /var/lib/docker "$area/alias"
for path in "$area/alias" /run; do
    code=0
    ./bin/solo-vps advisor sample --json --single-filesystem --storage-dir "$path" --round "$key" >"$area/rejected" || code=$?
    test "$code" = 2
    python3 -IB -c 'import json,sys; d=json.load(sys.stdin); assert d["reason_code"]==sys.argv[1] and "sample" not in d' \
        "$(if test "$path" = /run; then echo STORAGE_PROFILE; else echo STORAGE_PATH; fi)" <"$area/rejected"
done
idle
resource
./bin/solo-vps advisor sample --json --seconds 8 --single-filesystem --storage-dir /var/lib/docker --storage-dir /var/lib/containerd --round "$key"
idle
resource
"""
    proc = p.invoke(node, cmd, archive, check=False, timeout=35)
    lines = proc.stdout.splitlines()
    doc = json.loads(lines[4])
    need(doc["reason_code"] == "SAMPLED" and proc.returncode == 0 and len(lines) == 9, "sample " + doc["reason_code"])
    value = doc["sample"]
    t, a = value["total"], value["available"]
    need(value["scope"] == "ONE_LOCAL_FILESYSTEM" and value["samples"] == 9 and value["seconds"] == 8, "sampling interval")
    need(t["cpu_m"] == (4000 if node == "prod" else 2000), "guest vCPU count")
    first, last = [tuple(map(int, lines[i].split())) for i in (0, 5)]
    avg = t["cpu_m"] * (last[0] - first[0]) // (last[1] - first[1])
    need(0 <= a["cpu_m"] <= avg + 125, "CPU observation")
    for offset in (0, 5):
        need(int(lines[offset + 1]) == t["ram_mib"] and 0 < a["ram_mib"] <= int(lines[offset + 2]) + 128,
             "memory observation")
        unit, blocks, free = map(int, lines[offset + 3].split())
        need(t["disk_mib"] == (unit * blocks) >> 20
             and 0 < a["disk_mib"] <= ((unit * free) >> 20) + 16, "disk observation")
    print("PASS refused link and tmpfs, sampled", node, value["samples"], "available", a, "aggregate idle mCPU", avg)
    return value


def times(key, hosts=NODES):
    data = {name: dict(node=name, round=key, vantage="controller", probe="https", timeout_ms=path.TIMEOUT_MS,
                       values=[]) for name in hosts}
    start = time.monotonic()
    for _ in range(20):
        for alias, node in hosts.items():
            data[alias].setdefault("started", int(time.time()))
            data[alias]["values"].append(path.exchange(node))
            data[alias]["observed"] = int(time.time())
    for alias, node in hosts.items():
        for fault in ("unknown-pin", "wrong-name", "wrong-body"):
            path.exchange(node, negative=fault)
        row = data[alias]["values"]
        need(len(row) == 20 and all(row), "incomplete series")
        print("PASS 20 new TLS sessions, p95 ms", alias, sorted(row)[18], "zero errors, negative pin/name/body")
    elapsed = time.monotonic() - start
    print("Series plus negative controls seconds", round(elapsed, 1))
    return data


def policy(request, by_host, ratings):
    for name, item in request["hosts"].items():
        if name in NODES:
            item.update(fixed=1800 if name == "primary" else 1000, overage=4,
                        included_gib=200 if name == "apps" else 50,
                        timing=by_host[name], review="READY", reviewed=ratings[name])
    request["hosts"]["front"]["fixed"] = 400
    future = request["hosts"]["future"]
    future.update(fixed=800, overage=2, included_gib=100)
    if future["role"] == "planned":
        future["forecast"] = dict(p95_ms=25, total=dict(cpu_m=2000, ram_mib=4096, disk_mib=40960),
                                  available=dict(cpu_m=1500, ram_mib=3072, disk_mib=32000))
    else:
        future.update(timing=by_host["future"], review="READY", reviewed=ratings["future"])
    request["policy"].update(current="primary", currency="EUR", budget=5000, minimum_saving=100,
        transfer_gib=200, workload=dict(cpu_m=100, ram_mib=128, disk_mib=64),
        growth=dict(cpu_m=50, ram_mib=64, disk_mib=64), reserve=dict(cpu_m=100, ram_mib=128, disk_mib=128),
        vantage="controller", timeout_ms=path.TIMEOUT_MS, limit_ms=500)


def readback(root):
    return {f: (f.read_bytes(), f.stat().st_ctime_ns) for f in root.iterdir()}


def exercise(root, *, extra=False):
    hosts = dict(NODES, future="extra") if extra else NODES
    state = root / "solo-advisor"
    state.mkdir()
    inventory = root / "registry.json"
    inventory.write_bytes(p.invoke("prod", f"sudo -n cat {REGISTRY}/registry.json").stdout)
    request = local("prepare", "--registry", inventory, want="INPUT_REQUIRED")["request"]
    key = request["round"]
    args = ("--registry", inventory, "--state", state, "--round", key)
    # Do not start the projection in a whole second preceding the new round
    # on either guest. Preserve every timestamp from the actual observations.
    for node in hosts.values():
        deadline = time.monotonic() + 12
        while True:
            remaining = deadline - time.monotonic()
            need(remaining > 0, "guest clock check timed out")
            stamp = int(p.invoke(node, "date +%s", timeout=min(5, remaining)).stdout)
            need(time.monotonic() < deadline and stamp <= int(time.time()) + 5, "guest clock drift")
            if stamp >= request["created"]:
                break
            time.sleep(0.5)
    print("PASS guest clocks reached the original round start", len(hosts))
    panel = trusted(key, hosts=hosts)
    ready_at = {}
    p.fixture("probe")
    ready_at["primary"] = int(time.time())
    for alias, node in hosts.items():
        if node == "prod":
            continue
        row = worker.call("status", node=node)
        need(row["phase"] == "READY" and row["node"] == alias, "unexpected deployment host")
        ready_at[alias] = int(time.time())
    for alias, node in hosts.items():
        measure = sample(node, key)
        (state / ("sample-" + alias + ".json")).write_text(json.dumps(measure))
    request["panel"] = panel
    policy(request, times(key, hosts), ready_at)
    record = state / "request.json"

    def decision(req, code):
        record.write_text(json.dumps(req))
        before = readback(state)
        result = local("compare", *args, want=code)
        need(result == local("compare", *args, want=code) and before == readback(state), "non-repeatable")
        need(not result.get("changes") and not result.get("live_probe")
             and result.get("authority", "NONE") == "NONE", "grants rights")
        return result

    best = decision(request, "REVIEW_MOVE")
    if extra:
        need(best["source"] == "COOLIFY" and best["measured"] == best["compared"] == 3
             and best["fixed_monthly"] == 4000 and best["possible_saving"] == 600
             and best["shortlist"] == ["apps", "future", "primary"] and best["recommended"] == "apps",
             "three live candidates required")
        green = deepcopy(request)
        green["policy"]["clusters"] = ["green"]
        constrained = decision(green, "REVIEW_MOVE")
        need(constrained["shortlist"] == ["future"] and constrained["recommended"] == "future"
             and constrained["possible_saving"] is None, "group policy ignored")
        timeout = deepcopy(request)
        trace = timeout["hosts"]["apps"]["timing"]
        trace["values"].append(path.exchange("edge", blocked=True))
        trace["observed"] = int(time.time())
        fallback = decision(timeout, "REVIEW_MOVE")
        candidate, = [row for row in fallback["nodes"] if row["name"] == "apps"]
        need(fallback["recommended"] == "future" and fallback["possible_saving"] == 400
             and "PATH_FAILURE" in candidate["reasons"] and candidate["errors"] == 1,
             "timeout did not exclude original worker")
        print("PASS three-way comparison, green-only policy and 1/21 failure on blue, no writes")
        return best, constrained, fallback
    need(best["recommended"] == "apps" and best["source"] == "COOLIFY" and best["possible_saving"] == 600
         and best["measured"] == 2 and best["fixed_monthly"] == 3200, "unexpected forecast")
    rows = {v["name"]: v for v in best["nodes"]}
    need(rows["future"]["forecast_fits"] and not rows["future"]["eligible"]
         and rows["front"]["reasons"] == ["INGRESS_ONLY"], "ineligible placement")
    print("PASS forecast and current choices, synthetic tariff, four roles, read-only repeat")
    timeout = deepcopy(request)
    trace = timeout["hosts"]["apps"]["timing"]
    trace["values"].append(path.exchange("edge", blocked=True))
    trace["observed"] = int(time.time())
    stay = decision(timeout, "STAY")
    apps, = [v for v in stay["nodes"] if v["name"] == "apps"]
    need(stay["recommended"] == "primary" and apps["errors"] == 1 and apps["attempts"] == 21
         and "PATH_FAILURE" in apps["reasons"], "timeout counted as success")
    print("PASS stalled guest TLS response, 1 timeout in 21, worker excluded")
    expensive = deepcopy(request)
    expensive["policy"]["budget"] = 3199
    need(decision(expensive, "NO_FIT")["recommended"] is None, "budget")
    unavailable = deepcopy(request)
    unavailable["panel"]["states"]["apps"] = "UNAVAILABLE"
    need(decision(unavailable, "STAY")["recommended"] == "primary", "unavailable")
    sample_file = state / "sample-apps.json"
    sample_file.write_bytes((state / "sample-primary.json").read_bytes())
    decision(request, "WRONG_HOST")
    sample_file.unlink()
    need(decision(request, "REVIEW_EVIDENCE")["recommended"] is None, "partial comparison")
    print("PASS synthetic budget, unavailable host, swapped and missing readings")


if __name__ == "__main__":
    checked = code_proof()
    before = witness()
    with tempfile.TemporaryDirectory(dir=p.HOME) as private:
        exercise(Path(private))
    need(not Path(private).exists() and witness() == before, "witness changed")
    p.fixture("probe")
    need(worker.call("status")["phase"] == "READY", "worker after")
    need(code_proof() == checked, "changed sources")
    print("PASS controller and panel tracked sources", *checked)
    print("PASS receipts, registry, SSH pins, ID, image, restart count, start time, port map and status")
