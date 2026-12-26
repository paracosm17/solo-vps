"""P3 lab driver. Targets are local, marker-bound KVM guests only."""
import hashlib
import json
import secrets
import shlex
import sys
import time
from unittest.mock import patch

import pair as p
from routing import configs, provider

HERE = p.HERE / "routing"
DIR = "/run/solo-p3"
need = p.lab.require


def run(node, command, data=b"", *, cwd=True):
    admin = node == "probe"
    prefix = "umask 077; " + (f"cd {DIR}; " if cwd else "")
    args = ("" if admin else "sudo -n ") + "bash -euo pipefail -c " + shlex.quote(prefix + command)
    with patch.object(p, "NODES", ("prod", "edge", "probe")):
        return p.invoke(node, args, data, root=admin, timeout=1200).stdout


def put(node, name, raw):
    run(node, "cat >" + shlex.quote(name + ".tmp") + "; mv -T " +
        shlex.quote(name + ".tmp") + " " + shlex.quote(name), raw)


def source(node, name):
    put(node, name, (HERE / name).read_bytes())


def packages(node):
    names = {"probe": "nginx-core certbot pebble python3-dnspython curl openssl",
             "prod": "nginx-core", "edge": "haproxy"}[node]
    run(node, f"""test "$(systemd-detect-virt)" = kvm
test "$(dpkg --print-architecture)" = amd64
grep -q '^VERSION_ID="24.04"' /etc/os-release
if ! test -d {DIR}; then mkdir -m 700 {DIR}; fi
test "$(stat -c %u:%a:%F {DIR})" = "0:700:directory"
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update -qq
SYSTEMD_OFFLINE=1 apt-get -y --no-install-recommends install {names} > {DIR}/apt.log
""", cwd=False)
    print("PACKAGES", node)


def issue():
    for name in ("authority.py", "issue.sh"):
        source("probe", name)
    need(run("probe", "bash issue.sh").endswith(b"DNS01_OK\n"), "local ACME")
    print("PASS local ACME DNS-01")


def provision():
    run("probe", "test -s ca.crt; test -s validated")
    for node in ("edge", "prod"):
        packages(node)
    for node in ("probe", "prod", "edge"):
        source(node, "network.sh")
        run(node, "bash network.sh " + node)
    source("probe", "configs.py")
    source("probe", "client.py")
    source("prod", "events.py")
    expected = run("prod", "sha256sum /opt/solo-lab/uploads/canary").split()[0]
    health = run("prod", "curl -qfsS --noproxy '*' --max-time 5 http://127.0.0.1:8000/api/health")
    need(health.strip(), "empty panel health")
    put("probe", "expected", expected)
    put("probe", "health", hashlib.sha256(health).hexdigest().encode())
    put("probe", "fixture.crt", run("prod", "cat /opt/solo-lab/ca.crt"))
    event_key = secrets.token_bytes(32)
    for node in ("probe", "prod"):
        put(node, "events.key", event_key)
    put("probe", "access", secrets.token_hex(32).encode())
    run("prod", """if systemctl is-active --quiet p3-events; then
    systemctl restart p3-events
else
    systemd-run -q --unit=p3-events --working-directory="$PWD" /usr/bin/python3 -IB events.py
fi""")
    deliver()
    connectors()


def deliver():
    for file in ("origin.crt", "origin.key", "zone.ca"):
        put("prod", file, run("probe", "cat " + file))


