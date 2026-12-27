"""Private guest-to-guest controls. No host interfaces or production routing."""
import json
import subprocess
import sys

import pair as p
import v13_worker as w

need = p.lab.require
SHARE = "/opt/solo-lab/v13"
PEER = "192.168.247.1"


def worker(cmd, check=True):
    return p.invoke("edge", "sudo -n /bin/bash -seu", cmd.encode(), check=check)


def panel(cmd, data=b"", check=True):
    return p.invoke("prod", "set -eu; umask 077\n" + cmd, data, check=check)


def keys():
    spec = json.loads((w.state() / "worker.json").read_text())
    need(spec["ip"] == PEER and spec["port"] == 2222, "fixture")
    panel(f"sudo -n mkdir -m700 {SHARE}")
    panel(f"sudo -n tee {SHARE}/deploy >/dev/null && sudo -n chmod 600 {SHARE}/deploy",
          (w.state().parent / "deployment").read_bytes())
    panel(f"sudo -n tee {SHARE}/pin >/dev/null", ("worker " + spec["ssh_host_key"] + "\n").encode())
    print("PASS test-only key staged in private panel guest")


def login(enabled):
    # Login key is never installed as a bootstrap key. Keep multiplexing off.
    base = (f"sudo -n ssh -F /dev/null -o IdentityAgent=none -o IdentitiesOnly=yes -o BatchMode=yes "
            f"-o UserKnownHostsFile={SHARE}/pin -o GlobalKnownHostsFile=/dev/null "
            f"-o StrictHostKeyChecking=yes -o HostKeyAlias=worker -o ControlMaster=no "
            f"-o ConnectTimeout=4 -i {SHARE}/deploy ")
    normal = panel(base + "root@" + PEER + " id -u", check=False)
    need(normal.returncode == 255 and b"Permission denied" in normal.stderr, "public login")
    private = panel(base + "-p 2222 root@" + PEER + " id -u", check=False)
    if enabled:
        need(not private.returncode and private.stdout.strip() == b"0", "private login")
    else:
        need(private.returncode == 255 and b"Connection refused" in private.stderr, "private revocation")
    w.human()
    print("PASS ordinary root denied, deployment", "authenticated" if enabled else "revoked")


def active():
    """Hold a verified connection open and reject changes without writing a claim."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    before = w.witness()
    command = (f"sudo -n ssh -F /dev/null -o IdentityAgent=none -o IdentitiesOnly=yes -o BatchMode=yes "
               f"-o UserKnownHostsFile={SHARE}/pin -o GlobalKnownHostsFile=/dev/null "
               f"-o StrictHostKeyChecking=yes -o HostKeyAlias=worker -o ControlMaster=no "
               f"-o ConnectTimeout=4 -i {SHARE}/deploy -p 2222 root@{PEER} 'sleep 16; id -u'")
    with ThreadPoolExecutor(max_workers=1) as pool:
        held = pool.submit(panel, command)
        for _ in range(10):
            if worker("ss -Hnt state established sport = :2222").stdout.strip():
                break
            time.sleep(.3)
        else:
            raise RuntimeError("no active session")
        for action in ("pause-plan", "retire-plan"):
            need(not held.done() and w.call(action, code=2)["reason_code"] == "DEPLOY_SESSION_ACTIVE",
                 "active connection accepted")
        need(not held.done() and before == w.witness(), "receipt changed")
        need(held.result().stdout.strip() == b"0", "lost deployment session")
    print("PASS active connection prevented both plans, preserved receipt and session")


def unauthorized():
    # Pair-only alias. Require a positive pin on port 22 from this alias first.
    alt = "192.168.247.9"
    route, = json.loads(panel("ip -j route get " + PEER).stdout)
    nic = route["dev"]
    other = json.loads((w.state() / "worker.json").read_text())["interface"]
    panel(f"sudo -n ip addr add {alt}/32 dev {nic}")
    try:
        worker(f"ip route add {alt}/32 dev {other}")
        try:
            base = (f"sudo -n ssh -F /dev/null -o IdentityAgent=none -o IdentitiesOnly=yes -o BatchMode=yes "
                    f"-o UserKnownHostsFile={SHARE}/pin -o GlobalKnownHostsFile=/dev/null "
                    f"-o StrictHostKeyChecking=yes -o HostKeyAlias=worker -o ConnectTimeout=4 "
                    f"-i {SHARE}/deploy -b {alt} ")
            control = panel(base + f"root@{PEER} true", check=False)
            need(control.returncode == 255 and b"Permission denied" in control.stderr, "wrong source control")
            refusal = panel(base + f"-p 2222 root@{PEER} true", check=False)
            need(refusal.returncode == 255 and b"timed out" in refusal.stderr.lower(), "wrong source allowed")
        finally:
            worker(f"ip route del {alt}/32 dev {other}")
    finally:
        panel(f"sudo -n ip addr del {alt}/32 dev {nic}")
    print("PASS other source reaches SSH but cannot reach deployment listener")


def deny(ip, port):
    program = """import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 3).close()
except TimeoutError:
    sys.exit(0)
sys.exit(1)"""
    result = panel("python3 -IB - " + ip + " " + str(port), program.encode(), check=False)
    need(result.returncode == 0, "publication reachable or unproven")


def publication():
    name = "solo-v13-denial"
    cid = worker(f"docker run --restart unless-stopped -d --name {name} -p 9443:80 nginx:alpine").stdout.decode().strip()
    need(len(cid) == 64, "container id")
    try:
        for after in (False, True):
            if after:
                w.reboot()
            ip = worker("docker inspect --format '{{.NetworkSettings.Networks.bridge.IPAddress}}' " + cid).stdout.decode().strip()
            import ipaddress
            need(ipaddress.IPv4Address(ip).is_private and ip.startswith("172."), "bridge")
            worker("curl --noproxy '*' --retry-connrefused --retry 8 -fsS http://127.0.0.1:9443/ | grep -q 'Welcome to nginx'")
            worker(f"curl --noproxy '*' -fsS http://{ip}/ | grep -q 'Welcome to nginx'")
            login(True)
            deny(PEER, 9443)
            panel(f"sudo -n ip route add {ip}/32 via {PEER}")
            try:
                deny(ip, 80)
            finally:
                panel(f"sudo -n ip route del {ip}/32 via {PEER}")
            need(w.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "busy")
            print("PASS published and routed ports denied", "after restart" if after else "before")
    finally:
        worker("docker rm -f " + cid)


def volume():
    name = "solo-v13-volume"
    worker(f"if docker volume inspect {name} >/dev/null 2>&1; then exit 1; fi; docker volume create {name}")
    try:
        need(w.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "volume")
    finally:
        worker("docker volume rm " + name)
    print("PASS volume blocks retirement")


if __name__ == "__main__":
    for action in sys.argv[1:]:
        {"keys": keys, "login": lambda: login(True), "denied": lambda: login(False),
         "active": active, "source": unauthorized, "publication": publication, "volume": volume}[action]()
