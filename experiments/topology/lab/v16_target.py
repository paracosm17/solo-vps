"""Fresh VM only. Cold retry disks contain no previously imported data."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import json
import secrets
import shlex
import socket
import ssl
import sys
import threading
from types import SimpleNamespace
import time

import v16_pair as q
from v16_copy import fetch, reboot
from v16_pair import CASES, IMAGE, ROOT, app, check, guest, invoke, need, owned, p, proof

DOMAIN = "panel.solo.test"
REVISION = "104fc57aefef840e17d98553fefbeb2cb63ca27b"


def fresh(*, current=False):
    need(not p.work("prod").exists() and not q.STATE.exists(), "source still present")
    fetch()
    if current:
        from v22_agent import revision
        data, _ = q.cli.decrypt(SimpleNamespace(
            archive=ROOT / "generation.age", identity=q.PRIVATE, sha256=q.PIN.read_text()))
        profile = data["source"].get("system", q.model.LEGACY_SYSTEM)
        version = {q.model.LEGACY_SYSTEM: "24.04", "ubuntu-26.04-amd64": "26.04",
                   "debian-13-amd64": "13"}[profile]
        p.BASE = revision()
    else:
        version, p.BASE = "24.04", REVISION
    base, digest = p.lab.image(p.HOME, version)
    print("PASS base image", version, digest)
    p.start("prod", base)
    p.pin("prod")
    if current:
        p.provision(replacement=True, local_pack=True)
    else:
        p.provision(replacement=True, bundle=p.HOME / "controller.bundle")
    print("PASS empty replacement and independent registration")


def preload():
    p.fixture("empty")
    need(hashlib.sha256(IMAGE.read_bytes()).hexdigest() == (ROOT / "image-pin").read_text(), "foreign image")
    guest(f"docker image inspect {app.PG} >/dev/null || docker pull {app.PG}")
    guest("gzip -d | docker load", IMAGE.read_bytes())
    guest(f"docker image inspect {app.IMAGE} {app.PG} >/dev/null")
    q.configure(False)
    data, _ = q.cli.decrypt(SimpleNamespace(
        archive=q.ROOT / "generation.age", identity=q.PRIVATE, sha256=q.PIN.read_text()))
    need([r["slot"] for r in data["inventory"]["services"]] == list(CASES), "missing service")
    for row in data["inventory"]["services"]:
        (owned() / ("service-" + row["slot"])).write_text(json.dumps(dict(slot=row["slot"], service=row["service"])))
    print("PASS prepared local dependencies and empty destination")


def ready(*, blank=False):
    p.login("prod")
    for _ in range(90):
        result = guest("""docker exec coolify-sentinel curl -qfsS --max-time 4 http://127.0.0.1:8888/api/version >/dev/null
curl -qfsS --max-time 5 --resolve panel.solo.test:443:127.0.0.1 https://panel.solo.test/api/health >/dev/null
for container in coolify coolify-sentinel coolify-proxy; do
    test "$(docker inspect -f '{{.State.Health.Status}}' "$container")" = healthy
