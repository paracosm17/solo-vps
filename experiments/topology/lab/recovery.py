"""Destructive P4 rehearsal strictly for two disposable QMP-owned guests."""
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import subprocess
import sys
import threading
import time

import copy_data as copy
import edge
import mini
import pair as p
import storage
from storage import digest, need

RECEIPT = storage.KEYS / "receipt.json"
HISTORY = p.HOME / "retired"
IMAGES = ("coolify", "coolify-db", "coolify-proxy", "coolify-sentinel")
DB = "sudo -n docker exec -i solo-lab-db psql -XAt -v ON_ERROR_STOP=1 -U postgres -d postgres"
FENCE = b"""table inet p4_isolate {
 chain output {
  type filter hook output priority -150; policy accept;
  oifname "enp0s1" ct direction reply accept
  oifname "enp0s1" counter reject
 }
 chain forward {
  type filter hook forward priority -150; policy accept;
  oifname "enp0s1" ct direction reply accept
  oifname "enp0s1" counter reject
 }
 chain quarantine {
  type filter hook prerouting priority -315; policy accept;
  iifname "enp0s1" tcp dport 22 accept
  iifname "enp0s1" drop
  iifname "enp0s2" drop
 }
}
"""


ENTRY = b'  iifname "enp0s2" ip saddr 192.168.247.1 tcp dport 443 accept\n'
ROUTED = FENCE.replace(b'  iifname "enp0s2" drop', ENTRY + b'  iifname "enp0s2" drop')


def identity(role):
    return dict(machine=digest(p.invoke(role, "cat /etc/machine-id").stdout),
                key=digest((p.lab.owned(p.work(role)) / "pins").read_bytes()),
                marker=digest(p.token(role).encode()))


def images():
    return {name: digest(copy.prod("sudo -n docker inspect --format '{{.Image}}' " + name))
            for name in IMAGES}


def witness():
    return digest(copy.prod(DB, b"SELECT marker FROM p4_proof ORDER BY marker;\n"))


def fresh_export():
    # Only this lab writes to the app. Its file mount is read-only. Keep the DB
    # read-only until the original is fenced, including during ingress replacement.
    value = secrets.token_hex(32)
    copy.prod(DB, ("CREATE TABLE IF NOT EXISTS p4_proof (marker text primary key);\n"
                   f"INSERT INTO p4_proof VALUES ('{value}');\n"
                   "ALTER DATABASE postgres SET default_transaction_read_only=on;\n").encode())
    need(copy.prod(DB, b"SHOW transaction_read_only;").strip() == b"on", "writer not frozen")
    need(witness() == digest((value + "\n").encode()), "database witness")
    copy.prod("sudo -n mv -T " + copy.FOLDER + " /opt/solo-lab/before-p4")
    p.fixture("backup")
    raw = copy.prod("sudo -n tar -cf - -C " + copy.FOLDER + " " + " ".join(copy.EXPORTS))
    need(copy.check_export(raw, "4.7.10") == copy.inspect_copy()[1], "source drift")
    return raw


def export():
    need(not RECEIPT.exists() and not HISTORY.exists(), "generation exists")
    data = mini.read()
    need(data["index"] == len(mini.ACTIONS), "unfinished transition")
    mini.check_completed(data)
    mini.verify()
    storage.rights()
    start = time.time()
    raw = fresh_export()
    declaration = p.invoke("edge", "sudo -n cat /etc/solo-vps/apps.cfg").stdout
    need(declaration == mini_target().EDGE.encode(), "unowned route")
    station = dict(source=p.BASE, journal=data, identities={role: identity(role) for role in p.NODES},
                   images=images(), app_db=witness(), canary=copy.check_export(raw, "4.7.10"),
                   lab_code=mini.code_id())
    receipt = storage.save(dict(prod=raw, edge=declaration, station=mini.canonical(station)), start)
    storage.negative(receipt)
    with RECEIPT.open("xb") as stream:
        stream.write(mini.canonical(receipt))
        stream.flush()
        os.fsync(stream.fileno())
    print("PASS atomic recovery set verified before fencing")


def mini_target():
    import target
    return target


def fetch():
    receipt = json.loads(RECEIPT.read_bytes())
    parts = storage.read(receipt)
    station = json.loads(parts["station"])
    need(station["lab_code"] == mini.code_id() and station["source"] == p.BASE
         and parts["edge"] == mini_target().EDGE.encode()
         and copy.check_export(parts["prod"], "4.7.10") == station["canary"], "recovery mismatch")
    return station, parts["prod"]


def elapsed(path, limit):
    seconds = time.time() - float(path.read_text())
    need(0 <= seconds <= limit, "recovery target missed")
    return round(seconds, 2)


def distinct(role, old):
    new = identity(role)
    need(all(old[k] != value for k, value in new.items()), "identity reused")


def retire(role, expected):
    need(identity(role) == expected, "wrong generation")
    p.lab.destroy(p.work(role))
    need(not (p.work(role) / "current").exists(), "old VM remains")
    p.work(role).rmdir()


