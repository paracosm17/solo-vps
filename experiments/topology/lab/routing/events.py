"""Small local application for a signed event and one WebSocket echo frame."""
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
import time

SECRET = Path("events.key").read_bytes()
seen = set()


class Event(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if (self.path != "/events" or self.headers.get("Host") != "hook.p3.test"
                or not size.isdecimal() or not 0 < int(size) <= 4096):
            return self.send_error(400)
        stamp = self.headers.get("X-Event-Time", "")
        ident = self.headers.get("X-Event-ID", "")
        sig = self.headers.get("X-Signature", "")
        body = self.rfile.read(int(size))
        if not (re.fullmatch("[0-9]{10}", stamp) and abs(time.time() - int(stamp)) <= 60
                and re.fullmatch("[0-9a-f]{32}", ident) and re.fullmatch("[0-9a-f]{64}", sig)):
            return self.send_error(403)
        expected = hmac.digest(SECRET, f"{stamp}.{ident}.".encode() + body, "sha256").hex()
        if not hmac.compare_digest(sig, expected):
            return self.send_error(403)
        if ident in seen:
            return self.send_error(409)
        seen.add(ident)
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b"accepted")

    def do_GET(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        if (self.path != "/ws" or self.headers.get("Upgrade", "").lower() != "websocket"
                or self.headers.get("Sec-WebSocket-Version") != "13" or not key):
            return self.send_error(400)
        self.send_response_only(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        value = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(value).decode())
        self.end_headers()
        header = self.rfile.read(2)
        if len(header) != 2 or header[0] != 129 or not 128 < header[1] < 254:
            return
        mask = self.rfile.read(4)
        payload = self.rfile.read(header[1] - 128)
        if len(mask) == 4 and len(payload) == header[1] - 128:
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            self.wfile.write(bytes([129, len(data)]) + data)

    def setup(self):
        super().setup()
        self.connection.settimeout(6)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 17301), Event).serve_forever()
