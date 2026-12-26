"""Existing-network rehearsal. Only the isolated guests from pair.py are accepted."""
import hashlib
import json
from pathlib import Path
import shlex
import ssl
import socket
import sys
import time

import pair as p
from scripts.operator_versions import TRAEFIK_383_INDEX

need = p.lab.require
BASE = "/opt/solo-v11"
HERE = Path(__file__).parent
EDGE = "192.168.247.1"
P, E = "prod", "edge"
HUB = "hub.solo.test"
GUEST = "guest.solo.test"
TICKET = "rv-" + "a"*44 + "." + HUB
CERTS = p.HOME/"v11-ca.crt"


def run(node, cmd, data=b"", *, cwd=True):
    need(node in (P, E), "node")
    prefix = "set -euo pipefail; umask 077; " + ("cd "+BASE+"; " if cwd else "")
    op = ("" if node == E else "sudo -n ")+"bash -c "+shlex.quote(prefix+cmd)
    return p.invoke(node, op, data, root=node == E).stdout


def write(node, file, data):
    run(node, f"cat >{file}.part && mv -T {file}.part {file}", data if isinstance(data, bytes) else data.encode())


def unit(node, name, command, options="", *, start=True):
    name = "lab11-"+name
    write(node, name+".service", f"""[Unit]
After=network-online.target
Wants=network-online.target
[Service]
WorkingDirectory={BASE}
{options}
ExecStart={command}
Restart=on-failure
RestartSec=2s
[Install]
WantedBy=multi-user.target
""")
    run(node, f"install -m644 {name}.service /etc/systemd/system; systemctl daemon-reload; systemctl enable {name}")
    if start:
        run(node, f"systemctl restart {name}; sleep 1; systemctl is-active --quiet {name}")


def setup():
    for node in (E, P):
        run(node, f"""test "$(systemd-detect-virt)" = kvm
grep -q '^VERSION_ID="24.04"' /etc/os-release
mkdir -m700 {BASE}""", cwd=False)
    run(E, """! command -v docker
useradd -m -s /bin/bash relay11
install -d -m700 -o relay11 -g relay11 /home/relay11/.ssh""")
    run(P, """ssh-keygen -q -t ed25519 -N '' -f relay
mkdir -m700 dynamic
echo 0 >until
ip -4 addr show |grep -q '192.168.247.2/30'""")
    host = run(E, "cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub")
    write(P, "known", EDGE.encode()+b" "+host)
    restrictions = ('restrict,port-forwarding,command="/bin/false",'
                    'permitlisten="127.0.0.1:19001",permitlisten="127.0.0.1:19002",'
                    'permitlisten="127.0.0.1:19003" ')
    write(E, "authorized", restrictions+run(P, "cat relay.pub").decode())
    run(E, """install -m600 -o relay11 -g relay11 authorized /home/relay11/.ssh/authorized_keys
cat > /etc/ssh/sshd_config.d/80-lab-relay.conf <<'EOF'
Match User relay11
  AllowTcpForwarding remote
  AllowStreamLocalForwarding no
  PermitListen 127.0.0.1:19001 127.0.0.1:19002 127.0.0.1:19003
  MaxSessions 0
Match all
EOF
sshd -t
systemctl reload ssh""")
    run(P, """cat > closed.nft <<'EOF'
table inet fixture_origin {
 chain sealed {
  type filter hook prerouting priority -315; policy accept;
  iifname != "lo" fib daddr type local tcp dport {80,443,6001,6002,8000,18081,18300,18443,18444} drop
  iifname != "lo" fib daddr type local udp dport 443 drop
 }
}
EOF
nft -c -f closed.nft
cat > /etc/systemd/system/lab11-guard.service <<'EOF'
[Unit]
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target docker.service
Wants=network-pre.target
[Service]
Type=oneshot
ExecStart=/usr/sbin/nft -f /opt/solo-v11/closed.nft
RemainAfterExit=yes
[Install]
WantedBy=sysinit.target
EOF
systemctl daemon-reload
systemctl enable --now lab11-guard""")
    print("PASS restricted relay login and guest-only origin policy")