def boot(role):
    image, _ = p.lab.image(p.HOME, "24.04")
    p.start(role, image)
    p.pin(role)


def lose_edge():
    station, _ = fetch()
    current = mini.read()
    need(current == station["journal"], "controller changed")
    mini.check_completed(current)
    need(not HISTORY.exists(), "previous loss")
    HISTORY.mkdir(mode=0o700)
    (HISTORY / "edge-start").write_text(str(time.time()))
    retire("edge", station["identities"]["edge"])
    p.fixture("probe")
    need(witness() == station["app_db"], "app changed")
    copy.tls("prod", denied=True)
    boot("edge")
    edge.main()
    rebind_edge()


def rebind_edge():
    # One replacement on the remaining frozen, reserved lab source. The old
    # controller journal is evidence only. Never import a reservation from S3.
    station, _ = fetch()
    distinct("edge", station["identities"]["edge"])
    need(identity("prod") == station["identities"]["prod"], "coordinator changed")
    old = station["journal"]
    need(mini.remote("prod", "status", old["plan"], old["operation"]) == "complete", "not fenced")
    plan = dict(hosts={"edge": mini.remote("edge", "plan")})
    plan["id"] = digest(mini.canonical(plan))
    operation = secrets.token_hex(32)
    with (HISTORY / "edge-binding").open("xb") as record:
        record.write(mini.canonical(dict(plan=plan, operation=operation)))
    for action in ("reserve", "guides", "route", "complete"):
        need(mini.remote("edge", action, plan, operation) ==
             ("reserved" if action == "reserve" else action), "edge receipt")
    mini.verify()
    (HISTORY / "edge-replaced").write_bytes(mini.canonical(identity("edge")))
    print("PASS independent ingress replacement, seconds", elapsed(HISTORY / "edge-start", storage.RTO))


def frozen(station):
    p.fixture("probe")
    need(copy.prod(DB, b"SHOW transaction_read_only;").strip() == b"on", "writer active")
    need(witness() == station["app_db"] and images() == station["images"], "source drift")
    need(copy.inspect_copy()[1] == station["canary"], "changed file")


def retired_journal(station, replacement):
    # The signed journal was validated with both original pins before retirement.
    # It is no longer an executable plan. Preserve it byte for byte and require
    # an independent receipt from the new ingress instead of changing any pin.
    history = station["journal"]
    need(mini.JOURNAL.read_bytes() == mini.canonical(history), "historical journal drift")
    old = history["plan"]
    current = mini.local_binding()
    need(all(old[key] == current[key] for key in ("base", "source", "backup")), "station changed")
    need(old["pins"] == {role: ident["key"] for role, ident in station["identities"].items()},
         "original pin evidence")
    need(current["pins"] == dict(prod=old["pins"]["prod"], edge=replacement["key"])
         and replacement["key"] != old["pins"]["edge"], "replacement pin evidence")
    binding = json.loads((HISTORY / "edge-binding").read_bytes())
    plan = binding["plan"]
    need(set(plan["hosts"]) == {"edge"} and
         plan["id"] == digest(mini.canonical(dict(hosts=plan["hosts"]))), "edge binding")
    for role, record in (("prod", history), ("edge", binding)):
        need(mini.remote(role, "status", record["plan"], record["operation"]) == "complete", "reservation")


def lose_prod():
    station, raw = fetch()
    copy.restore(recovery_set=raw, witness=station["app_db"])
    frozen(station)
    new_edge = json.loads((HISTORY / "edge-replaced").read_bytes())
    need(identity("edge") == new_edge, "edge drift")
    retired_journal(station, new_edge)
    mini.verify()
    frozen(station)
    storage.authenticate(json.loads(RECEIPT.read_bytes()), time.time())
    with (HISTORY / "prod-start").open("x") as stream:
        stream.write(str(time.time()))
    retire("prod", station["identities"]["prod"])
    # Destroy the second guest too, so no old generation can serve the restored data.
    retire("edge", new_edge)
    for path in (mini.JOURNAL, copy.PRIVATE, copy.ARCHIVE, p.HOME / "certificate.crt"):
        path.unlink()
    need(not any((p.work(n) / "current").exists() for n in p.NODES), "not fenced")
    print("PASS source disks, keys, controller journal and cached backup removed")
    fetch()
    boot("prod")
    boot("edge")
    p.provision(replacement=True)
    edge.main()
    restore()


def egress(*, install=False, open_path=False):
    # 10.0.2.2 is QEMU user networking's gateway to this controller's loopback.
    # A new random path must work both from the guest and its Docker bridge
    # before the policy is loaded. Never probe a public or operator endpoint.
    path = "/" + secrets.token_hex(16)

    class Sink(BaseHTTPRequestHandler):
        hits = 0

        def do_GET(self):
            if self.path != path:
                return self.send_error(404)
            Sink.hits += 1
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Sink) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        command = ("curl -qfsS --max-time 4 --noproxy '*' http://10.0.2.2:"
                   + str(server.server_port) + path)

        def probe(allowed):
            initial = Sink.hits
            for prefix in ("", "sudo -n docker exec coolify "):
                code = p.invoke("prod", prefix + command, check=False).returncode
                need(code in ((0,) if allowed else (7, 28)), "unexpected egress result")
            need(Sink.hits == initial + (2 if allowed else 0), "egress path")

        try:
            if install or open_path:
                probe(True)
            if install:
                copy.prod("sudo -n nft -f -", FENCE)
            if not open_path:
                check_fence()
                probe(False)
        finally:
            server.shutdown()
            thread.join()
    print("PASS loopback sink from guest and Docker", "open" if open_path else "denied")