done""", check=False)
        if result.returncode == 0:
            if blank:
                # A cold image can be old enough for Coolify's stalled-sensor
                # check to recreate Sentinel. Supply the private lab CA and
                # DNS only on this empty, unreserved fixture, before planning.
                guest("test ! -e /var/lib/solo-vps-rebuild && "
                      "test ! -e /var/lib/solo-vps/operation-guard/reservation.json || exit 1")
                p.fixture("empty", "sentinel-trust")
            p.fixture("heartbeat")
            return
        time.sleep(3)
    raise RuntimeError("replacement not ready")


def trial(new):
    """Only reset the named disposable overlay, never the source or an arbitrary path."""
    w = owned()
    base = w / "empty.qcow2"
    image = w / "os.qcow2"
    if new:
        p.fixture("empty")
        guest("test ! -e /var/lib/solo-vps-rebuild")
        need(not base.exists(), "existing blank disk")
    else:
        need(base.is_file() and not base.is_symlink(), "no trusted blank disk")
    p.login("prod")
    p.lab.monitor(w, "system_powerdown")
    for _ in range(300):
        if p.lab.stopped(w):
            break
        time.sleep(1)
    need(p.lab.stopped(w), "still running")
    current = json.loads(p.lab.output("qemu-img", "info", "--output=json", image))
    if new:
        need(current["format"] == "qcow2", "wrong base")
        image.rename(base)
    else:
        need(current["backing-filename"] == base.name and current["format"] == "qcow2", "foreign disk")
        image.unlink()
    p.lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", base.name, image.name, cwd=w)
    p.launch("prod")
    for _ in range(120):
        time.sleep(2)
        if guest("systemctl is-active --quiet docker", check=False).returncode == 0:
            break
    ready(blank=True)
    p.fixture("empty")
    print("PASS blank replacement disk under a new disposable overlay")


def outbound(allowed):
    marker = "/" + secrets.token_hex(16)

    class Sink(BaseHTTPRequestHandler):
        hits = 0

        def do_GET(self):
            if self.path != marker:
                return self.send_error(404)
            Sink.hits += 1
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Sink) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            command = f"curl -qfsS --max-time 4 --noproxy '*' http://10.0.2.2:{server.server_port}{marker}"
            for prefix in ("", "docker exec coolify "):
                result = guest(prefix + command, check=False)
                need(result.returncode == (0 if allowed else 28), "unexpected egress")
            need(Sink.hits == (2 if allowed else 0), "unexpected request")
        finally:
            server.shutdown()
            thread.join()
    print("PASS controller-local egress sink from guest and panel", "positive" if allowed else "blocked")


def inbound(allowed):
    if allowed:
        ca = guest("cat /opt/solo-lab/ca.crt").stdout.decode()
        ctx = ssl.create_default_context(cadata=ca)
        with socket.create_connection(("127.0.0.1", p.port("prod", True)), timeout=8) as stream:
            with ctx.wrap_socket(stream, server_hostname=DOMAIN) as client:
                client.sendall(b"GET /api/health HTTP/1.1\r\nHost: panel.solo.test\r\nConnection: close\r\n\r\n")
                need(client.recv(1024).startswith(b"HTTP/1.1 200"), "TLS positive control")
        print("PASS original TLS control and dashboard body status")
        return
    # QEMU accepts the controller's TCP connect itself. Count the SYN before
    # and after the exact filter on the guest and exclude any bytes from TLS.
    name = "v16_check_" + secrets.token_hex(5)
    program = f"""create table inet {name}
