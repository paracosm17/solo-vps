"""P5. Guarded client-route changes on the already recovered disposable P4 pair."""
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time

import mini
import pair as p
import recovery as dr
import storage
from storage import need, digest

ROOT = dr.HISTORY / "cutover-v2"
LOG = ROOT / "journal"
PATH = ROOT / "selected"
ACTIONS = ("mini", "write", "single", "mini")
ROUTES = ("single", "mini", "mini", "single", "mini")
DB = dr.DB + " -q"
APP = "app.solo.test"
TIMEOUT = 4


def store(path, payload):
    p.lab.private(ROOT)
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as temp:
        temp.write(mini.canonical(dict(body=payload, tag=storage.seal(payload))))
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(temp.name, path)
    fd = os.open(ROOT, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(path):
    p.lab.private(ROOT)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        meta = os.fstat(f.fileno())
        need(meta.st_uid == os.getuid() and meta.st_mode == 0o100600 and meta.st_nlink == 1
             and meta.st_size <= 8192, "unsafe state")
        raw = f.read(8193)
    obj = json.loads(raw)
    need(mini.canonical(obj) == raw and secrets.compare_digest(obj["tag"], storage.seal(obj["body"])),
         "state changed")
    return obj["body"]


def selection(key, cursor):
    return dict(plan=key, revision=(0, 1, 1, 2, 3)[cursor], route=ROUTES[cursor])


def current_selection(key):
    data = load(PATH)
    need(any(data == selection(key, i) for i in range(len(ROUTES))), "unknown route")
    return data


def route(key):
    return current_selection(key)["route"]


def control():
    data = mini.read()
    need(data["index"] == len(mini.ACTIONS) and data["intent"] is None, "incomplete mini")
    mini.check_completed(data)
    dr.check_fence(dr.ROUTED)
    report = json.loads((dr.HISTORY / "restored").read_bytes())
    receipt = storage.authenticate(json.loads(dr.RECEIPT.read_bytes()), time.time())
    need(report["journal"] == digest(mini.JOURNAL.read_bytes())
         and report["generation"] == receipt["generation"], "replacement mismatch")
    return digest(mini.canonical(report))


def sql(statement, container=None):
    command = DB
    if container is not None:
        need(re.fullmatch("[0-9a-f]{64}", container) and DB.count("solo-lab-db") == 1, "writer id")
        command = DB.replace("solo-lab-db", container)
    return dr.copy.prod(command, (statement + "\n").encode()).decode().splitlines()


def writer(*, pin=False):
    image = dr.copy.prod("sudo -n docker inspect --format '{{.Id}} {{.State.StartedAt}}' solo-lab-db")
    container = image.split()[0].decode("ascii")
    proof = sql("SELECT system_identifier FROM pg_control_system(); SELECT pg_is_in_recovery(); "
                "SHOW transaction_read_only; SELECT n FROM lab_data ORDER BY n;", container)
    need(len(proof) == 45 and proof[0].isdigit() and proof[1:3] == ["f", "off"]
         and proof[3:] == list(map(str, range(1, 43))), "writer not ready")
    binding = digest(image + mini.canonical(proof))
    return (container, binding) if pin else binding


def transaction(plan):
    if sql("SELECT to_regclass('public.p5_transaction_v2') IS NULL;") == ["t"]:
        return False
    rows = sql("SELECT id, value FROM public.p5_transaction_v2;")
    need(rows == [plan["id"] + "|" + plan["value"]], "ambiguous writer")
    return True


def record(plan):
    # Exactly one transaction in the dedicated fixture. Never roll back the P4
    # data or use ON CONFLICT to disguise an unexpected row.
    need(all(re.fullmatch("[a-f0-9]{64}", plan[k]) for k in ("id", "value")), "bad input")
    container, binding = writer(pin=True)
    need(binding == plan["writer"], "writer replaced")
    sql("BEGIN; CREATE TABLE public.p5_transaction_v2 (id text primary key, value text NOT NULL); "
        f"INSERT INTO public.p5_transaction_v2 VALUES ('{plan['id']}', '{plan['value']}'); COMMIT;", container)


def code():
    return digest(Path(__file__).read_bytes() + (p.HERE / "traffic.py").read_bytes()
                  + (p.HERE / "migration.py").read_bytes()
                  + (p.HERE / "recovery.py").read_bytes() + (p.HERE / "storage.py").read_bytes())


def begin():
    station, _ = dr.fetch()
    need(station["app_db"] == dr.witness() and station["images"] == dr.images(), "P4 data changed")
    plan = dict(id=secrets.token_hex(32), value=secrets.token_hex(32), generation=control(),
                writer=writer(), canary=station["canary"], witness=station["app_db"],
                name=APP, ttl=0, code=code(), actions=list(ACTIONS))
    need(not transaction(plan), "existing transaction")
    ROOT.mkdir(mode=0o700)
    key = digest(mini.canonical(plan))
    store(PATH, selection(key, 0))
    store(LOG, dict(plan=plan, index=0, intent=None))
    return key


def expected(key, i):
    return selection(key, i), i >= 2


def inspect(key):
    data = load(LOG)
    plan, i = data["plan"], data["index"]
    need(digest(mini.canonical(plan)) == key and plan["code"] == code()
         and plan["actions"] == list(ACTIONS), "PLAN_CHANGED")
    need(type(i) is int and 0 <= i <= len(ACTIONS) and
         (data["intent"] is None or (i < len(ACTIONS) and data["intent"] == ACTIONS[i])), "cursor")
    need(control() == plan["generation"] and writer() == plan["writer"] and
         dr.witness() == plan["witness"], "writer drift")
    need(dr.copy.prod("sudo -n sha256sum /opt/solo-lab/uploads/canary").decode().split()[0]
         == plan["canary"], "file drift")
    state = load(PATH), transaction(plan)
    if state == expected(key, i):
        return data, False
    need(data["intent"] is not None and state == expected(key, i + 1), "RESUME_REQUIRED")
    return data, True


def confirmation(key, data):
    need(data["index"] == 2 and transaction(data["plan"]), "reconcile first")
    return digest(mini.canonical([key, data["plan"]["writer"], data["plan"]["value"], "single"]))


def step(key, index, fault=None, approval=None):
    with (p.HOME / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data, done = inspect(key)
        i = data["index"]
        need(type(index) is int and 0 <= index <= len(ACTIONS), "bad index")
        if data["intent"] is None and (i == index + 1 or i == index == len(ACTIONS)):
            return "NO_OP"
        need(i == index, "out of order")
        if i == 2:
            need(approval == confirmation(key, data), "confirm direction after write")
        if data["intent"] is None:
            data["intent"] = ACTIONS[i]
            store(LOG, data)
        if fault == "before":
            os._exit(73)
        if not done:
            need(control() == data["plan"]["generation"], "coordinator unavailable")
            if ACTIONS[i] == "write":
                record(data["plan"])
            else:
                store(PATH, selection(key, i + 1))
        if fault == "after":
            os._exit(73)
        after, done = inspect(key)
        need(after == data and done, "no receipt")
        store(LOG, dict(data, index=i + 1, intent=None))
        return "COMMITTED"


if __name__ == "__main__":
    # Only the parent test harness requests faults. Nothing sensitive in argv.
    request = json.load(sys.stdin)
    print(step(**request))
