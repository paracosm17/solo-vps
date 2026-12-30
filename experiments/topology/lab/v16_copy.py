"""Source outage, exact off-guest backup, isolated PostgreSQL rehearse and loss simulation."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import time
from types import SimpleNamespace

from v16_pair import CASES, IMAGE, PIN, PRIVATE, ROOT, STATE, app, check, cli, guest, invoke, model
from v16_pair import need, owned, p, proof

CIPHER = ROOT / "generation.age"
REPO = ROOT / "vault"
PASSWORD = ROOT / "keys" / "restic"
SNAPSHOT = ROOT / "snapshot"
RESTIC = ["restic", "--no-cache", "-r", REPO, "-p", PASSWORD]


def reboot():
    before = guest("cat /proc/sys/kernel/random/boot_id").stdout
    guest("systemctl reboot", check=False)
    for _ in range(120):
        time.sleep(2)
        result = guest("systemctl is-active --quiet docker; cat /proc/sys/kernel/random/boot_id", check=False)
        if result.returncode == 0 and result.stdout.strip() and result.stdout != before:
            p.login("prod")
            print("PASS changed boot, fresh admin SSH and sudo")
            return
    raise RuntimeError("could not verify a new boot")


def early():
    proof()
    before = invoke("status")
    need(before["reason_code"] in ("NO_RECOVERY", "CANCELLED") and not before.get("reservation"), "busy")
    file = STATE / "inventory.json"
    full = file.read_bytes()
    try:
        spec = json.loads(full)
        spec["services"].pop()
        file.write_text(json.dumps(spec))
        invoke("capture-plan", want="INVENTORY_DISAGREES")
    finally:
        file.write_bytes(full)
    invoke("capture", "f" * 64, want="PLAN_CHANGED")
    need(invoke("status") == before, "unexpected reservation")
    plan = invoke("capture-plan")
    need(plan == invoke("capture-plan") and plan["services"] == len(CASES), "plan")
    invoke("capture", plan["plan_id"], lost="FROZEN")
    for slot in CASES:
        check.no_writer("prod", slot)
    invoke("cancel-capture", plan["plan_id"], want="CANCELLED")
    need(invoke("cancel-capture", plan["plan_id"])["changes"] == 0, "cancel retry")
    proof()


def claim_loss():
    """Lose both replies around the reservation while preserving the original operation."""
    proof()
    key = invoke("capture-plan")["plan_id"]
    invoke("capture", key, lost="BEFORE_CLAIM")
    pending = invoke("status", want="CAPTURE_PENDING")
    need(pending["phase"] == "CLOSING" and pending["operation"] == key
         and not pending["reservation"], "not an unpaired source")
    proof()
    reboot()
    for slot in CASES:
        app.wait_service("prod", check.service("prod", slot))
    p.fixture("heartbeat")
    proof()
    invoke("capture", key, want="PLAN_CHANGED")
    plan = invoke("return-source-plan", want="RETURN_SOURCE_PLAN")
    need(plan["operation"] == key and plan["plan_id"] != key, "expected independent consent")
    invoke("return-source", key, want="PLAN_CHANGED")
    invoke("return-source", plan["plan_id"], lost="AFTER_CLAIM")
    paired = invoke("status", want="CAPTURE_PENDING")
    need(paired == dict(pending, reservation=True), "other change during claim")
    invoke("return-source", plan["plan_id"], want="PLAN_CHANGED")
    next_plan = invoke("return-source-plan", want="RETURN_SOURCE_PLAN")
    need(next_plan["operation"] == key and next_plan["plan_id"] not in (key, plan["plan_id"]), "stale consent")
    invoke("return-source", next_plan["plan_id"], want="SOURCE_RETURNED")
    done = invoke("status", want="CANCELLED")
    need(done["operation"] == key and not done["reservation"], "source still claimed")
    proof()
    print("PASS both sides of durable CLOSING claim after reboot, same operation, independent approvals")


def power_loss():
    key = invoke("capture-plan")["plan_id"]
    invoke("capture", key, lost="SNAPSHOT")
    stopped = invoke("status", want="CAPTURE_PENDING")
    need(stopped["phase"] == "SNAPSHOT" and stopped["reservation"], "source interruption")
    guest('test "$(docker inspect -f "{{.State.Status}}" coolify)" = exited')
    for slot in CASES:
        check.no_writer("prod", slot)
    reboot()
    for slot in CASES:
        ref = check.service("prod", slot)
        app.wait_service("prod", ref)
        check.no_writer("prod", slot)
    invoke("capture", key, want="CHECK_SOURCE_AFTER_REBOOT")
    invoke("cancel-capture", key, want="CHECK_SOURCE_AFTER_REBOOT")
    plan = invoke("return-source-plan", want="RETURN_SOURCE_PLAN")
    need(plan["operation"] == key and plan["plan_id"] != key, "stale consent")
    invoke("return-source", key, want="PLAN_CHANGED")
    invoke("return-source", plan["plan_id"], want="SOURCE_RETURNED")
    invoke("status", want="CANCELLED")
    p.fixture("heartbeat")
    proof()


def capture():
    key = invoke("capture-plan", want="CAPTURE_PLAN")["plan_id"]
    invoke("capture", key, lost="STORED")
    state = invoke("status", want="CAPTURE_PENDING")
    need(state["phase"] == "STORED" and state["reservation"] and state["operation"] == key, "no durable export")
    for slot in CASES:
        check.no_writer("prod", slot)
    invoke("cancel-capture", key, want="FINISH_CAPTURE")
    invoke("capture", key, lost="CAPTURED")
    need(invoke("status", want="CAPTURE_PENDING")["reservation"], "lost lease")
    result = invoke("capture", key, want="CAPTURED")
    need(result["changes"] == 0 and result["sha256"] == state["sha256"], "re-exported")
    need(invoke("capture", key, want="CAPTURED") == result, "non-idempotent read")
    final = invoke("status", want="CAPTURED")
    need(not final["reservation"], "source still reserved")
    proof()
    PIN.write_text(final["sha256"])
    data = STATE / (key + ".age")
    invoke("inspect", archive=data, sha="0" * 64, want="ARCHIVE_MISMATCH")
    with tempfile.TemporaryDirectory(dir=ROOT) as path:
        other = Path(path) / "identity"
        sp.run(["age-keygen", "-o", other], check=True, capture_output=True)
        invoke("inspect", archive=data, identity=other, want="DECRYPT_FAILED")
    need(invoke("inspect", archive=data, want="GENERATION_CHECKED")["restore"] == "UNTESTED", "false readiness")
    same_host()
    print("PASS consistent recovery point, both services reopened, no new public route")


def same_host():
    before = invoke("status", want="CAPTURED")
    need(not before["reservation"] and before["sha256"] == PIN.read_text(), "source receipt")
    data = STATE / (before["operation"] + ".age")
    need(invoke("isolate-plan", archive=data, want="NEW_MACHINE_REQUIRED")["exit_code"] == 2,
         "source accepted as destination")
    need(invoke("status", want="CAPTURED") == before, "source receipt changed")
    print("PASS source refused as its own target, receipt unchanged")


def fetch():
    snapshot = SNAPSHOT.read_text()
    need(re.fullmatch("[a-f0-9]{64}", snapshot), "exact restoration")
    with tempfile.TemporaryDirectory(dir=ROOT) as path:
        sp.run([*RESTIC, "restore", "--verify", snapshot, "--target", path], check=True, capture_output=True)
        for dest, checksum in ((CIPHER, PIN), (IMAGE, ROOT / "image-pin")):
            part = Path(path) / dest.name
            need(part.is_file() and not part.is_symlink()
                 and hashlib.sha256(part.read_bytes()).hexdigest() == checksum.read_text(), "generation mismatch")
            if dest.exists():
                need(part.read_bytes() == dest.read_bytes(), "local collision")
            else:
                part.rename(dest)
    invoke("inspect", want="GENERATION_CHECKED")
    print("PASS offline exact restic copy, ciphertext and deployment image")


def external():
    need(not REPO.exists() and not PASSWORD.exists() and not CIPHER.exists(), "backup exists")
    PASSWORD.write_text(secrets.token_hex(32))
    sp.run([*RESTIC, "init"], capture_output=True, check=True)
    key = invoke("status", want="CAPTURED")["operation"]
    data = STATE / (key + ".age")
    shutil.copyfile(data, CIPHER)
    need(hashlib.sha256(CIPHER.read_bytes()).hexdigest() == PIN.read_text(), "wrong copy")
    with tempfile.TemporaryDirectory(dir=ROOT) as path:
        marker = Path(path) / "decoy"
        marker.write_text("newer snapshot is not the approved recovery generation")
        sp.run([*RESTIC, "backup", CIPHER.name, IMAGE.name], cwd=ROOT, check=True, capture_output=True)
        item, = json.loads(sp.check_output([*RESTIC, "snapshots", "--json"]))
        SNAPSHOT.write_text(item["id"])
        time.sleep(1)
        sp.run([*RESTIC, "backup", marker.name], cwd=path, check=True, capture_output=True)
    verify_external()


def verify_external():
    # restic snapshots --latest groups by paths. The decoy has other paths.
    exact = SNAPSHOT.read_text()
    items = json.loads(sp.check_output([*RESTIC, "snapshots", "--json"]))
    need(len(items) == 2, "wrong backup repository")
    selected, = [item for item in items if item["id"] == exact]
    newer, = [item for item in items if item["id"] != exact]
    need({Path(p).name for p in selected["paths"]} == {CIPHER.name, IMAGE.name}
         and [Path(p).name for p in newer["paths"]] == ["decoy"]
         and newer["time"][:19] > selected["time"][:19], "positive control missing")
    sp.run([*RESTIC, "check", "--read-data"], check=True, capture_output=True)
    if CIPHER.exists():
        need(not CIPHER.is_symlink() and hashlib.sha256(CIPHER.read_bytes()).hexdigest() == PIN.read_text(),
             "unexpected archive")
        CIPHER.unlink()
    fetch()


TRIAL = r"""import os,re,secrets,sys,time,subprocess as sp
sys.path.insert(0,"/root/solo-rebuild")
from scripts.portable_database import Database
from scripts.existing_common import require
mode,image,proof,key=sys.argv[1:]
os.environ["POSTGRES_PASSWORD"]=secrets.token_hex(24)
data=sys.stdin.buffer.read()
require(mode in ("app","panel") and data.startswith(b"PGDMP") and re.fullmatch("sha256:[a-f0-9]{64}",image))
cid=sp.check_output(["docker","run","--rm","-d","--network=none","--tmpfs","/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
    "--memory=768m","-e","POSTGRES_DB=portable","-e","POSTGRES_PASSWORD",image],text=True).strip()
