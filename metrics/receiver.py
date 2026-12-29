"""A single named ingress. Serve behind the controller's HTTPS proxy only."""
from base64 import b64decode, b64encode
from contextlib import suppress
from datetime import datetime, timezone
from hashlib import sha384
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
from socketserver import ThreadingMixIn
import sqlite3
import sys
import threading
import time

if __package__:
    from . import series as s
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import series as s

VIEW = Path(__file__).resolve().parent / "view"
MIME = {"index.html": "text/html", "charts.js": "text/javascript", "charts.css": "text/css",
        "history.json": "application/json"}


def assets(site, directory=VIEW):
    s.check(s.endpoint(site))
    blobs = {name: (directory / name).read_bytes() for name in MIME if name != "history.json"}
    hashes = {}
    for name in ("charts.js", "charts.css"):
        hashes[name] = "sha384-" + b64encode(sha384(blobs[name]).digest()).decode("ascii")
        s.check(('integrity="' + hashes[name] + '"').encode() in blobs["index.html"])
    csp = ("default-src 'none'; script-src '" + hashes["charts.js"] + "'; "
           f"style-src https://{site}/charts.css; connect-src https://{site}/history.json; "
           "form-action 'none'; frame-ancestors 'none'; base-uri 'none'")
    return blobs, csp


