"""An isolated two-service move on the retained 1.3 pair. Never accepts host arguments."""
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tarfile
import time

import pair as p
from scripts import portable_model as portable, worker_model

need = p.lab.require
IMAGE = "solo-portable-demo:v14"
PG = "postgres@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93"
WORK = "/opt/solo-lab/portable"
NODES = ("prod", "edge")
NAMESPACE = os.environ.get("V14_SET", "")
need(re.fullmatch("[a-z]{0,8}", NAMESPACE), "fixture name")
RUN = p.HOME / ("move-" + NAMESPACE) if NAMESPACE else p.HOME


def physical(slot):
    return NAMESPACE + slot


def guest(node, command, data=b"", check=True):
    return p.invoke(node, "sudo -n bash -euo pipefail -c " + shlex.quote(command), data, check=check)


def images(*, standalone=False):
    base = 'alpine@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2'
    spec = ('FROM ' + base + '\nRUN apk add --no-cache python3 postgresql-client\nCOPY app.py /demo.py\n').encode()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tf:
        for name, data in [("Dockerfile", spec), ("app.py", (p.HERE / "v14_demo.py").read_bytes())]:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            tf.addfile(item, io.BytesIO(data))
    for node in NODES:
        p.login(node)
        guest(node, 'df -h /; test "$(df -Pk / | tail -1 | awk \'{print $4}\')" -gt 5000000; '
                    f'docker image inspect {PG} >/dev/null || docker pull {PG}')
    print("PASS space, Postgres image and administrator")
    # Only the disposable builder's apk step needs a package network. The two
    # services keep the outbound fence for the full run.
    guest("prod", f"docker build --network=host --provenance=false -t {IMAGE} -", archive.getvalue())
    print("PASS local application build")
    # Transfer only the synthetic image, entirely in memory.
    image = guest("prod", f"docker save {IMAGE} | gzip -1").stdout
    need(0 < len(image) < (256 << 20), "bounded image transport")
    if standalone:
        return image
    guest("edge", "gzip -d | docker load", image)
    proof = [guest(node, f"docker image inspect --format '{{{{.Id}}}}' {IMAGE} {PG}").stdout for node in NODES]
    need(proof[0] == proof[1] and len(proof[0].splitlines()) == 2, "image identity mismatch")
    print("PASS exact application and PostgreSQL image IDs")



def load_tools():
    package = sp.check_output(["tar", "-cf", "-", "scripts", "bin/solo-vps", "templates/portable",
                               "config", "experiments/topology/lab/v14_panel.py"], cwd=p.ROOT)
    for node in NODES:
        guest(node, f"install -d -m 700 {WORK}; tar xf - -C {WORK}", package)
    print("PASS guest tools copied")


def initialize(node, slot, mode):
    slot = physical(slot)
    cmd = f"cd {WORK}; bin/solo-vps migrate init-plan --slot {slot} --mode {mode}"
    plan = json.loads(guest(node, cmd).stdout)
    need(plan["reason_code"] == "PREPARE_SLOT", "init plan")
    apply = cmd.replace("init-plan", "init") + " --approve-plan " + plan["plan_id"]
    need(json.loads(guest(node, apply).stdout)["reason_code"] == "SLOT_PREPARED", "init")
    repeat = guest(node, apply, check=False)
    need(repeat.returncode == 2 and json.loads(repeat.stdout)["reason_code"] == "SLOT_OCCUPIED", "overwrite")
    print("PASS init and overwrite refusal", node, slot)


def provision():
    if NAMESPACE:
        RUN.mkdir(mode=0o700)
    for node, role in zip(NODES, ("source", "target")):
        initialize(node, "notes", role)


def isolate():
    for node in NODES:
        guest(node, r"""wan=$(ip -j route show default | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["dev"])')
[[ "$wan" =~ ^[a-z0-9]+$ ]]
nft -f - <<END
create table inet portable_lab
add chain inet portable_lab external { type filter hook forward priority -20; policy accept; }
add rule inet portable_lab external oifname "$wan" counter drop
END
nft list chain inet portable_lab external | grep -q 'counter packets 0 bytes 0 drop'
""")
    print("PASS fixture outbound fence")


def enroll(node, slot="notes", restart=False, stop=False, *, standalone=False):
    slot = physical(slot)
    result = guest("prod", f"python3 -IB {WORK}/experiments/topology/lab/v14_panel.py {p.token('prod')} "
                   + node + " " + slot + (" restart" if restart else " stop" if stop else " standalone" if standalone else ""))
    row = json.loads(result.stdout)
    need(re.fullmatch("[a-z0-9]{16,64}", row["service"]), "panel ID")
    dest = p.lab.owned(p.work(node)) / ("service-" + slot)
    if dest.exists():
        need(dest.read_bytes() == result.stdout, "service replaced")
    else:
        dest.write_bytes(result.stdout)
    print("PASS panel service", node, slot)
    return row


def deploy():
    for node in NODES:
        enroll(node)


def restart():
    for node in NODES:
        enroll(node, restart=True)


STATE = RUN / "solo-migration"


