"""Black-box assertions executed only on the separate probe VM."""
import base64
import hashlib
import hmac
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import sys
import time

import dns.resolver

from configs import APEX, CHILD, DIRECT, HOOK, MOVE, PANEL, PROXY, VIA

PUBLIC = ("192.0.2.2", "2001:db8:3::2")
RESTRICTED = ("192.0.2.3", "2001:db8:3::3")
CLIENT = ("192.0.2.10", "2001:db8:3::10")
CF = ("192.0.2.11", "2001:db8:3::11")
ORIGIN = ("198.51.100.2", "2001:db8:4::2")
POLICIES = {DIRECT: "direct", APEX: "direct", CHILD: "direct", PROXY: "cf_proxy",
            VIA: "tunnel_ingress", MOVE: "tunnel_ingress"}
ACCESS = {"X-P3-Access": Path("access").read_text()}
MARKER = Path("expected").read_text()
LOCAL = ("127.0.0.2", "::1")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def resolve(name, v):
    resolver = dns.resolver.Resolver(configure=False)
    resolver.nameservers = ["127.0.0.1"]
    resolver.port = 5053
    answer, = resolver.resolve(name + ".", ("A", "AAAA")[v], lifetime=3)
    return answer.address


def tls(name, ip, port=443, src=None, client=None, ca="ca.crt"):
    ctx = ssl.create_default_context(cafile=ca)
    if client:
        ctx.load_cert_chain(client + ".crt", client + ".key")
    # Literal addresses only. No fallback to public resolvers or a different family.
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    socket.inet_pton(family, ip)
    raw = socket.socket(family)
    try:
        raw.settimeout(9)
        if src:
            raw.bind((src, 0))
        raw.connect((ip, port))
        return ctx.wrap_socket(raw, server_hostname=name)
    except BaseException:
        raw.close()
        raise


def request(name, path="/canary", *, host=None, ip=None, v=0, headers=None, data=None, **kwargs):
    with tls(name, ip or resolve(name, v), **kwargs) as sock:
        serial = sock.getpeercert()["serialNumber"]
        conn = http.client.HTTPConnection("invalid.invalid")
        conn.sock = sock
        conn.request("POST" if data else "GET", path, data,
                     headers={"Host": host or name, "Connection": "close", **(headers or {})})
        with conn.getresponse() as response:
            return (response.status, response.read(8192), response.headers, serial)


def marker(name, policy=None, **kwargs):
    status, body, hdr, serial = request(name, **kwargs)
    require(status == 200 and hashlib.sha256(body).hexdigest() == MARKER
            and hdr.get("X-Site") == name and hdr.get("X-Policy") == (policy or POLICIES[name]),
            f"unexpected {name} status {status}")
    return serial


def refused(name, **kwargs):
    try:
        request(name, **kwargs)
    except (ConnectionRefusedError, ConnectionResetError, TimeoutError,
            ssl.SSLEOFError, ssl.SSLZeroReturnError, http.client.RemoteDisconnected):
        return
    except ssl.SSLError as exc:
        # A client-side name/trust failure alone is never a server-side rejection.
        require(exc.reason in ("TLSV1_UNRECOGNIZED_NAME", "SSLV3_ALERT_HANDSHAKE_FAILURE",
                               "TLSV1_ALERT_UNRECOGNIZED_NAME"), "unexpected TLS error " + str(exc.reason))
        return
    raise ValueError("transport accepted " + name)


def websocket(name):
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    with tls(name, resolve(name, 0)) as sock, sock.makefile("rb") as reader:
        sock.sendall((f"GET /ws HTTP/1.1\r\nHost: {name}\r\nUpgrade: websocket\r\n"
                      "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                      f"Sec-WebSocket-Key: {key}\r\n\r\n").encode())
        require(b" 101 " in reader.readline(256), "websocket upgrade")
        hdr = http.client.parse_headers(reader)
        value = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        require(hdr["Sec-WebSocket-Accept"] == base64.b64encode(value).decode(), "websocket handshake")
        payload = secrets.token_hex(10).encode()
        mask = secrets.token_bytes(4)
        sock.sendall(bytes([129, len(payload) + 128]) + mask +
                     bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))
        require(reader.read(2) == bytes([129, len(payload)]) and reader.read(len(payload)) == payload,
                "websocket echo")


def control():
    for v in (0, 1):
        marker(DIRECT, ip=ORIGIN[v], port=9443)
        with tls("app.solo.test", ORIGIN[v], ca="fixture.crt") as sock:
            sock.sendall(b"GET /canary HTTP/1.1\r\nHost: app.solo.test\r\nConnection: close\r\n\r\n")
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                require(response.status == 200 and hashlib.sha256(response.read()).hexdigest() == MARKER,
                        "published Docker positive control")


def sealed():
    for ip in ORIGIN:
        for port in (443, 9443):
            with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET) as sock:
                sock.settimeout(1.5)
                try:
                    sock.connect((ip, port))
                except TimeoutError:
                    continue
                raise ValueError("origin reachable")
    for ip in ORIGIN:
        with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"p3-filter-control", (ip, 443))


def direct():
    for v in (0, 1):
        for name in (DIRECT, APEX):
            require(resolve(name, v) == PUBLIC[v], "direct DNS")
            marker(name, v=v)
        for name in (CHILD, "red.demo.p3.test", "a.b.demo.p3.test"):
            require(resolve(name, v) == PUBLIC[v], "wildcard DNS")
            refused(name, v=v)
        for name in ("unknown.p3.test", "foreign.test", PROXY, PANEL, HOOK, VIA, MOVE):
            refused(name, ip=PUBLIC[v])
        for other in (PANEL, APEX, VIA, "foreign.test"):
            require(request(DIRECT, host=other, v=v)[0] == 421, "authority mismatch")
    websocket(DIRECT)


