"""Expand one private panel from one to two deployment workers on separate links.

Use only after the original two-guest journey. The extra link must already
exist on the disposable controller. QEMU uses private stream links, loopback
port forwards and user-mode WAN for downloads. No public ingress is set up.
"""
import json
from pathlib import Path
import re
import shlex
import sys
import tempfile

import pair as p
import v13_network as link
import v13_worker as worker
import v18_advisor as advisor
import v20_journey as journey

need = p.lab.require
EXTRA = "/opt/solo-lab/extra"
CHECK = p.HOME / "original-worker.json"
LINK = {"edge": ("192.168.247.1", link.SHARE), "extra": ("192.168.246.1", EXTRA)}


def configure():
    need(p.NODES == ("prod", "edge"), "dedicated three-guest lab required")
    p.NODES += ("extra",)


def ready(node):
    name, group = ("apps", "blue") if node == "edge" else ("future", "green")
    state = worker.call("status", node=node)
    need(state["node"] == name and state["cluster"] == group and state["phase"] == "READY"
         and not state["pending"], "wrong worker")
    return state


def workload(node, expected=None):
    script = r"""set -euo pipefail
id=$(docker ps --no-trunc -q --filter ancestor=nginx:alpine)
[[ "$id" =~ ^[0-9a-f]{64}$ ]]
published=$(docker port "$id")
test -z "$published"
panels=$(docker ps -aq --filter name=^/coolify$)
test -z "$panels"
docker exec "$id" wget -T 4 -qO- http://127.0.0.1/ | grep 'Welcome to nginx' >/dev/null
docker inspect -f '{{.Id}} {{.Name}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}}' "$id"
sha256sum /var/lib/solo-vps/operation-guard/reservation.json
"""
    out = p.invoke(node, "sudo -n bash -seu", script.encode(), timeout=25).stdout.decode().splitlines()
    identity, state = out
    uid, name, image, started, restarts = identity.split()
    need(re.fullmatch("[0-9a-f]{64}", uid) and re.fullmatch("sha256:[0-9a-f]{64}", image)
         and re.fullmatch("[0-9a-f]{64}  /var/lib/solo-vps/operation-guard/reservation.json", state)
         and started.endswith("Z") and restarts.isdigit(), "worker state")
    if expected is not None:
        need(re.fullmatch("[a-zA-Z0-9_-]{12,64}", expected) and
             (name == "/" + expected or name.startswith("/" + expected + "-")), "placement mismatch")
    return out


def boot():
    p.fixture("probe", "heartbeat")
    ready("edge")
    route, = json.loads(p.invoke("prod", "ip -j -4 route get 192.168.246.1").stdout)
    need(route.get("prefsrc") == "192.168.246.2" and "gateway" not in route
         and (p.HOME / "extra.sock").is_socket(), "controller must boot with expansion=True")
    need(not p.work("extra").exists(), "extra guest already exists")
    baseline = workload("edge")
    with CHECK.open("x") as stream:
        json.dump(baseline, stream)
    p.start("extra", p.lab.image(p.HOME, "24.04")[0], expansion=True)
    worker.init("future", node="extra")


def credentials():
    ready("extra")
    profile = json.loads((worker.state("extra") / "worker.json").read_text())
    need(profile["ip"] == LINK["extra"][0] and profile["peer"] == "192.168.246.2", "extra link")
    link.panel(f"sudo -n mkdir -m700 {EXTRA}")
    link.panel(f"sudo -n tee {EXTRA}/deploy >/dev/null && sudo -n chmod 600 {EXTRA}/deploy",
               (worker.state("extra").parent / "deployment").read_bytes())
    link.panel(f"sudo -n tee {EXTRA}/pin >/dev/null && sudo -n chmod 600 {EXTRA}/pin", ("worker " + profile["ssh_host_key"] + "\n").encode())
    print("PASS second private deployment identity staged")


def authenticate():
    for node, (peer, area) in LINK.items():
        p.login(node)
        worker.human(node)
        for identity, (_, origin) in LINK.items():
            cmd = (f"sudo -n ssh -F /dev/null -o IdentityAgent=none -o IdentitiesOnly=yes -o BatchMode=yes "
                   f"-o UserKnownHostsFile={area}/pin -o GlobalKnownHostsFile=/dev/null "
                   f"-o StrictHostKeyChecking=yes -o HostKeyAlias=worker -o ControlMaster=no "
                   f"-o ConnectTimeout=5 -i {origin}/deploy -p 2222 root@{peer} id -u")
            result = link.panel(cmd, check=False)
            if node == identity:
                need(result.returncode == 0 and result.stdout.strip() == b"0", "own key")
            else:
                need(result.returncode == 255 and b"Permission denied" in result.stderr, "other key")
    print("PASS separate root login on both private links, both exchanged keys denied")


def restart():
    """One isolated reboot before enrollment, with a separate link and negative controls."""
    baseline = json.loads(CHECK.read_bytes())
    need(ready("extra")["containers"] == 0 and workload("edge") == baseline, "dedicated worker expected")
    authenticate()
    link.unauthorized("extra")
    old = worker.witness("extra")
    other = worker.witness("edge")
    worker.reboot("extra", enroll=True)
    authenticate()
    link.unauthorized("extra")
    need(ready("extra")["containers"] == 0 and old == worker.witness("extra")
         and workload("edge") == baseline and other == worker.witness("edge"), "unexpected change")
    p.fixture("probe", "heartbeat")
    print("PASS second host reboot before enrollment, same receipts and first workload")


