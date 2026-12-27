"""Private KVM-only controls, never use these fixtures on an external host."""
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess as sp
import sys
import time

from v14_pair import STATE, NODES, cli, guest, need, p, physical


def service(node, slot="notes"):
    slot = physical(slot)
    row = json.loads((p.lab.owned(p.work(node)) / ("service-" + slot)).read_bytes())
    need(re.fullmatch("[a-z0-9]{16,64}", row["service"]) and slot == row["slot"], "service record")
    return row["service"]


def persistent():
    # Pin the guest lab fence across Docker startup, independent of Solo VPS.
    for node in NODES:
        guest(node, r"""unit=/etc/systemd/system/portable-lab.service
rules=/etc/portable-lab.nft
test ! -e "$unit"
test ! -e "$rules"
wan=$(ip -j route show default | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["dev"])')
[[ "$wan" =~ ^[a-z0-9]+$ ]]
nft list table inet portable_lab | grep -F "oifname \"$wan\"" | grep -q 'drop'
cat >"$rules" <<END
create table inet portable_lab
add chain inet portable_lab external { type filter hook forward priority -20; policy accept; }
add rule inet portable_lab external oifname "$wan" counter drop
END
cat >"$unit" <<'END'
[Unit]
Description=Private guest lab only
Before=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/portable-lab.nft
[Install]
RequiredBy=docker.service
END
systemctl daemon-reload
systemctl enable portable-lab.service
systemctl show docker.service -p Requires | grep -q portable-lab.service
systemctl show docker.service -p After | grep -q portable-lab.service""")
        print("PASS guest lab fence ordered", node)


def outbound():
    for node in NODES:
        web = "web-" + service(node)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(3)
            port = listener.getsockname()[1]
            code = f"import socket; socket.create_connection(('10.0.2.2',{port}),timeout=2).close()"
            guest(node, "python3 -IBc " + shlex.quote(code))
            listener.accept()[0].close()
            probe = f"""import socket
try:
 socket.create_connection(('10.0.2.2',{port}),timeout=2)
except TimeoutError:
 raise SystemExit(0)
raise SystemExit(91)"""
            script = """count(){ nft -j list chain inet portable_lab external |
python3 -c 'import json,sys; a,=[e["counter"]["packets"] for r in json.load(sys.stdin)["nftables"] if "rule" in r for e in r["rule"]["expr"] if "counter" in e];print(a)';}
before=$(count)
docker exec """ + web + " python3 -IBc " + shlex.quote(probe) + """
after=$(count)
test "$after" -gt "$before"
"""
            guest(node, script)
            listener.settimeout(0.25)
            try:
                listener.accept()[0].close()
                raise RuntimeError("delivery during quarantine")
            except TimeoutError:
                pass
        print("PASS isolated receiver, host positive, application timeout and drop count", node)


def web(node, action, key, expected, slot="notes"):
    name = "web-" + service(node, slot)
    verb = "POST" if action == "write" else "GET"
    probe = f"""import http.client
c=http.client.HTTPConnection("127.0.0.1",8080,timeout=3)
try:
 c.request("{verb}", "/{action}/{key}")
 r=c.getresponse()
 print(r.status, r.read(120).decode())
except ConnectionRefusedError:
 print("CLOSED")"""
    result = guest(node, f"docker exec {name} python3 -IBc " + shlex.quote(probe)).stdout.decode().strip()
    need(result == expected, "wrong application response")
    print("PASS", node, action, key, "closed" if expected == "CLOSED" else "exact")


def no_writer(node, slot="notes"):
    ref = service(node, slot)
    web(node, "write", "denied", "CLOSED", slot)
    check = """import pathlib
try:
 with pathlib.Path('/solo/files/data/deny-check').open('xb') as stream: stream.write(b'bad')
except (PermissionError,FileNotFoundError): raise SystemExit(0)
raise SystemExit(2)"""
    detail = guest(node, f"""docker exec web-{ref} python3 -IBc {shlex.quote(check)}
set +e
out=$(docker exec web-{ref} psql -XAtqw -c "BEGIN; INSERT INTO events(name,payload) VALUES('denied','error'); ROLLBACK;" 2>&1)
code=$?
set -e
test "$code" -ne 0
echo "$out" | grep -q 'not permitted to log in'
docker exec -u postgres database-{ref} psql -XAtq -d portable -c "SELECT NOT rolcanlogin FROM pg_roles WHERE rolname='solo_app';SELECT count(*) FROM pg_stat_activity WHERE usename='solo_app'" """)
    need(detail.stdout.splitlines() == [b"t", b"0"], "database session")
    print("PASS role denied, no active session, files denied", node)


def rows(node, values, slot="notes"):
    ref = service(node, slot)
    res = guest(node, f"""docker exec -u postgres database-{ref} psql -XAtq -d portable -c "SELECT id,name,payload FROM events ORDER BY id;SELECT last_value FROM events_id_seq;"
test "$(find /srv/solo-portable/{physical(slot)}/files/data -type f | wc -l)" -eq {len(values)}
""")
    expected = [f"{i}|{key}|file-{key}" for i, key in enumerate(values, 1)]
    need(res.stdout.decode().splitlines() == expected + [str(len(values))], "row or sequence mismatch")
    for key in values:
        need(guest(node, f"cat /srv/solo-portable/{physical(slot)}/files/data/{key}").stdout == f"file-{key}".encode(),
             "file mismatch")
    print("PASS", node, len(values), "ordered records, sequence and files")


def seed():
    web("prod", "write", "first", "201 1|file-first")


def initial():
    web("prod", "read", "first", "200 1|file-first")
    rows("prod", ["first"])
    no_writer("edge")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"fence": persistent, "outbound": outbound, "seed": seed, "initial": initial}[step]()
