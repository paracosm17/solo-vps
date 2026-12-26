"""Loopback DNS fixture and limited Certbot DNS-01 hooks on the probe."""
import os
from pathlib import Path
import re
import socketserver
import sys

import dns.flags
import dns.message
import dns.rdatatype
import dns.rrset

ROOT = Path("/run/solo-p3")
RECORDS = {
    "direct.p3.test": ("192.0.2.2", "2001:db8:3::2"),
    "demo.p3.test": ("192.0.2.2", "2001:db8:3::2"),
    "*.demo.p3.test": ("192.0.2.2", "2001:db8:3::2"),
    **{h + ".p3.test": ("127.0.0.2", "::1") for h in ("proxy", "via", "panel", "hook", "move")},
}


def hook(operation):
    name = os.environ["CERTBOT_DOMAIN"].removeprefix("*.")
    value = os.environ["CERTBOT_VALIDATION"]
    if name not in RECORDS or not re.fullmatch("[A-Za-z0-9_-]{43}", value):
        raise ValueError("wrong challenge")
    path = ROOT / f"txt-{name}-{value}"
    if operation == "add":
        path.touch(exist_ok=False)
    elif operation == "remove":
        path.unlink()
    else:
        raise ValueError("hook")


class DNS(socketserver.BaseRequestHandler):
    def handle(self):
        raw, sock = self.request
        query = dns.message.from_wire(raw)
        reply = dns.message.make_response(query)
        reply.flags |= dns.flags.AA
        q, = query.question
        name = q.name.to_text().lower().rstrip(".")
        kind = dns.rdatatype.to_text(q.rdtype)
        record = RECORDS.get(name)
        if not record and name.endswith(".demo.p3.test"):
            # Deliberately model DNS synthesis even for deeper labels.
            record = RECORDS["*.demo.p3.test"]
        if record and kind in ("A", "AAAA"):
            reply.answer.append(dns.rrset.from_text(q.name, 10, "IN", kind, record[kind == "AAAA"]))
        if kind == "TXT" and name.startswith("_acme-challenge."):
            base = name.split(".", 1)[1]
            if base in RECORDS:
                prefix = "txt-" + base + "-"
                values = [p.name[len(prefix):] for p in ROOT.glob(prefix + "*")]
                if values:
                    reply.answer.append(dns.rrset.from_text(q.name, 1, "IN", "TXT", *values))
                    with (ROOT / "validated").open("a") as log:
                        print(base, file=log)
        sock.sendto(reply.to_wire(), self.client_address)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        hook(sys.argv[1])
    else:
        with socketserver.UDPServer(("127.0.0.1", 5053), DNS) as server:
            server.serve_forever()