def certificates(node, suffix):
    run(node, """if ! test -f issuer.key; then
openssl req -x509 -newkey rsa:2048 -nodes -days 3 -subj '/CN=Lab issuer' -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout issuer.key -out ca.crt
fi""")
    names = ("preview.solo.test", "stats.solo.test", "demo.solo.test") if node == E else (HUB, "*."+HUB, GUEST)
    run(node, f"""openssl req -new -newkey rsa:2048 -nodes -subj '/CN={names[0]}' -keyout {suffix}.key -out {suffix}.csr
echo 'subjectAltName={",".join("DNS:"+v for v in names)}' >names
openssl x509 -req -days 2 -CA ca.crt -CAkey issuer.key -CAcreateserial -extfile names -in {suffix}.csr -out {suffix}.crt
openssl verify -CAfile ca.crt -verify_hostname {names[0]} {suffix}.crt""")


def backend():
    certificates(P, "first")
    certificates(E, "first")
    CERTS.write_bytes(run(P, "cat ca.crt")+run(E, "cat ca.crt"))
    write(P, "sites.py", (HERE/"v11_sites.py").read_bytes())
    unit(P, "sites", "/usr/bin/python3 -IB /opt/solo-v11/sites.py")
    tick = chr(96)
    routers = {}
    for name, hosts, entry in (("normal", [HUB, "demo."+HUB, TICKET], "main"), ("guest", [GUEST], "guest")):
        routers[name] = {"entryPoints": [entry], "rule": " || ".join(f"Host({tick}{k}{tick})" for k in hosts),
                         "service": "app", "tls": {"options": name}}
    # Attach each TLS policy on both entrypoints, but never forward a request on the wrong path.
    for name, router in list(routers.items()):
        opposite = "guest" if name == "normal" else "main"
        routers["deny-"+name] = dict(router, entryPoints=[opposite], service="noop@internal")
    write(P, "dynamic/routes.yaml", json.dumps(dict(http=dict(routers=routers, services={
        "app": {"loadBalancer": {"servers": [{"url": "http://127.0.0.1:18300"}]}}}),
        tls={"options": {"normal": {"minVersion": "VersionTLS12"}, "guest": {"minVersion": "VersionTLS13"}},
             "certificates": [{"certFile": "/tls/first.crt", "keyFile": "/tls/first.key"}]})))
    run(P, f"""mkdir -p tls; cp first.crt first.key tls/
docker run --name lab11-proxy --restart unless-stopped --network host -d --read-only --cap-drop ALL \
 -v "$PWD/dynamic:/dynamic:ro" -v "$PWD/tls:/tls:ro" docker.io/library/traefik:v3.8.3@{TRAEFIK_383_INDEX} \
 --providers.file.directory=/dynamic --providers.file.watch=true --entrypoints.main.address=127.0.0.1:18443 \
 --entrypoints.guest.address=127.0.0.1:18444 --entrypoints.guest.proxyprotocol.trustedips=127.0.0.1/32 \
 --global.checknewversion=false --global.sendanonymoususage=false""")
    unit(P, "channel", "/usr/bin/ssh -F /dev/null -NT -oBatchMode=yes -oIdentitiesOnly=yes "
         "-oStrictHostKeyChecking=yes -oUserKnownHostsFile=/opt/solo-v11/known -oGlobalKnownHostsFile=/dev/null "
         "-oExitOnForwardFailure=yes -oServerAliveInterval=5 -oServerAliveCountMax=2 -i /opt/solo-v11/relay "
         "-R 127.0.0.1:19001:127.0.0.1:18443 -R 127.0.0.1:19002:127.0.0.1:18444 "
         "-R 127.0.0.1:19003:127.0.0.1:18300 relay11@"+EDGE)
    print("PASS independent TLS origin and outbound reverse SSH")