def wildcard():
    for v in (0, 1):
        require(resolve(CHILD, v) == PUBLIC[v], "child DNS")
        marker(CHILD, v=v)
        marker(APEX, v=v)
        refused("red.demo.p3.test", v=v)
        refused("a.b.demo.p3.test", v=v)
        require(request(CHILD, host=APEX, v=v)[0] == 421, "cross site")
    with tls(CHILD, PUBLIC[0]) as sock:
        require(("DNS", "*.demo.p3.test") in sock.getpeercert()["subjectAltName"], "wildcard SAN")
        with sock.makefile("rb") as reader:
            for name, expected in ((CHILD, 200), (DIRECT, 421)):
                sock.sendall(f"GET /canary HTTP/1.1\r\nHost: {name}\r\n\r\n".encode())
                require(int(reader.readline().split()[1]) == expected, "keepalive host")
                headers = http.client.parse_headers(reader)
                if expected == 200:
                    reader.read(int(headers["Content-Length"]))


def proxy():
    for v in (0, 1):
        require(resolve(PROXY, v) == LOCAL[v], "proxy DNS")
        marker(PROXY, v=v)
        ip = RESTRICTED[v]
        marker(PROXY, ip=ip, src=CF[v], client="zone")
        refused(PROXY, ip=ip, src=CLIENT[v], client="zone", headers={"CF-Connecting-IP": CF[v]})
        for client in (None, "foreign"):
            require(request(PROXY, ip=ip, src=CF[v], client=client)[0] == 400, "zone mTLS")
        for name in (DIRECT, VIA, PANEL, HOOK, MOVE):
            refused(name, ip=ip, src=CF[v], client="zone")
        require(request(PROXY, ip=ip, src=CF[v], client="zone", host=PANEL)[0] == 421, "cf host")
    websocket(PROXY)


def panel():
    for v in (0, 1):
        require(request(PANEL, "/api/health", v=v)[0] == 403, "missing access")
        status, data, _, _ = request(PANEL, "/api/health", headers=ACCESS, v=v)
        require(status == 200 and hashlib.sha256(data).hexdigest() == Path("health").read_text(), "panel health")
    require(request(PANEL, "/api/health", headers={"X-P3-Access": "fake"})[0] == 403, "wrong access")


def events():
    panel()
    require(request(HOOK, "/api/health")[0] == 404, "exposed API")
    require(request(HOOK, "/events", host=PANEL)[0] == 421, "hook authority")
    require(request(PANEL, "/events", headers=ACCESS)[0] == 404, "panel path")
    body = b"event"
    ident = secrets.token_hex(16)
    for offset, payload, expected in ((-120, body, 403), (0, b"altered", 403), (0, body, 202), (0, body, 409)):
        stamp = str(int(time.time()) + offset)
        sig = hmac.digest(Path("events.key").read_bytes(), f"{stamp}.{ident}.".encode() + body, "sha256")
        headers = {"X-Event-Time": stamp, "X-Event-ID": ident, "X-Signature": sig.hex()}
        result = request(HOOK, "/events", headers=headers, data=payload)
        require(result[0] == expected, "webhook policy")


def tunnels():
    for v in (0, 1):
        marker(VIA, v=v)
        marker(MOVE, v=v)
    websocket(VIA)
    events()


def offline():
    for v in (0, 1):
        refused(DIRECT, v=v)
    require(request(VIA)[0] in (502, 504), "expected ingress failure")
    events()


def lost_edge():
    require(request(VIA)[0] == 502, "ingress connector loss")
    marker(DIRECT)
    events()


def lost_prod():
    require(request(PANEL, "/api/health", headers=ACCESS)[0] == 502, "prod connector loss")
    require(request(PANEL, "/api/health")[0] == 403, "access lost")
    require(request(HOOK, "/events")[0] == 502, "webhook fallback")
    marker(VIA)


def switched():
    marker(MOVE, policy="tunnel_prod")
    refused(MOVE, ip="127.0.0.1", port=17443)
    marker(VIA)
    events()


def save():
    current = {h: marker(h) for h in POLICIES}
    current["origin-proxy"] = marker(PROXY, ip=RESTRICTED[0], src=CF[0], client="zone")
    current["panel"] = request(PANEL, "/api/health", headers=ACCESS)[3]
    current["hook"] = request(HOOK, "/events")[3]
    Path("serials").write_text(json.dumps(current))


def renewed():
    old = json.loads(Path("serials").read_text())
    save()
    new = json.loads(Path("serials").read_text())
    require(all(new[k] != old[k] for k in old), "unchanged certificate")
    events()


def invalid():
    require(request(PROXY)[0] == 502, "wrong upstream trust")
    marker(DIRECT)


def final():
    # Liveness only. Do not submit events or trigger faults from status.
    for v in (0, 1):
        for name in (DIRECT, CHILD, APEX, PROXY, VIA):
            marker(name, v=v)
        marker(MOVE, policy="tunnel_prod", v=v)
    panel()
    require(request(HOOK, "/api/health")[0] == 404, "exposed API")


if __name__ == "__main__":
    checks = (control, sealed, direct, wildcard, proxy, tunnels, lost_edge, lost_prod, offline,
              save, renewed, switched, invalid, final)
    for arg in sys.argv[1:]:
        next(fn for fn in checks if fn.__name__ == arg)()
        print("PASS", arg, flush=True)