require(re.fullmatch("[a-f0-9]{64}", cid))
try:
 for i in range(100):
  if not sp.call(["docker","exec",cid,"pg_isready","-h","127.0.0.1"],stdout=sp.DEVNULL,stderr=sp.DEVNULL):break
  time.sleep(1)
 else: raise RuntimeError("trial database")
 db=Database(cid)
 if mode=="app":
  db.sql("CREATE ROLE solo_app NOLOGIN; GRANT USAGE,CREATE ON SCHEMA public TO solo_app")
  db.import_dump(data,proof)
  require(db.sql("SELECT id,name,payload FROM events ORDER BY id")==("1|"+key+"|file-"+key).encode())
  require(db.sql("SELECT last_value FROM events_id_seq")==b"1")
 else:
  sp.run(["docker","exec","-i",cid,"pg_restore","-U","postgres","-d","portable","--exit-on-error","--no-owner","--no-acl"],
         input=data,check=True,capture_output=True,timeout=180)
  require(db.sql("SELECT (SELECT count(*) FROM users),(SELECT count(*) FROM services),(SELECT count(*) FROM servers),(SELECT count(*) FROM personal_access_tokens)")==b"1|2|1|0")
finally:
 sp.run(["docker","stop","-t","12",cid],check=True,stdout=sp.DEVNULL)