def front():
    write(E, "Caddyfile", """{
    admin off
    auto_https off
    servers {
        protocols h1 h2
    }
}
https://preview.solo.test:19443, https://stats.solo.test:19443, https://demo.solo.test:19443 {
    bind 127.0.0.1
    tls first.crt first.key
    reverse_proxy 127.0.0.1:19003 {
        header_up -Forwarded
        header_up -X-Test-Override
    }
}
""")
    unit(E, "exceptions", "/usr/bin/caddy run --config /opt/solo-v11/Caddyfile --adapter caddyfile")
    write(E, "entry.cfg", r"""global
    maxconn 128
defaults
    mode tcp
    timeout client 8s
    timeout server 8s
    timeout connect 3s
frontend tls
    bind :443
    tcp-request inspect-delay 2s
    acl main req.ssl_sni -i hub.solo.test
    acl wildcard req.ssl_sni -m reg ^[a-z0-9-]+\.hub\.solo\.test$
    acl guest req.ssl_sni -i guest.solo.test
    acl local_tls req.ssl_sni -i preview.solo.test stats.solo.test demo.solo.test
    acl preview req.ssl_sni -i preview.solo.test
    tcp-request content reject if { req.ssl_hello_type 1 } !main !wildcard !guest !local_tls
    tcp-request content accept if { req.ssl_hello_type 1 }
    use_backend origin if main or wildcard
    use_backend withidentity if guest
    use_backend preview_tls if preview
    use_backend exceptions if local_tls
backend origin
    server target 127.0.0.1:19001
backend withidentity
    server target 127.0.0.1:19002 send-proxy-v2
backend preview_tls
    server local 127.0.0.1:19444 send-proxy-v2
frontend preview_hop
    bind 127.0.0.1:19444 accept-proxy
    default_backend exceptions
backend exceptions
    server local 127.0.0.1:19443
""")
    run(E, "haproxy -c -f entry.cfg")
    unit(E, "entry", "/usr/sbin/haproxy -db -f /opt/solo-v11/entry.cfg")
    print("PASS HAProxy SNI and three local exceptions")



def request(host, path="/", headers=(), node=E):
    args = ["curl", "-q", "--noproxy", "*", "--http2", "--max-time", "6", "-sS", "--cacert", CERTS,
            "--connect-to", host+":443:127.0.0.1:"+str(p.port(node, True)), "-w", "\n%{http_code} %{http_version}"]
    for value in headers:
        args.extend(["-H", value])
    result = p.sp.run([*args, "https://"+host+path], capture_output=True, timeout=10)
    if result.returncode:
        return None
    body, status = result.stdout.rsplit(b"\n", 1)
    return status, body


def matrix():
    need(request(HUB) == (b"200 2", b"home"), "HTTPS/h2")
    need(request(HUB, "/large") == (b"200 2", b"synthetic"*131072), "large asset")
    for name in (GUEST, HUB, "panel.solo.test"):
        need(request(name, node=P) is None, "origin bypass")
    need(request(GUEST, headers=["X-Real-Ip: 198.51.100.1"]) == (b"200 2", b"guest"), "guest")
    for current, other in ((HUB, GUEST), (GUEST, HUB)):
        need(request(current, headers=["Host: "+other])[0] == b"421 2", "misdirected h2")
    for host in ("panel.solo.test", "unknown.solo.test", "more.demo."+HUB):
        need(request(host) is None, "unexpected route")
    for name in ("stats", "preview", "demo"):
        host = name+".solo.test"
        need(request(host, headers=["Forwarded: bad", "X-Test-Override: bad"]) == (b"200 2", b"exception"),
             "exception headers")
        need(request(host, "/api/private")[0].startswith(b"404"), "API exposure")
    run(P, "touch published; echo $(($(date +%s)+90)) >until")
    need(request("demo."+HUB) == (b"200 2", b"preview"), "publish")
    need(request(TICKET)[0] == b"403 2", "anonymous ticket")
    ticket = ["X-Ticket: synthetic"]
    need(request(TICKET, headers=ticket) == (b"200 2", b"review"), "valid ticket")
    run(P, "unlink published; echo 0 >until")
    need(request(TICKET, headers=ticket)[0] == b"403 2" and request("demo."+HUB)[0] == b"404 2", "withdrawal")
    context = ssl.create_default_context(cafile=CERTS)
    with socket.create_connection(("127.0.0.1", p.port(E, True)), timeout=4) as tcp:
        with context.wrap_socket(tcp, server_hostname=HUB) as ws:
            ws.sendall(b"GET /socket HTTP/1.1\r\nHost: hub.solo.test\r\nUpgrade: websocket\r\n"
                       b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                       b"Sec-WebSocket-Key: MDEyMzQ1Njc4OUFCQ0RFRg==\r\n\r\n")
            data = b""
            while len(data) <= 4096 and not data.endswith(b"\x81\x05ready"):
                part = ws.recv(1024)
                if not part:
                    break
                data += part
            need(data.startswith(b"HTTP/1.1 101") and data.endswith(b"\x81\x05ready"), "socket")
    print("PASS h2, 421, exact SNI, ticket, publish/revoke, 1152 KiB, WebSocket, Caddy and denied origin")