def connectors():
    # Separate outbound transports. Only loopback remote listeners on the probe.
    host = run("probe", "cat /etc/ssh/ssh_host_ed25519_key.pub")
    for role, ip, port, target in (
        ("edge", "192.0.2.10", 17443, 443),
        ("prod", "198.51.100.10", 17444, configs.LOCAL_PORT),
    ):
        login = "p3-" + role
        pub = run(role, """if ! test -e identity; then ssh-keygen -q -t ed25519 -N '' -f identity; fi
cat identity.pub""")
        put(role, "pins", ip.encode() + b" " + host)
        put("probe", login + ".pub", f'restrict,port-forwarding,permitlisten="127.0.0.1:{port}" '.encode() + pub)
        run("probe", f"""if ! test -e {login}.created; then
    useradd -m -s /usr/sbin/nologin {login}
    touch {login}.created
fi
install -d -m 0700 -o {login} /home/{login}/.ssh
install -m 0600 -o {login} {login}.pub /home/{login}/.ssh/authorized_keys""")
        put(role, "connector.sh", f"""exec /usr/bin/ssh -NT -F /dev/null -o IdentitiesOnly=yes \
-o UserKnownHostsFile={DIR}/pins -o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=yes \
-o BatchMode=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=5 -i {DIR}/identity \
-R 127.0.0.1:{port}:127.0.0.1:{target} {login}@{ip}
""".encode())
    put("probe", "ssh.conf", b"""Match User p3-edge,p3-prod
    AuthenticationMethods publickey
    AllowTcpForwarding remote
    MaxSessions 0
    AllowStreamLocalForwarding no
    PermitTunnel no
    GatewayPorts no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTTY no
Match all
""")
    run("probe", """install -m 0600 ssh.conf /etc/ssh/sshd_config.d/99-solo-p3.conf
/usr/sbin/sshd -t && systemctl reload ssh""")
    for role in ("edge", "prod"):
        connector(role, True)


def connector(role, up):
    port = 17443 if role == "edge" else 17444
    if up:
        run(role, f"""if ! systemctl is-active --quiet p3-connector; then
    systemd-run -q --collect --unit=p3-connector /bin/bash {DIR}/connector.sh
fi""")
    else:
        run(role, "systemctl stop p3-connector")
    for _ in range(15):
        bound = run("probe", f"ss -lntH 'sport = :{port}'")
        if (not up and not bound) or (up and f"127.0.0.1:{port} ".encode() in bound):
            return
        time.sleep(.3)
    raise ValueError(role + " connector state")


def activate(role, content):
    """Validate then publish by rename. Recovery covers config only, never certificate files."""
    if role == "edge":
        binary = "/usr/sbin/haproxy"
        check = binary + " -c -f stage"
        start = binary + " -db -f " + DIR + "/active"
    else:
        binary = "/usr/sbin/nginx -p " + DIR + "/"
        check = binary + " -t -c stage"
        start = binary + " -c active -g 'daemon off;'"
    put(role, "stage", content.encode())
    run(role, f"""{check}
if test -f active; then cp active previous; fi
mv -T stage active
launch() {{
    if systemctl is-active --quiet p3-router; then
        systemctl restart p3-router || return 1
    else
        systemd-run -q --collect --working-directory="$PWD" --unit=p3-router {start} || return 1
    fi
    sleep .35
    systemctl is-active --quiet p3-router
}}
if ! launch; then
    if test -f previous; then
        mv -T previous active
        launch
    fi
    exit 1
fi""")


def front(moved=False, bad=False):
    token = run("probe", "cat access").decode()
    spec = configs.front(moved, token)
    if bad:
        spec = spec.replace("proxy_ssl_trusted_certificate /run/solo-p3/ca.crt",
                            "proxy_ssl_trusted_certificate /run/solo-p3/foreign.ca")
    activate("probe", spec)


def probe(*tests):
    out = run("probe", "python3 -Bu client.py " + " ".join(map(shlex.quote, tests)))
    need(out.decode().splitlines() == ["PASS " + t for t in tests], "probe incomplete")
    print("PASS", *tests, flush=True)


def counters():
    doc = json.loads(run("prod", "nft -j list table inet solo_p3"))
    counts = {}
    for row in doc["nftables"]:
        expr = row.get("rule", {}).get("expr", [])
        if any(rule.get("match", {}).get("left") == {"payload": {"protocol": "udp", "field": "dport"}}
               and rule["match"]["right"] == 443 for rule in expr):
            family, = [rule["match"]["right"] for rule in expr
                       if rule.get("match", {}).get("left") == {"meta": {"key": "nfproto"}}]
            counts[family], = [rule["counter"]["packets"] for rule in expr if "counter" in rule]
            need(any("drop" in rule for rule in expr), "UDP rule")
    need(set(counts) == {"ipv4", "ipv6"}, "UDP families")
    return counts