add chain inet {name} before {{ type filter hook prerouting priority -316; policy accept; }}
add chain inet {name} after {{ type filter hook prerouting priority -314; policy accept; }}
add rule inet {name} before ip saddr 10.0.2.2 tcp dport 443 counter
add rule inet {name} after ip saddr 10.0.2.2 tcp dport 443 counter
"""
    guest("nft -f -", program.encode())
    try:
        outgoing = ssl.MemoryBIO()
        channel = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=DOMAIN)
        try:
            channel.do_handshake()
        except ssl.SSLWantReadError:
            pass
        hello = outgoing.read()
        need(len(hello) > 128, "client hello")
        with socket.create_connection(("127.0.0.1", p.port("prod", True)), timeout=4) as stream:
            stream.sendall(hello)
            try:
                need(not stream.recv(1), "TLS unexpectedly accepted")
            except (TimeoutError, ConnectionResetError):
                pass
        rows = json.loads(guest(f"nft -j list table inet {name}").stdout)["nftables"]
        counts = {r["rule"]["chain"]: e["counter"]["packets"] for r in rows if "rule" in r
                  for e in r["rule"]["expr"] if "counter" in e}
        need(counts["before"] > 0 and counts["after"] == 0, "no ingress block")
    finally:
        guest(f"nft delete table inet {name}")
    print("PASS TLS origin blocked, guest counters positive before and zero after quarantine")


def closed():
    ready()
    inbound(False)
    outbound(False)


def mismatch():
    """Refuse the other real, healthy Sentinel version before claiming a fresh guest."""
    data, _ = q.cli.decrypt(SimpleNamespace(
        archive=ROOT / "generation.age", identity=q.PRIVATE, sha256=q.PIN.read_text()))
    from scripts import rebuild_sensor
    before = witness(unclaimed=True)
    actual = q.sensor_profile()
    source = data["platform"]["images"]["coolify-sentinel"]
    need((actual in rebuild_sensor.SENTINEL_110_IDS) != (source in rebuild_sensor.SENTINEL_110_IDS),
         "expected different versions")
    invoke("isolate-plan", want="CHECK_SENSOR")
    need(invoke("status", want="NO_RECOVERY")["changes"] == 0 and before == witness(unclaimed=True), "claimed guest")
    print("PASS different running sensor refused before a reservation or import")


def wrong_image():
    """Retag only the disposable guest's Redis image, leaving its process untouched."""
    original, image, other = guest("""docker inspect -f '{{.Config.Image}} {{.Image}}' coolify-redis
docker inspect -f '{{.Image}}' coolify-db""").stdout.decode().split()
    need(original == "redis:7-alpine" and image != other and all(q.model.IMAGE.fullmatch(v)
         for v in (image, other)), "image readiness")
    def ids():
        return guest("""docker inspect -f '{{.Id}} {{.State.StartedAt}}' coolify coolify-db coolify-redis""").stdout

    baseline = ids()
    guest(f'test "$(docker image inspect -f "{{{{.Id}}}}" {original})" = {image}')
    try:
        guest(f"docker tag {other} {original}")
        invoke("isolate-plan", want="CONTROL_IMAGE_DRIFT")
        need(invoke("status", want="NO_RECOVERY")["changes"] == 0, "claimed host")
        need(ids() == baseline, "retag restarted a service")
    finally:
        guest(f'test "$(docker image inspect -f "{{{{.Id}}}}" {original})" = {other}; docker tag {image} {original}')
    need(ids() == baseline, "process mismatch")
    print("PASS mismatched local Redis tag refused before isolation or controller import")


def isolate():
    q.former_key()
    ready()
    inbound(True)
    outbound(True)
    invoke("isolate-plan", lost="FOREIGN_PANEL_KEY", want="LOCAL_KEY_MISMATCH")
    invoke("isolate-plan", lost="FOREIGN_DB_KEY", want="PANEL_ACTION")
    invoke("isolate-plan", lost="FOREIGN_REGISTRY", want="PANEL_ACTION")
    invoke("status", want="NO_RECOVERY")
    p.fixture("empty")
    q.former_key()
    key = invoke("isolate-plan", want="ISOLATE_PLAN")["plan_id"]
    invoke("isolate", "0" * 64, want="PLAN_CHANGED")
    invoke("status", want="NO_RECOVERY")
    invoke("isolate", key, want="ISOLATED")
    invoke("status", want="REBOOT_REQUIRED")
    invoke("restore-plan", want="REBOOT_REQUIRED")
    need(invoke("isolate", key, want="NO_OP")["changes"] == 0, "duplicate")
    closed()
    reboot()
    closed()
    state = invoke("status", want="ISOLATED")
    need(state["reservation"] and state["quarantine"], "inactive reservation")
    p.fixture("empty")
    print("PASS firewall before and after boot, no payload submitted")