def administrative():
    # Stand in for the independent connector using a request inside the guest.
    run(P, """curl -qfsS --noproxy '*' --resolve panel.solo.test:443:127.0.0.1 https://panel.solo.test/api/health >/dev/null
test "$(curl -qfsS -H 'Host: assets.solo.test' http://127.0.0.1:18300/images/test)" = asset
test "$(curl -qfsS -H 'Host: hooks.solo.test' -H 'X-Fixture: valid' http://127.0.0.1:18300/hook/one)" = accepted-without-delivery
for path in hook/one hook/one/more; do
    test "$(curl -qs -o /dev/null -w '%{http_code}' -H 'Host: hooks.solo.test' http://127.0.0.1:18300/$path)" = 404
done
nft list chain inet fixture_origin sealed |grep -q drop
test "$(docker port coolify 8080)" = 127.0.0.1:8000""")
    print("PASS local panel and independent simulated connector paths")


def wait_for_route():
    for _ in range(45):
        if request(HUB) == (b"200 2", b"home"):
            return
        time.sleep(2)
    raise ValueError("route did not recover")


def failures():
    administrative()
    for node, unit_name in ((P, "channel"), (E, "entry")):
        run(node, f"systemctl stop lab11-{unit_name}")
        try:
            need(request(HUB) is None and request(HUB, node=P) is None, "open path")
            administrative()
        finally:
            run(node, f"systemctl start lab11-{unit_name}")
        wait_for_route()
    run(P, """docker run -d --rm --name lab11-extra --entrypoint php -p 18081:8080 \
        "$(docker inspect -f '{{.Image}}' coolify)" -S 0.0.0.0:8080
sleep 2
curl -qs --max-time 5 http://127.0.0.1:18081/ >/dev/null""")
    try:
        run(E, "if curl -q --max-time 3 -s http://192.168.247.2:18081/; then exit 1; fi")
    finally:
        run(P, "docker stop lab11-extra")
    print("PASS broken relay, stopped ingress, independent panel, extra Docker port blocked")


def leaf():
    context = ssl.create_default_context(cafile=CERTS)
    with socket.create_connection(("127.0.0.1", p.port(E, True)), timeout=4) as tcp:
        with context.wrap_socket(tcp, server_hostname=HUB) as client:
            return hashlib.sha256(client.getpeercert(binary_form=True)).digest()


def renewal():
    previous = leaf()
    certificates(P, "renewed")
    run(P, """if cmp -s <(openssl x509 -in renewed.crt -pubkey -noout) <(openssl pkey -in first.key -pubout); then exit 1; fi
cmp -s <(openssl x509 -in renewed.crt -pubkey -noout) <(openssl pkey -in renewed.key -pubout)""")
    need(leaf() == previous, "old process lost")
    run(P, """cp renewed.key renewed.crt tls/
sed 's@/tls/first\\.@/tls/renewed.@g' dynamic/routes.yaml > next.yaml
mv -T next.yaml dynamic/routes.yaml""")
    for _ in range(25):
        if leaf() != previous:
            break
        time.sleep(1)
    need(leaf() != previous and request(HUB) == (b"200 2", b"home"), "renewal")
    print("PASS mismatched pair rejected before switch and live TLS leaf changed")


def reboot(node):
    need(node in (E, P), "guest only")
    old = run(node, "cat /proc/sys/kernel/random/boot_id")
    run(node, "systemd-run --quiet --collect --on-active=3 /usr/bin/systemctl reboot")
    time.sleep(10)
    for _ in range(130):
        try:
            if old != run(node, "cat /proc/sys/kernel/random/boot_id"):
                break
        except (OSError, RuntimeError, p.sp.SubprocessError):
            pass
        time.sleep(3)
    need(old != run(node, "cat /proc/sys/kernel/random/boot_id"), "boot")
    wait_for_route()
    administrative()
    need(request(HUB, node=P) is None and request("panel.solo.test") is None, "post-boot bypass")
    print("PASS reboot", node, "strict TLS, independent panel and origin denial")