def config(left="prod", right="edge", start="notes", end="notes", state=STATE):
    need(left != right, "hosts")
    state.mkdir(mode=0o700)
    identity = state.parent / ".outside-identity"
    if not identity.exists():
        sp.run(["age-keygen", "-o", identity], capture_output=True, check=True)
    recipient = sp.check_output(["age-keygen", "-y", identity], text=True).strip()
    app, database = guest(left, f"docker image inspect --format '{{{{.Id}}}}' {IMAGE} {PG}").stdout.decode().split()
    spec = dict(schema=portable.PROFILE, app="notes", image=app, postgres=database, recipient=recipient)
    for side, name, slot in [("source", left, start), ("target", right, end)]:
        work = p.lab.owned(p.work(name))
        row = json.loads((work / ("service-" + physical(slot))).read_bytes())
        pin, = [line.split() for line in (work / "pins").read_text().splitlines()
                if line and not line.startswith("#")]
        need(len(pin) == 3 and pin[1] == "ssh-ed25519", "guest key")
        public = " ".join(pin[1:])
        (state / side).write_bytes((work / "admin").read_bytes())
        os_name = guest(name, '. /etc/os-release; echo "$ID-$VERSION_ID-$(dpkg --print-architecture)"')
        system = os_name.stdout.decode().strip()
        need(system in worker_model.SYSTEMS, "guest system")
        spec[side] = dict(row, host="127.0.0.1", port=p.port(name), ssh_host_key=public, system=system)
    if all(spec[side]["system"] == "ubuntu-24.04-amd64" for side in ("source", "target")):
        spec["schema"] = portable.FORMAT
        for side in ("source", "target"):
            del spec[side]["system"]
    portable.profile(spec, True)
    (state / "profile.json").write_text(json.dumps(spec))
    print("PASS controller keys and pins for two disposable guests")


def cli(action, *args, expected=None, state=STATE):
    argv = [p.ROOT / "bin/solo-vps", "migrate", action, "--lab", "--state", state, *args]
    r = sp.run(argv, capture_output=True, timeout=1200)
    if not r.stdout:
        print("CLI exception", [l.rsplit(':', 1)[0][:42] for l in r.stderr.decode().splitlines()
                                if re.match(r"^[A-Za-z]+Error:", l)])
        raise RuntimeError("no JSON")
    doc = json.loads(r.stdout)
    print(action, doc["reason_code"], doc.get("phase", "-"), doc.get("changes", "-"), flush=True)
    need(doc["exit_code"] == r.returncode and doc["schema"] == "solo-vps.migrate.v1", "CLI status")
    if expected is None:
        need(not r.returncode, "unexpected refusal")
    else:
        need(doc["reason_code"] == expected, "reason code")
    return doc


def plans():
    cli("status")
    cli("stage-plan", expected="STAGE")


def rehearsal():
    """Recover a real dump and uploads with no connection to either live database."""
    service = json.loads((p.lab.owned(p.work("prod")) / ("service-" + physical("notes"))).read_bytes())["service"]
    result = guest("prod", f"""cd {WORK}
python3 -B - {service} {PG} <<'EO'
import os,secrets,sys,time,subprocess as sp
from scripts.portable_database import Database
from scripts.existing_common import require
from pathlib import Path
_,svc,pg=sys.argv
db=Database("database-"+svc)
require(db.check() and not db.empty())
data=db.dump("custom")
proof=db.signature()
os.environ["POSTGRES_PASSWORD"]=secrets.token_hex(24)
cid=sp.check_output(["docker","run","--rm","-d","--network=none","--tmpfs","/var/lib/postgresql/data",
                     "--memory=384m","-e","POSTGRES_DB=portable","-e","POSTGRES_PASSWORD",pg], text=True).strip()
try:
 for i in range(90):
  if not sp.call(["docker","exec",cid,"pg_isready","-h","127.0.0.1"],stdout=sp.DEVNULL,stderr=sp.DEVNULL):break
  time.sleep(1)
 else:raise RuntimeError('rehearsal failed')
 other=Database(cid)
 other.sql("CREATE ROLE solo_app NOLOGIN; GRANT USAGE,CREATE ON SCHEMA public TO solo_app")
 other.import_dump(data,proof)
 other.import_dump(data,proof)
 require(other.sql("select id,name,payload from events order by id")==b"1|first|file-first")
 require(other.sql("select last_value from events_id_seq")==b"1")
 require(Path("/srv/solo-portable/{physical("notes")}/files/data/first").read_bytes()==b"file-first")
 require(db.signature()==proof)
 print("PASS isolated dump restore, sequence, role and original file")
finally:
 sp.run(["docker","stop","-t","15",cid],check=True,stdout=sp.DEVNULL)
EO""")
    print(result.stdout.decode().strip())


def wait_service(node, ref):
    """Compose starts web only after the database's health check passes."""
    need(re.fullmatch("[a-z0-9]{16,64}", ref), "guest service")
    command = ("health=$(docker inspect -f '{{.State.Health.Status}}' database-" + ref + ")\n"
               "test \"$health\" = healthy\n"
               "docker exec web-" + ref + " python3 -IBc 'pass'")
    for _ in range(120):
        if guest(node, command, check=False).returncode == 0:
            return
        time.sleep(2)
    raise RuntimeError("service startup")


def wait_ready():
    for node in NODES:
        ref = json.loads((p.lab.owned(p.work(node)) / ("service-" + physical("notes"))).read_bytes())["service"]
        wait_service(node, ref)
    print("PASS guest databases and web containers started")


def stop_obsolete():
    # First lab iteration only, before exercising the migration protocol.
    for node in NODES:
        row = json.loads((p.lab.owned(p.work(node)) / "service-blog").read_bytes())
        need(row["slot"] == "blog", "previous test service")
        enroll(node, "blog", stop=True)


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"images": images, "copy": load_tools, "init": provision, "isolate": isolate, "deploy": deploy, "ready": wait_ready, "restart": restart, "config": config, "plans": plans, "rehearse": rehearsal, "old": stop_obsolete}[step]()