def rollover():
    """Simulate Coolify's own stale sensor replacement on our empty, fenced test guest."""
    w = owned()
    base = w / "empty.qcow2"
    disk, = [item["inserted"]["image"] for item in p.lab.monitor(w, "query-block")
             if item.get("inserted", {}).get("image", {}).get("format") == "qcow2"]
    need(w / disk["filename"] == w / "os.qcow2" and w / disk["backing-filename"] == base
         and base.is_file() and not base.is_symlink(), "wrong overlay")
    p.fixture("empty")
    plan = invoke("restore-plan", want="RESTORE_PLAN")
    need(plan["phase"] == "ISOLATED", "not an isolated blank guest")
    cmd = "python3 -IB - " + shlex.quote(p.token("prod"))
    guest(cmd, br"""import sys
sys.path.insert(0, "/opt/solo-lab/tests")
import lab_guest
lab_guest.check_guest(sys.argv[1])
sys.path.insert(0, "/root/solo-rebuild")
from scripts import rebuild_restore as t
from scripts import rebuild_journal as journal
record = journal.journal()
lab_guest.need(record["phase"]=="ISOLATED" and record["plan"]["code"]==journal.code(), "wrong trial")
t.fence.verify()
t.sensor_preflight(record["detail"]["evidence"])
prior=t.running_sensor(record["detail"]["evidence"])
tag = t.sensor.version(record["detail"]["evidence"]["platform"])
t.panel.php(t.SENSOR_PROFILE + t.sensor.START[tag])
lab_guest.wait_for("replacement", lambda: lab_guest.docker(
    "inspect", "-f", "{{.State.Health.Status}}", "coolify-sentinel") == "healthy")
lab_guest.need(prior != t.running_sensor(record["detail"]["evidence"]), "sensor was not replaced")
t.fence.verify()
""")
    need(invoke("restore-plan", want="RESTORE_PLAN") == plan, "checked replacement blocked restore")
    baseline = witness()
    invoke("restore-plan", lost="FOREIGN_SENSOR_IMAGE", want="SENTINEL_DRIFT")
    need(invoke("restore-plan") == plan and witness() == baseline, "drift or plan mutated guest")
    print("PASS pre-import sensor replacement accepted, simulated tag drift refused, reservation unchanged")


def invalid_bindings():
    """No service may start when a prepared target gate or files directory has changed."""
    plan = invoke("restore-plan", want="RESTORE_PLAN")
    need(plan["phase"] == "STARTING_SERVICE", "not paused before deployment")
    ref = check.service("prod", "files")
    for item in ("role.sql", "runner.py", "extra"):
        base = "/srv/solo-portable/files/"
        name = base + ("files/extra" if item == "extra" else "gate/" + item)
        # Only modify our just-created, unused lab slot. Always restore exact bytes.
        old = guest("cat " + name).stdout if item != "extra" else None
        if old is None:
            guest("set -C; printf x > " + name)
        else:
            guest("printf '\\n' >>" + name)
        try:
            for _ in range(2):
                invoke("restore", plan["plan_id"], want="GATE_DRIFT")
                names = guest("docker ps -a --format '{{.Names}}'").stdout.decode().splitlines()
                need("web-" + ref not in names and "database-" + ref not in names, "unauthorized startup")
        finally:
            if old is None:
                guest(f'test "$(cat {name})" = x; unlink {name}')
            else:
                guest("cat > " + name, old)
                need(guest("cat " + name).stdout == old, "restored fixture")
    need(invoke("restore-plan") == plan, "changed approval")
    print("PASS staged role, supervisor and files drift rejected twice before the first deployment")


def unexpected_key(key):
    """A new previous key after the import receipt must block even the proxy start."""
    def checksum():
        return guest("sha256sum /data/coolify/source/.env").stdout

    change = r"""from pathlib import Path
import re,sys
path=Path("/data/coolify/source/.env")
content=path.read_bytes()
add=sys.argv[1]=="extra"
match=re.compile(rb"(?m)^APP_PREVIOUS_KEYS=(base64:[A-Za-z0-9+/]{43}=)" + (b"" if add else rb",\1") + rb"$")
value,count=match.subn(rb"APP_PREVIOUS_KEYS=\1" + (rb",\1" if add else b""),content)
assert count==1 and value!=content
path.write_bytes(value)
"""
    old, baseline = checksum(), witness()
    guest("python3 -IB - extra", change.encode())
    try:
        need(checksum() != old, "missing negative control")
        invoke("restore", key, want="KEY_HISTORY")
        need(witness() == baseline, "advanced with a different key history")
    finally:
        guest("python3 -IB - remove", change.encode())
    need(checksum() == old, "history fixture not restored")
    print("PASS unapproved previous key after lost response refused before resume")


