"""Use the shipped CLI on a private pair, with a separate injector for ACK tests."""
import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tempfile
import time

from v14_pair import RUN, STATE, NODES, cli, config, enroll, guest, initialize, need, p, physical
from v14_checks import no_writer, outbound, rows, service, web
from scripts import portable_controller as ctl
from scripts.existing_common import decode, digest, encode, lock, read, save

SECOND = RUN / "second" / "solo-migration"


def protected_copy(node="prod", slot="notes", state=STATE, keys=("first",)):
    """Exercise an independent backup before the application gate closes."""
    ref = service(node, slot)
    other = "edge" if node == "prod" else "prod"
    rows(node, keys, slot)
    sql = guest(node, f"docker exec -u postgres database-{ref} pg_dump -Fc --no-owner -d portable").stdout
    bodies = [guest(node, f"cat /srv/solo-portable/{physical(slot)}/files/data/{name}").stdout.decode() for name in keys]
    bundle = encode([base64.b64encode(sql).decode(), bodies])
    dst = state.parent / "before-move.age"
    if not dst.exists():
        save(dst, ctl.age(decode(read(state / "profile.json"))["recipient"], bundle))
    clear = sp.run(["age", "-d", "-i", state.parent / ".outside-identity", dst],
                   capture_output=True, check=True).stdout
    raw, samples = decode(clear)
    need(samples == ["file-" + key for key in keys], "copy content")
    cid = guest(other, """export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
docker run --rm -d --network none --tmpfs /var/lib/postgresql/data --memory=384m -e POSTGRES_PASSWORD \
-e POSTGRES_DB=portable postgres:16-alpine""").stdout.decode().strip()
    need(len(cid) == 64 and cid.isalnum(), "isolation")
    try:
        guest(other, f"""for i in $(seq 1 60); do docker exec {cid} pg_isready -h 127.0.0.1 >/dev/null && exit 0; sleep 1; done; exit 1""")
        res = guest(other, f"""docker exec -i -u postgres {cid} pg_restore --single-transaction -Ox -d portable
docker exec -u postgres {cid} psql -XAtq -d portable -c 'SELECT id,name,payload FROM events ORDER BY id'""",
                    base64.b64decode(raw, validate=True))
        expected = [f"{i}|{key}|file-{key}" for i, key in enumerate(keys, 1)]
        need(res.stdout.decode().splitlines() == expected, "independent database restore")
    finally:
        guest(other, f"docker stop -t 15 {cid}")
    print("PASS encrypted copy outside both guests and isolated restore")


def apply(action, state=STATE, *, approval=None, code=None):
    if not approval:
        approval = cli(action + "-plan", state=state)["plan_id"]
    return cli(action, "--approve-plan", approval, "--exclusive",
               *(["--restore-tested"] if action == "stage" else []), expected=code, state=state)


def check_copy(state):
    record = cli("status", state=state)
    folder = state / ("transfer-" + record["operation"])
    doc = read(folder / "data.age", 128 << 20)
    need(digest(doc) == record["archive_sha256"], "archive SHA")
    result = sp.run(["age", "-d", "-i", state.parent / ".outside-identity"], input=doc,
                    capture_output=True, check=True)
    package = decode(result.stdout)
    need(package["operation"] == record["operation"] and package["data"]["proof"] == package["proof"]
         and base64.b64decode(package["data"]["dump"]).startswith(b"PGDMP")
         and base64.b64decode(package["data"]["files"]["first"][1]) == b"file-first", "copy evidence")
    print("PASS encrypted transfer and verified file")


def first():
    initial = cli("stage-plan")
    need(initial["reason_code"] == "STAGE", "first move")
    apply("stage", approval="0" * 64, code="PLAN_CHANGED")
    web("prod", "read", "first", "200 1|file-first")
    web("edge", "write", "first", "CLOSED")
    database = "database-" + service("prod")
    guest("prod", f"""docker exec -d -u postgres {database} psql -U solo_app -d portable -c "SELECT pg_sleep(300)"
for i in $(seq 1 20); do
  count=$(docker exec -u postgres {database} psql -XAtq -d portable -c "select count(*) from pg_stat_activity where usename='solo_app' and state='active'")
  if test "$count" = 1; then exit 0; fi
  sleep 1
done; exit 1""")
    print("PASS connected client before the window")
    apply("stage", approval=initial["plan_id"], code="STAGED")
    no_writer("prod")
    no_writer("edge")
    for n in NODES:
        rows(n, ["first"])
    check_copy(STATE)
    apply("stage", code="NO_OP")


def back():
    apply("return", code="RETURNED")
    no_writer("edge")
    web("prod", "read", "first", "200 1|file-first")
    apply("return", code="NO_OP")
    cli("activate-plan", expected="DIRECTION_LOCKED")
    p.fixture("probe")


def fresh():
    initialize("edge", "next", "target")
    enroll("edge", "next")
    SECOND.parent.mkdir(mode=0o700)
    config(end="next", state=SECOND)
    for _ in range(80):
        row = guest("edge", "docker inspect -f '{{.State.Health.Status}}' database-" + service("edge", "next"),
                    check=False)
        if row.returncode == 0 and row.stdout.strip() == b"healthy":
            break
        time.sleep(2)
    no_writer("edge", "next")
    cli("stage-plan", state=SECOND, expected="STAGE")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"backup": protected_copy, "first": first, "back": back, "fresh": fresh}[step]()
