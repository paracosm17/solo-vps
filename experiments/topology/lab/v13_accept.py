"""Exercise a prepared worker and a distinct replacement through one lab panel."""
import json
import subprocess
import sys

import pair as p
import nodes_pair as n
import v13_network as link
import v13_worker as w

need = p.lab.require


def copy():
    n.copy()
    p.invoke("prod", f"sudo -n tee {n.BASE}/v13_drain.py >/dev/null", (p.HERE / "v13_drain.py").read_bytes())
    p.fixture("probe")


def stale():
    root = link.SHARE
    link.panel(f"sudo -n test -f {root}-retired/deploy && ! sudo -n cmp -s {root}/pin {root}-retired/pin")
    check = link.panel(f"""sudo -n ssh -F /dev/null -o IdentityAgent=none -o IdentitiesOnly=yes -o BatchMode=yes \
-o UserKnownHostsFile={root}/pin -o GlobalKnownHostsFile=/dev/null -o HostKeyAlias=worker \
-o StrictHostKeyChecking=yes -o ConnectTimeout=6 -i {root}-retired/deploy -p 2222 root@{link.PEER} true""", check=False)
    need(check.returncode == 255 and b"Permission denied" in check.stderr, "old key accepted")
    link.login(True)
    print("PASS host changed and previous panel key denied on new private endpoint")


def register(action):
    copy()
    spec = json.loads((w.state() / "worker.json").read_text())
    need(w.call("status")["phase"] == "READY", "worker")
    link.login(True)
    key = n.BASE + "/worker"
    link.panel(f"sudo -n test ! -e {key} && sudo -n install -m600 {link.SHARE}/deploy {key}")
    n.guest(action, (spec["ssh_host_key"] + "\n").encode())
    n.guest("test")


def workload():
    p.fixture("probe")
    n.guest("deploy")
    link.worker("""id=$(docker ps -q --filter ancestor=nginx:alpine)
test -n "$id" && test "$(echo "$id" | wc -l)" = 1 || exit 1
published=$(docker port "$id")
test -z "$published"
docker exec "$id" wget -qO- http://127.0.0.1 | grep -q 'Welcome to nginx'
test -z "$(docker ps -q --filter name=^/coolify$)"
""")
    link.panel('web=$(sudo -n docker ps -q --filter ancestor=nginx:alpine); test -z "$web"')
    w.call("status")
    need(w.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "apps must block retirement")
    p.fixture("probe")
    print("PASS deployed on worker only, body verified, controller probe and retirement guard")


def legacy():
    # Feed the real reservation parser in the guest. A worker is never a single.
    before = w.witness()
    source = (p.ROOT / "ansible/module_utils/solo_vps_guard.py").read_bytes()
    script = source + b"""
path = Path("/var/lib/solo-vps/operation-guard/reservation.json")
if read_state(path, 0) != "unknown":
    raise RuntimeError("legacy guard")
with _reservation_directory(path, 0) as (_, fd):
    with _reservation_lock(fd, path.name, 0, exclusive=True, create=False):
        try:
            read_reservation(fd, path.name, 0)
        except GuardError:
            print("BLOCKED")
        else:
            raise RuntimeError("legacy admission")
"""
    need(p.invoke("edge", "sudo -n /usr/bin/python3 -IB -", script).stdout.strip() == b"BLOCKED", "legacy")
    need(w.witness() == before, "legacy changed membership")
    print("PASS legacy reservation access denied with unchanged receipt")


def replace():
    # Only after panel deletion, receipt archival, retirement and reboot.
    need(w.call("status")["phase"] == "RETIRED", "old worker")
    link.login(False)
    p.fixture("probe")
    link.panel(f"""sudo -n bash -eu <<'END'
test -f {link.SHARE}-retired/deploy
test -f {link.SHARE}-retired/pin
test "$(find {link.SHARE}-retired -mindepth 1 | wc -l)" = 2
rm {link.SHARE}-retired/deploy {link.SHARE}-retired/pin
rmdir {link.SHARE}-retired
cmp {n.BASE}/worker {link.SHARE}/deploy
rm {n.BASE}/worker
mv -T {link.SHARE} {link.SHARE}-retired
END""")
    p.lab.destroy(p.work("edge"))
    p.work("edge").rmdir()
    base, _ = p.lab.image(p.HOME, "24.04")
    p.start("edge", base)


if __name__ == "__main__":
    for step in sys.argv[1:]:
        if step in ("worker", "replacement"):
            register(step)
        elif step in ("refresh", "test", "drain", "absent"):
            n.guest(step)
        else:
            {"copy": copy, "workload": workload, "stale": stale, "legacy": legacy, "replace": replace}[step]()