def outage():
    edge = p.lab.owned(p.work("edge"))
    monitor = p.lab.monitor
    need(monitor(edge, "query-status")["running"], "ingress not running")
    try:
        monitor(edge, "stop")
        need(monitor(edge, "query-status")["status"] == "paused", "ingress still running")
        probe("offline")
    finally:
        monitor(edge, "cont")
    need(monitor(edge, "query-status")["running"], "ingress failed to resume")
    probe("tunnels")


def seal_origin():
    tables = json.loads(run("prod", "nft -j list tables"))["nftables"]
    if any(row.get("table", {}).get("name") == "solo_p3" and row["table"]["family"] == "inet"
           for row in tables):
        print("REPEAT origin already sealed, baseline not measured")
        return "REPEAT"
    probe("control")
    run("prod", "bash network.sh seal")
    print("PASS new origin filter")
    return "FULL"


def matrix():
    import mini

    data = mini.read()
    need(data["index"] == len(mini.ACTIONS), "incomplete P2")
    mini.check_completed(data)
    control = provider.exercise()
    control.verify(False)
    source("probe", "client.py")
    activate("prod", configs.origin(False, False))
    activate("edge", configs.haproxy(False))
    coverage = seal_origin()
    prior = counters()
    probe("sealed", "direct")
    after = counters()
    need(all(after[k] > prior[k] for k in prior), "missing UDP drops")
    print("PASS dual-stack UDP drop counters")
    before = run("probe", "sha256sum authority.py; systemctl show p3-authority -p InvocationID")
    activate("prod", configs.origin(True, False))
    probe("wildcard")
    need(before == run("probe", "sha256sum authority.py; systemctl show p3-authority -p InvocationID"),
         "DNS changed")
    front()
    probe("proxy")
    try:
        front(bad=True)
        probe("invalid")
    finally:
        front()
    probe("proxy", "tunnels", "save")
    for role in ("edge", "prod"):
        try:
            connector(role, False)
            probe("lost_" + role)
        finally:
            connector(role, True)
        probe("tunnels")
    outage()
    previous = int(run("probe", "wc -l <validated"))
    issue()
    need(int(run("probe", "wc -l <validated")) > previous, "no new DNS challenges")
    deliver()
    activate("prod", configs.origin(True, False))
    front()
    probe("renewed", "wildcard", "proxy", "tunnels")
    # Remove the old path before publishing the new one.
    activate("edge", configs.haproxy(True))
    activate("prod", configs.origin(True, True))
    control.switch(provider.ZONE, configs.MOVE, 1)
    control.verify(True)
    front(moved=True)
    probe("switched", "sealed")
    mini.check_completed(data)
    mini.verify()
    print("PASS P3", coverage)


if __name__ == "__main__":
    if sys.argv[1:] == ["issuer"]:
        packages("probe")
        issue()
    elif sys.argv[1:] == ["prepare"]:
        import mini

        state = mini.read()
        need(state["index"] == len(mini.ACTIONS), "incomplete P2")
        mini.check_completed(state)
        provision()
    elif sys.argv[1:] == ["test"]:
        matrix()
    elif sys.argv[1:] == ["status"]:
        import mini

        try:
            state = mini.read()
            need(state["index"] == len(mini.ACTIONS), "incomplete P2")
            mini.check_completed(state)
            need(run("probe", "python3 -Bu client.py final") == b"PASS final\n", "route probe")
        except Exception:
            print(json.dumps(dict(schema=1, lab="P3", status="UNKNOWN", next="CHECK_LAB")))
            raise SystemExit(2)
        print(json.dumps(dict(schema=1, lab="P3", check="LIVENESS", status="PASS",
                              provider="SIMULATED", next="REVIEW")))
    else:
        raise SystemExit(2)