def guest(action, data=b""):
    code = (p.HERE / "v20_extra_guest.py").read_text()
    result = p.invoke("prod", "sudo -n /usr/bin/python3 -IBu -c " + shlex.quote(code) + " "
                      + p.token("prod") + " " + action, data, timeout=600)
    if action == "ids":
        return json.loads(result.stdout)
    for line in result.stdout.decode().splitlines():
        need(line.startswith("PASS "), "unexpected output")
        print(line, flush=True)


def promote():
    advisor.code_proof()
    need(json.loads(CHECK.read_bytes()) == workload("edge"), "first worker changed")
    authenticate()
    for node in LINK:
        ready(node)
    profile = json.loads((worker.state("extra") / "worker.json").read_text())
    guest("promote", json.dumps({k: profile[k] for k in
                                  ("name", "role", "cluster", "ip", "port", "ssh_host_key")}).encode())
    row = link.panel("sudo -n " + advisor.CLI + " nodes status --state " + advisor.REGISTRY)
    counts = journey.supplied(json.loads(row.stdout), "nodes", "CHECK_WORKER_REGISTRATION")["inventory"]
    need(counts == dict(groups=2, controller=1, ingress=1, planned=0, worker=2, registered_workers=1,
                        pending=False, absent_workers=1, panel_unavailable=0), "declaration became enrollment")
    print("PASS new worker declared, not registered or counted as unreachable")


def workloads():
    first, second = guest("ids")
    original = workload("edge", first)
    need(json.loads(CHECK.read_bytes()) == original, "first workload or receipt changed")
    need(workload("extra", second)[0] != original[0], "same workload")
    link.panel('web=$(sudo -n docker ps -q --filter ancestor=nginx:alpine); test -z "$web"')
    for node in LINK:
        ready(node)
        need(worker.call("retire-plan", node=node, code=2)["reason_code"] == "WORKER_BUSY",
             "retire with a live application")
    p.fixture("probe", "heartbeat")
    print("PASS one private application per worker, two busy refusals, original workload and receipt unchanged")


def verify():
    guest("verify")
    authenticate()
    workloads()
    response = p.invoke("prod", "sudo -n docker exec -i coolify php",
                        (p.HERE / "v20_cards.php").read_bytes(), timeout=90)
    need(response.stdout == b"PASS Dashboard and Server Index 3/3\n", "Livewire views")
    print(response.stdout.decode().strip())
    revision = advisor.code_proof()
    before = advisor.witness(), worker.witness("extra")
    journey.local_roles(expansion=True)
    for node in LINK:
        journey.check_worker(ready(node))
    row = link.panel("sudo -n " + advisor.CLI + " nodes status --state " + advisor.REGISTRY)
    counts = journey.supplied(json.loads(row.stdout), "nodes", "CHECK_SERVER_ROLES")["inventory"]
    need(counts == dict(groups=2, controller=1, ingress=1, planned=0, worker=2, registered_workers=2,
                        pending=False, absent_workers=0, panel_unavailable=0), "wrong redacted summary")
    with tempfile.TemporaryDirectory(dir=p.HOME) as area:
        reports = advisor.exercise(Path(area), extra=True)
        for report in reports:
            journey.supplied(report, "advisor", "REFRESH_MEASUREMENTS")
    need(not Path(area).exists() and before == (advisor.witness(), worker.witness("extra")), "host change")
    need(revision == advisor.code_proof(), "reader changed")
    workloads()
    print("PASS unprivileged operator, two groups and workers, three readable reports, matching witnesses", *revision)


def destroy():
    """Release just this marked private trio. Refuse unrecognized or dangling paths."""
    import os
    import socket
    need(p.NODES == ("prod", "edge", "extra") and not (p.HOME / ".own-lab").is_symlink()
         and p.HOME.is_absolute() and p.HOME.resolve(strict=True) == p.HOME, "lab scope")
    targets = []
    for name in reversed(p.NODES):
        root = p.work(name)
        if not os.path.lexists(root):
            continue
        need(p.lab.private(root) == root and not root.is_symlink(), "unexpected lab root")
        if not os.path.lexists(root / ".guest") and not os.path.lexists(root / "current"):
            continue
        w = p.lab.owned(root)
        if not p.lab.stopped(w):
            need(p.lab.monitor(w, "query-status")["running"], "inspect guest state before cleanup")
        targets.append(root)
    for root in targets:
        p.lab.destroy(root)
    for name in p.NODES:
        for tls in (True, False):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", p.port(name, tls)))
    print("PASS marked guests removed and all six loopback ports free")


if __name__ == "__main__":
    need(len(sys.argv) > 1 and not sys.flags.optimize, "specify at least one lab stage")
    configure()
    if sys.argv[1:] == ["destroy"]:
        destroy()
        raise SystemExit(0)
    need("destroy" not in sys.argv[1:], "cleanup must be separate")
    for action in sys.argv[1:]:
        if action in ("prepare", "secure"):
            worker.stage(action, node="extra")
        elif action in ("refresh", "register", "deploy", "verify"):
            guest(action)
        else:
            {"boot": boot, "credentials": credentials, "restart": restart, "promote": promote, "workloads": workloads,
             "check": verify}[action]()
