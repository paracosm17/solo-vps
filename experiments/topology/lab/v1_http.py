"""Application protocol acceptance on a QMP-owned pair only."""
import http.client
import socket
import ssl
import time

import pair as p
from v1_checks import bind, command
from v1_pair import run

NAME = "app.solo.test"
need = p.lab.require


def client():
    ctx = ssl.create_default_context(cafile=str(p.HOME / "ingress-ca.pem"))
    ctx.set_alpn_protocols(["h2", "http/1.1"])
    tcp = socket.create_connection(("127.0.0.1", p.port("edge", True)), timeout=7)
    conn = ctx.wrap_socket(tcp, server_hostname=NAME)
    need(conn.selected_alpn_protocol() == "http/1.1", "ALPN")
    return conn


def get(conn, host, path="/canary", headers=""):
    request = f"GET {path} HTTP/1.1\r\nHost: {host}\r\n{headers}\r\n"
    conn.sendall(request.encode("ascii"))
    with http.client.HTTPResponse(conn) as response:
        response.begin()
        return response.status, response.read(2048)


def exercise():
    bind()
    command("status")
    marker = run("prod", "cat /opt/solo-lab/uploads/canary")
    with client() as tls:
        need(get(tls, NAME.upper() + ":443") == (200, marker), "normal authority")
        need(get(tls, "panel.solo.test")[0] == 403, "keep-alive authority")
    for host in (NAME + ":8443", NAME + "\r\nHost: panel.solo.test", NAME + "."):
        with client() as tls:
            need(get(tls, host)[0] in (400, 403), "invalid authority")
    print("PASS TLS HTTP/1.1, keepalive, alternate and duplicate authority")
    run("prod", """
test ! -e /opt/solo-lab/echo.php
cat > /opt/solo-lab/echo.php <<'PHP'
<?php
$s = stream_socket_server("tcp://0.0.0.0:8090");
while ($c = stream_socket_accept($s, -1)) {
    stream_set_timeout($c, 8);
    $headers = [];
    fgets($c);
    while (($line = fgets($c)) && trim($line) !== "") {
        [$name, $value] = explode(":", $line, 2);
        $headers[strtolower($name)] = trim($value);
    }
    if (!isset($headers["sec-websocket-key"]) || str_contains(json_encode($headers), "untrusted.test")) {
        fclose($c);
        continue;
    }
    $key = base64_encode(sha1($headers["sec-websocket-key"]."258EAFA5-E914-47DA-95CA-C5AB0DC85B11", true));
    fwrite($c, "HTTP/1.1 101 Switching Protocols\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Accept: $key\\r\\n\\r\\n");
    $frame = stream_get_contents($c, 8);
    if (strlen($frame) === 8 && substr($frame, 0, 2) === "\\x81\\x82") {
        fwrite($c, "\\x81\\x02".(substr($frame, 6, 2) ^ substr($frame, 2, 2)));
    }
    fclose($c);
}
PHP
chmod 644 /opt/solo-lab/echo.php
docker run -d --name solo-lab-ws --network coolify --user 9999 --read-only --cap-drop ALL \
  --entrypoint php -v /opt/solo-lab/echo.php:/echo.php:ro \
  "$(docker inspect -f '{{.Image}}' coolify)" /echo.php
dest=/data/coolify/proxy/dynamic/solo-lab-ws.yml
test ! -e "$dest"
cat > "$dest" <<'EOF'
http:
  routers:
    lab-ws:
      rule: 'Host(`app.solo.test`) && Path(`/ws`)'
      entryPoints: [https]
      service: lab-ws
      tls: {}
  services:
    lab-ws:
      loadBalancer:
        servers:
          - url: http://solo-lab-ws:8090
EOF
chmod 644 "$dest"
""")
    try:
        for _ in range(12):
            time.sleep(2)
            with client() as tls:
                tls.sendall(b"GET /ws HTTP/1.1\r\nHost: app.solo.test\r\nUpgrade: websocket\r\n"
                            b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                            b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                            b"X-Forwarded-Host: untrusted.test\r\nForwarded: host=untrusted.test\r\n\r\n")
                data = b""
                while b"\r\n\r\n" not in data and len(data) < 8192:
                    part = tls.recv(4096)
                    need(part, "short upgrade")
                    data += part
                if not data.startswith(b"HTTP/1.1 101 "):
                    print("handshake", data.splitlines()[0][:40])
                    continue
                need(b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in data, "WebSocket accept")
                tls.sendall(b"\x81\x82\x01\x02\x03\x04ni")
                need(tls.makefile("rb").read(4) == b"\x81\x02ok", "WebSocket data")
                print("PASS WebSocket handshake, masked frame and forwarded headers")
                break
        else:
            print(run("prod", "docker logs --tail=3 solo-lab-ws 2>&1 | cut -c1-120")[:350])
            raise RuntimeError("missing WebSocket")
    finally:
        run("prod", "docker rm -f solo-lab-ws && rm /opt/solo-lab/echo.php /data/coolify/proxy/dynamic/solo-lab-ws.yml")
    run("edge", "chmod 600 /etc/solo-vps/INFRA.md")
    try:
        need(command("status", expected=2)["reason_code"] == "GUIDE_CONFLICT", "guide drift")
    finally:
        run("edge", "chmod 644 /etc/solo-vps/INFRA.md")
    command("status")
    print("PASS guide drift and repair")


if __name__ == "__main__":
    exercise()
