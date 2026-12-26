"""Two private client paths for P5. No general proxy, DNS change or firewall edits."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import cutover as c
from cutover import APP, TIMEOUT, digest, need, p

INTERVAL = 0.5
NAMES = ("single", "mini")


def origin(name):
    if name == "single":
        # Pinned SSH to a fixed HTTPS GET on the application machine itself.
        result = p.invoke("prod", "curl -qfsS --max-time 3 --noproxy '*' "
                          "--resolve app.solo.test:443:127.0.0.1 "
                          "--cacert /usr/local/share/ca-certificates/solo-lab.crt "
                          "https://app.solo.test/canary", timeout=TIMEOUT)
    else:
        need(name == "mini", "route")
        result = subprocess.run(["curl", "-qfsS", "--max-time", "3", "--noproxy", "*",
                                 "--connect-to", APP + ":443:127.0.0.1:" + str(p.port("edge", True)),
                                 "--cacert", p.HOME / "certificate.crt", "https://" + APP + "/canary"],
                                timeout=TIMEOUT, capture_output=True, check=True)
    return result.stdout


class Gate(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        body = b""
        before = c.current_selection(self.server.key)
        if self.headers.get_all("Host") != [APP] or self.path != "/canary":
            code = 403
        elif self.server.name != before["route"]:
            code = 410
        else:
            body = origin(self.server.name)
            need(digest(body) == self.server.canary, "unexpected bytes")
            if before != c.current_selection(self.server.key):
                code, body = 410, b""
            else:
                code = 200
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Listener(ThreadingHTTPServer):
    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(TIMEOUT)
        try:
            conn = self.context.wrap_socket(sock, server_side=True)
        except Exception:
            sock.close()
            raise
        conn.settimeout(120)
        return conn, address

    def handle_error(self, *_):
        # Clients count failed and timed-out connections. Do not log the payload.
        pass


@contextmanager
def listeners(key, canary):
    pool = {}
    with tempfile.TemporaryDirectory(dir=p.HOME) as folder:
        cert, private = Path(folder) / "ca.crt", Path(folder) / "local.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=" + APP, "-addext", "subjectAltName=DNS:" + APP,
                        "-keyout", private, "-out", cert], check=True, capture_output=True, timeout=20)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, private)
        tls.sni_callback = lambda _, sni, __: None if sni == APP else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
        try:
            for name in NAMES:
                server = Listener(("127.0.0.1", 0), Gate)
                server.context, server.name, server.key, server.canary = tls, name, key, canary
                server.client = ssl.create_default_context(cafile=str(cert))
                server.thread = threading.Thread(target=server.serve_forever, daemon=True)
                server.thread.start()
                pool[name] = server
            yield pool
        finally:
            for server in pool.values():
                server.shutdown()
                server.thread.join()
                server.server_close()


def connect(server, sni=APP):
    link = http.client.HTTPConnection("127.0.0.1", timeout=TIMEOUT)
    with socket.create_connection(server.server_address, timeout=TIMEOUT) as sock:
        link.sock = server.client.wrap_socket(sock, server_hostname=sni)
    # Never fall back to plaintext or open a new socket for the keepalive check.
    link.auto_open = False
    return link


def check(server, expected=200, existing=None, host=APP):
    link = existing or connect(server)
    try:
        link.request("GET", "/canary", headers={"Host": host})
        answer = link.getresponse()
        body = answer.read(128)
        need(answer.status == expected and (digest(body) == server.canary if expected == 200 else not body),
             "path verification")
    finally:
        if existing is None:
            link.close()


def restrictions(pool, active):
    for name, server in pool.items():
        check(server, 200 if name == active else 410)
        check(server, 403, host="panel.solo.test")
        try:
            link = connect(server, "panel.solo.test")
        except ssl.SSLError as exc:
            need(exc.reason == "TLSV1_UNRECOGNIZED_NAME", "unknown TLS failure")
        else:
            link.close()
            raise RuntimeError("panel SNI")


def summary(rows):
    times = [end for start, end, ok in rows if ok]
    need(len(times) >= 2 and rows[0][2] and rows[-1][2], "unbounded outage")
    need(all(a <= b for a, b, _ in rows) and
         all(first[1] <= second[0] for first, second in zip(rows, rows[1:])), "clock order")
    longest = streak = 0
    for _, _, ok in rows:
        streak = 0 if ok else streak + 1
        longest = max(streak, longest)
    return dict(samples=len(rows), errors=len(rows)-len(times), consecutive=longest,
                max_success_gap_ms=round(1000 * max(b-a for a, b in zip(times, times[1:]))),
                max_request_ms=round(1000 * max(end-start for start, end, _ in rows)))


@contextmanager
def monitor(pool, key, canary):
    stop = threading.Event()
    logs = {name: [] for name in ("selected", *NAMES)}

    def sample(name):
        while not stop.is_set():
            start = time.monotonic()
            try:
                if name == "selected":
                    check(pool[c.route(key)])
                else:
                    need(digest(origin(name)) == canary, "bad response")
                ok = True
            except Exception:
                ok = False
            logs[name].append((start, time.monotonic(), ok))
            stop.wait(max(0, start + INTERVAL - time.monotonic()))

    threads = [threading.Thread(target=sample, args=(name,), daemon=True) for name in logs]
    try:
        for thread in threads:
            thread.start()
        yield logs
    finally:
        stop.set()
        for thread in threads:
            thread.join(TIMEOUT + 2)
            need(not thread.is_alive(), "stalled monitor")
