"""Synthetic owner service. No external destinations, credentials or notification clients."""
from base64 import b64encode
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import time

HUB = "hub.solo.test"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        code, body = 404, b"missing"
        if host == HUB:
            if self.path == "/socket" and self.headers.get("Upgrade", "").lower() == "websocket":
                token = self.headers["Sec-WebSocket-Key"]+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                self.send_response(101)
                self.send_header("Connection", "Upgrade")
                self.send_header("Upgrade", "websocket")
                self.send_header("Sec-WebSocket-Accept", b64encode(sha1(token.encode()).digest()).decode())
                self.end_headers()
                self.wfile.write(b"\x81\x05ready")
                self.close_connection = True
                return
            if self.path == "/large":
                code, body = 200, b"synthetic"*131072
            elif self.path == "/":
                code, body = 200, b"home"
        elif host == "demo."+HUB and Path("published").exists():
            code, body = 200, b"preview"
        elif re.fullmatch(r"rv-[a-f0-9]{44}\.hub\.solo\.test", host):
            if self.headers.get("X-Ticket") == "synthetic" and int(Path("until").read_text()) > time.time():
                code, body = 200, b"review"
            else:
                code = 403
        elif host == "guest.solo.test":
            value = self.headers.get_all("X-Real-Ip", [])
            if len(value) == 1 and value[0] != "198.51.100.1":
                code, body = 200, b"guest"
                if self.path == "/identity":
                    body = value[0].encode("ascii")
        elif host in ("preview.solo.test", "stats.solo.test", "demo.solo.test") and self.path == "/":
            if self.headers.get("X-Test-Override") or self.headers.get("Forwarded"):
                code = 400
            else:
                code, body = 200, b"exception"
        elif host == "hooks.solo.test" and self.path == "/hook/one" and self.headers.get("X-Fixture") == "valid":
            code, body = 200, b"accepted-without-delivery"
        elif host == "assets.solo.test" and self.path == "/images/test":
            code, body = 200, b"asset"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 18300), Handler).serve_forever()