"""


def rehearsal():
    info, raw = cli.decrypt(SimpleNamespace(sha256=PIN.read_text(), archive=CIPHER, identity=PRIVATE))
    doc = model.validate(raw)

    def trial(name, image, data, proof="none", key="none"):
        guest(shlex.join(["python3", "-IBc", TRIAL, name, image, proof, key]), model.binary(data))
    trial("panel", info["platform"]["images"]["coolify-db"], doc["panel"]["dump"])
    for row in info["inventory"]["services"]:
        slot = row["slot"]
        data = doc["services"][slot]
        key = CASES[slot]
        trial("app", row["postgres"], data["dump"], data["db"], key)
        need(model.binary(data["files"][key][1]) == ("file-" + key).encode(), "file")
    print("PASS exact control dump and two application restores without networking, contents and files")


def lose():
    # Final checks must succeed in this invocation immediately before retirement.
    fetch()
    rehearsal()
    proof()
    receipt = invoke("status", want="CAPTURED")
    need(receipt["sha256"] == PIN.read_text() and not receipt["reservation"], "source receipt")
    need((STATE / "inventory.json").is_file() and not STATE.is_symlink(), "test source")
    need(owned().is_dir(), "private lab")
    p.login("prod")
    p.lab.destroy(p.work("prod"))
    p.work("prod").rmdir()
    shutil.rmtree(STATE)
    CIPHER.unlink()
    IMAGE.unlink()
    need(not p.work("prod").exists() and not STATE.exists(), "lab source remains")
    print("PASS source disposable disk and original controller workspace gone")
    fetch()


if __name__ == "__main__":
    for action in sys.argv[1:]:
        {"early": early, "claim": claim_loss, "reboot": power_loss, "capture": capture, "external": external,
         "same-host": same_host,
         "check-external": verify_external, "verify": rehearsal, "lose": lose, "fetch": fetch}[action]()