def fault(*actions):
    key = invoke("restore-plan", want="RESTORE_PLAN")["plan_id"]
    invoke("restore", "0" * 64, want="PLAN_CHANGED")
    auth = guest("sha256sum /home/ops/.ssh/authorized_keys").stdout
    replacement = None
    for point in actions:
        uncertain = point in ("IMPORTING_PANEL", "PANEL_DATABASE")
        invoke("restore", key, lost=point)
        pending = invoke("status", want="INSPECT_PARTIAL_IMPORT" if uncertain else "RESTORE_PENDING")
        need(pending["reservation"] and pending["quarantine"] is True, "isolation changed")
        need(guest("sha256sum /home/ops/.ssh/authorized_keys").stdout == auth, "changed access")
        if uncertain:
            before = witness()
            invoke("restore-plan", want="INSPECT_PARTIAL_IMPORT")
            invoke("restore", key, want="INSPECT_PARTIAL_IMPORT")
            need(witness() == before, "repeated an uncertain import")
            guest("if compgen -G '/run/solo-rebuild-*' >/dev/null; then exit 1; fi")
            q.former_key()
            print("PASS quarantined ambiguous panel import, no retry or SSH mutation")
            return
        need(invoke("restore-plan")["plan_id"] == key, "unexpected new transaction")
        if point == "PANEL_IMPORTED":
            unexpected_key(key)
            sensor = guest("docker inspect -f '{{.Id}}' coolify-sentinel").stdout
            invoke("restore", key, lost="FOREIGN_REGISTRY", want="PANEL_ACTION")
            need(invoke("status", want="RESTORE_PENDING")["phase"] == point, "false launch intent")
            changed = sensor != guest("docker inspect -f '{{.Id}}' coolify-sentinel").stdout
            print("PASS registry refusal before sensor launch intent, independent replacement", changed)
        if point == "SENSOR_REPLACED":
            need(pending["phase"] == "BINDING_SENSOR", "sensor phase")
            row = json.loads(guest("cat /var/lib/solo-vps-rebuild/journal.json").stdout)
            replacement = guest("docker inspect -f '{{.Id}}' coolify-sentinel").stdout.decode().strip()
            need(replacement and replacement != row["detail"]["sensor_before"], "sensor unchanged")
        if replacement is not None:
            need(replacement == guest("docker inspect -f '{{.Id}}' coolify-sentinel").stdout.decode().strip(),
                 "second sensor replacement")
        if point == "STARTING_SERVICE":
            invalid_bindings()
        if point == "STAGED":
            need(pending["writer_access"] == ["CLOSED", "CLOSED"], "writer before opening")
            for slot in CASES:
                check.no_writer("prod", slot)
            reboot()
            closed()
            for slot in CASES:
                app.wait_service("prod", check.service("prod", slot))
                check.no_writer("prod", slot)
            p.fixture("heartbeat")
            renewed = invoke("restore-plan", want="REAUTHORIZE_OPENING")
            need(renewed["plan_id"] != key and renewed["operation"] == pending["operation"], "stale renewal")
            before = witness()
            invoke("restore", key, want="PLAN_CHANGED")
            need(witness() == before, "unexpected effect after restart")
            key = renewed["plan_id"]
            print("PASS restart with all restored writers still closed, original approval refused")
        if point == "FIRST_WRITER":
            need(pending["writer_access"] == ["ACTIVE", "CLOSED"] and pending["rollback"] is False, "partial handoff")
            check.no_writer("prod", "notes")
            check.web("prod", "read", "photo", "200 1|file-photo", "files")
        print("PASS interrupted", point, pending["phase"], pending.get("writer_access", "-"))