def check_fence(policy=FENCE):
    expected = policy.replace(b"priority -150;", b"priority mangle;")
    live = copy.prod("sudo -n nft -s list table inet p4_isolate")
    need(live.split() == expected.split(), "isolation policy")


def replace_fence(policy):
    # One nft transaction. No interval without a filter.
    copy.prod("sudo -n nft -f -", b"delete table inet p4_isolate\n" + policy)
    check_fence(policy)


def isolated():
    check_fence()
    copy.tls("prod", panel=True, denied=True)
    copy.tls("prod", denied=True)
    egress()


def restore():
    station, raw = fetch()
    for role in p.NODES:
        distinct(role, station["identities"][role])
        p.login(role)
    distinct("edge", json.loads((HISTORY / "edge-replaced").read_bytes()))
    need(not mini.JOURNAL.exists() and not copy.ARCHIVE.exists(), "old controller material")
    need(images() == station["images"], "replacement image differs")
    p.fixture("empty")
    copy.tls("prod", panel=True)
    egress(install=True)
    isolated()
    copy.prod("sudo -n mkdir -m 0700 /opt/solo-lab/restore && "
              "sudo -n tar --no-same-owner -xf - -C /opt/solo-lab/restore", raw)
    p.fixture("restore")
    need(images() == station["images"], "restored images")
    # Restore stops the proxy. Reuse the exact local container instead of
    # asking Coolify to pull a tag with the outbound fence active.
    copy.prod("sudo -n docker start coolify-proxy")
    p.fixture("proxy", "route", "rebind", "application")
    verify()


def verify():
    station, _ = fetch()
    p.fixture("heartbeat", "probe")
    need(images() == station["images"] and witness() == station["app_db"], "restored data")
    need(copy.prod("sudo -n sha256sum /opt/solo-lab/uploads/canary").decode().split()[0] ==
         station["canary"], "restored upload")
    need(copy.prod("sudo -n docker inspect --format '{{.Image}}' solo-lab-app") ==
         copy.prod("sudo -n docker inspect --format '{{.Image}}' coolify"), "application image")
    isolated()
    copy.backup()
    isolated()
    storage.authenticate(json.loads(RECEIPT.read_bytes()), time.time())
    print("PASS P4 isolated data, seconds", elapsed(HISTORY / "prod-start", storage.RTO))


def return_pair():
    # Re-enter through the ordinary mini planner and guard. Never translate
    # the old reservation or write a replacement journal on its behalf.
    station, _ = fetch()
    need(not mini.JOURNAL.exists(), "unexpected operation")
    isolated()
    p.fixture("heartbeat", "probe")
    need(witness() == station["app_db"] and images() == station["images"], "data drift")
    plan = mini.preview()
    need(plan["changes"] == len(mini.ACTIONS), "transition missing")
    elapsed(HISTORY / "prod-start", storage.RTO)
    try:
        replace_fence(ROUTED)
        need(mini.transition("apply", plan["id"]) == "COMPLETE", "transition")
        current = mini.read()
        need(current["operation"] != station["journal"]["operation"], "stale registration")
        status = json.loads(subprocess.check_output([sys.executable, "-B", p.HERE / "mini.py", "status"]))
        repeat = json.loads(subprocess.check_output([sys.executable, "-B", p.HERE / "mini.py", "plan"]))
        need(status["steps"] == status["total"] == len(mini.ACTIONS)
             and repeat == dict(plan_id=plan["id"], changes=0), "mini postcheck")
        need(mini.transition("apply", plan["id"]) == "NO_OP", "repeat")
        check_fence(ROUTED)
        need(witness() == station["app_db"], "restored witness")
        doc = storage.authenticate(json.loads(RECEIPT.read_bytes()), time.time())
        report = dict(elapsed=elapsed(HISTORY / "prod-start", storage.RTO),
                      age=round(time.time() - doc["created"], 2),
                      journal=digest(mini.JOURNAL.read_bytes()), generation=doc["generation"])
        with (HISTORY / "restored").open("xb") as out:
            out.write(mini.canonical(report))
        print("PASS P4 mini 1+1, seconds", report["elapsed"], "age", report["age"])
    except BaseException:
        replace_fence(FENCE)
        raise


if __name__ == "__main__":
    actions = {"export": export, "replace-edge": lose_edge, "replace-prod": lose_prod}
    with (p.HOME / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        name, = sys.argv[1:]
        actions[name]()
    if name == "replace-prod":
        return_pair()