def sparklines(node, points, stamp):
    """Three-minute CPU peaks and last RAM per bin. Never bridge different sources."""
    if not points:
        return f"{node} · Нет данных / No samples / 暂无采样"
    s.validate(points, stamp)
    last = points[-1]
    when = datetime.fromtimestamp(last[0] / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    stale = " · Устарело / Stale / 已过期" if stamp - last[0] > 180_000 else ""
    bins = [[None] * 20 for _ in range(2)]
    for ts, cpu, ram, origin in reversed(points):
        i = 19 - (stamp - ts) // 180_000
        if i < 0 or origin != last[3]:
            break
        bins[0][i] = max(bins[0][i] or 0, cpu)
        if bins[1][i] is None:
            bins[1][i] = ram
    lines = [f"{node} · {when} · {last[3]}{stale}"]
    for k, label in enumerate(("CPU", "RAM")):
        trend = "".join("·" if v is None else "▁▂▃▄▅▆▇█"[min(v // 1250, 7)] for v in bins[k])
        lines.append(f"{label} {last[k+1] / 100:6.2f}% {trend} 1h")
    return "\n".join(lines)


def authorized(header, digest):
    if not re.fullmatch(r"Basic [A-Za-z0-9+/]{1,128}={0,2}", header):
        return False
    try:
        user, _, password = b64decode(header[6:], validate=True).partition(b":")
    except ValueError:
        return False
    return (user == b"owner" and len(password) == 64
            and hmac.compare_digest(s.digest(password).encode(), digest))


class Request(BaseHTTPRequestHandler):
    timeout = 6

    def log_message(self, *args):
        # Protocol traffic never goes to Coolify Logs.
        pass

    def send_error(self, code, *args, **kwargs):
        self.send(code)

    def send(self, status, data=b"", asset=None, epoch=None, proof=None):
        self.close_connection = True
        self.send_response_only(status)
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy", self.server.csp)
        self.send_header("Content-Type", MIME.get(asset, "text/plain") + "; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Solo VPS"')
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        if epoch:
            self.send_header("X-Edge-Epoch", epoch)
        if proof:
            self.send_header("X-Edge-Proof", proof)
        self.end_headers()
        if self.command != "HEAD" and data:
            self.wfile.write(data)

    def one(self, key):
        values = self.headers.get_all(key, [])
        s.check(len(values) == 1)
        return values[0]

    def do_GET(self):
        try:
            outcome = self.route()
        except (ValueError, TypeError, IndexError, KeyError, OverflowError, RecursionError):
            outcome = (404,)
        except (sqlite3.Error, OSError):
            outcome = (503,)
        self.send(*outcome)

    do_POST = do_HEAD = do_GET

    def route(self):
        server = self.server
        s.check(self.request_version in ("HTTP/1.0", "HTTP/1.1") and self.requestline.split()[1] == self.path)
        s.check(not self.headers.defects and not any(k in self.headers for k in
                ("Transfer-Encoding", "Expect", "Content-Encoding", "Proxy-Authorization")))
        if self.command == "GET" and self.path == "/health" and self.client_address[0] == "127.0.0.1":
            with s.database(server.db, server.node) as (db, _):
                db.execute("SELECT max(timestamp) FROM history").fetchone()
            return (204,)
        s.check(self.one("Host") == server.site and self.one("X-Forwarded-Proto") == "https")
        if self.command == "POST":
            s.check(self.path in (s.POST, s.PROBE) and "Authorization" not in self.headers and "Cookie" not in self.headers)
            s.check(self.one("Content-Type") == "application/json")
            size = self.one("Content-Length")
            s.check(re.fullmatch("[1-9][0-9]{0,4}", size) and int(size) <= s.MAX_PAYLOAD)
            signed = self.one("X-Edge-Signature")
            raw = self.rfile.read(int(size))
            s.check(len(raw) == int(size))
            stamp = s.now()
            if self.path == s.PROBE:
                nonce, sample = s.challenge(server.node, server.key, raw, signed, stamp)
                samples = s.window(server.db, server.node, stamp, duration=180_000)["points"]
                active = [p[0] for p in samples if p[3] == "proc"]
                matched = bool(sample) and any(s.digest(s.encode(p)) == sample for p in samples)
                data = s.encode(dict(nonce=nonce, recent=len(active), latest=max(active, default=0), matched=matched))
                return 200, data, "history.json", None, s.proof(server.key, data, response=True)
            rows = s.authenticate(server.node, server.key, raw, signed, stamp)
            epoch = s.accept(server.db, server.node, rows, stamp)
            return 204, b"", None, epoch
        s.check("Content-Length" not in self.headers and "X-Edge-Signature" not in self.headers)
        name = self.path[1:]
        if re.fullmatch(r"(?:index[.]html)?(?:[?]lang=(?:ru|en|zh-CN))?", name):
            name = "index.html"
        s.check(name in MIME)
        if "Authorization" not in self.headers or not authorized(self.one("Authorization"), server.digest):
            return (401,)
        if name in server.blobs:
            return 200, server.blobs[name], name
        with server.read_lock:
            document = s.window(server.db, server.node, s.now())
            return 200, s.encode(document), name


class Receiver(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    request_queue_size = 12

    def __init__(self, address, db, node, site, key, digest):
        s.check(s.NODE.fullmatch(node) and len(key) == 32 and re.fullmatch(b"[0-9a-f]{64}", digest))
        self.blobs, self.csp = assets(site)
        self.db, self.node, self.site = db, node, site
        self.key, self.digest = key, digest
        self.slots = threading.BoundedSemaphore(4)
        self.read_lock = threading.Lock()
        super().__init__(address, Request)

    def process_request(self, request, address):
        if self.slots.acquire(blocking=False):
            try:
                super().process_request(request, address)
            except BaseException:
                self.slots.release()
                raise
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        pass


def report(path, node):
    while True:
        now = s.now()
        try:
            rows = s.window(path, node, now, duration=3600000)["points"]
            message = sparklines(node, rows, now)
        except (ValueError, OSError, sqlite3.Error):
            message = "Ошибка чтения / Read failed / 读取失败"
        print(message, flush=True)
        time.sleep(60)


def main(node, site):
    os.umask(0o077)
    s.check(os.geteuid() != 0 and s.NODE.fullmatch(node) and s.endpoint(site))
    archive = Path("/state/history.sqlite")
    key = s.secret(Path("/run/charts/ingest"), 32)
    digest = s.secret(Path("/run/charts/reader.sha256"), 64)
    if not os.path.lexists(archive):
        s.create(archive, node)
    s.reopen(archive, node)
    with Receiver(("0.0.0.0", 8076), archive, node, site, key, digest) as server:
        threading.Thread(target=report, args=(archive, node), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        try:
            main(*sys.argv[1:])
        except Exception:
            sys.exit("Проверьте приёмник / Check receiver / 请检查接收器")