def reauthorize():
    """The first writer may already have new data. Do not re-import either database."""
    plan = invoke("restore-plan", want="RESTORE_PLAN")
    need(plan["phase"] == "OPENING", "first writer not reached")
    check.web("prod", "write", "new", "201 2|file-new", "files")
    check.rows("prod", ["photo", "new"], "files")
    reboot()
    closed()
    for slot in CASES:
        app.wait_service("prod", check.service("prod", slot))
    p.fixture("heartbeat")
    pending = invoke("status", want="RESTORE_PENDING")
    need(pending["writer_access"] == ["ACTIVE", "CLOSED"] and pending["quarantine"], "writer changed")
    resumed = invoke("restore-plan", want="REAUTHORIZE_OPENING")
    need(resumed["plan_id"] != plan["plan_id"] and resumed["operation"] == plan["operation"], "old plan")
    before = witness()
    invoke("restore", plan["plan_id"], want="PLAN_CHANGED")
    need(witness() == before, "write after reboot without fresh approval")
    check.rows("prod", ["photo", "new"], "files")
    check.no_writer("prod", "notes")
    start = time.monotonic()
    invoke("restore", resumed["plan_id"], want="PRIVATE_VERIFIED", lost="SLOW_APPROVAL")
    need(time.monotonic() - start >= 190, "delayed cold check missing")
    print("PASS cold resume after a delay longer than the previous readiness deadline")
    check.rows("prod", ["photo", "new"], "files")
    check.rows("prod", ["first"], "notes")
    check.web("prod", "write", "new", "201 2|file-new", "notes")
    proof(False)
    print("PASS interrupted opening, new boot and fresh approval, retained private writes on one database")


def final():
    plan = invoke("restore-plan")
    repeat_only = plan["reason_code"] == "RECHECK_REQUIRED"
    invoke("restore", plan["plan_id"], want="PRIVATE_VERIFIED")
    before = witness()
    no_op = invoke("restore-plan", want="RECHECK_REQUIRED")
    repeat = invoke("restore", no_op["plan_id"], want="PRIVATE_VERIFIED")
    need(not no_op["changes"] and not repeat["changes"] and before == witness(), "changed recheck")
    closed()
    q.former_key()
    proof(not repeat_only)
    if not repeat_only:
        q.write(False)
    reboot()
    closed()
    p.fixture("heartbeat")
    q.former_key()
    before = witness()
    slow = invoke("status", want="CHECK_REPLACEMENT", lost="SERVICE_TIMEOUT")
    need(slow["failed_check"] == "SERVICE_READ_TIMEOUT" and slow["quarantine"] == "UNKNOWN"
         and slow["phase"] == "PRIVATE_VERIFIED" and slow["writer_access"] == ["ACTIVE", "ACTIVE"]
         and not slow["changes"] and slow["exit_code"] == 2 and before == witness(),
         "failed read marked current or changed the deployment")
    need(invoke("status", want="PRIVATE_VERIFIED")["public_handoff"] is False, "public claim")
    proof(False)
    need(before == witness(), "read-only recheck changed the deployment")
    q.sensor_profile()
    print("PASS new writes, exact old data and source-independent reboot")


def witness(*, unclaimed=False):
    check = ("test ! -e /var/lib/solo-vps-rebuild; test ! -e /var/lib/solo-vps/operation-guard/reservation.json"
             if unclaimed else "sha256sum /var/lib/solo-vps-rebuild/journal.json /var/lib/solo-vps/operation-guard/reservation.json")
    return guest(check + """
ids=$(docker ps -aq --no-trunc)
test -n "$ids"
docker inspect -f '{{.Id}} {{.State.StartedAt}} {{.RestartCount}}' $ids | sort""").stdout


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"new": fresh, "new-current": lambda: fresh(current=True),
         "preload": preload, "branch": lambda: trial(True), "blank": lambda: trial(False),
         "code": q.helpers, "retag": wrong_image, "mismatch": mismatch, "observed": q.observed,
         "isolate": isolate, "closed": closed, "rollover": rollover,
         "uncertain": lambda: fault("PANEL_DATABASE"), "reauthorize": reauthorize,
         "interrupt": lambda: fault("PANEL_IMPORTED", "SENSOR_REPLACED", "STARTING_SERVICE",
                                    "DEPLOYED", "STAGED", "FIRST_WRITER"),
         "finish": final}[step]()
