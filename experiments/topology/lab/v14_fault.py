"""Drop the response after a real host transition and require a fresh decision."""
import argparse
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time
from unittest.mock import patch

from v14_checks import no_writer, outbound, rows, service, web
from v14_pair import NODES, cli, guest, need, p, physical
from v14_run import SECOND as STATE, apply, check_copy
from scripts import portable_controller as controller
from scripts.existing_common import Stop, lock, workspace


def crash(args, temp, point):
    with lock(workspace(STATE, "solo-migration")) as fd:
        session = controller.Session(args, STATE, fd, temp)
        call = session.call

        def interrupt(side, action, **params):
            result = call(side, action, **params)
            if action == point:
                os._exit(77)
            return result

        session.call = interrupt
        controller.workflow(session)


def lost(action, point, expected):
    original = cli(action + "-plan", state=STATE)
    with tempfile.TemporaryDirectory(dir=p.HOME) as temp:
        r = sp.run([sys.executable, "-Bu", __file__, "crash", action, original["plan_id"], temp, point],
                   timeout=1200, capture_output=True)
    need(r.returncode == 77, "no real transition at " + point)
    state = cli("status", state=STATE)
    need(state["operation"] == original["operation"] and state["phase"] == expected, "wrong cursor")
    apply(action, STATE, approval=original["plan_id"], code="PLAN_CHANGED")
    print("PASS dropped", point, "reply, durable", expected, "and stale approval refused")


def publication_crash():
    """On the target, exit after replacing STAGED and before the slot fsync."""
    approval = cli("stage-plan", state=STATE)["plan_id"]
    args = argparse.Namespace(lab=True, action="stage", approve_plan=approval, exclusive=True, restore_tested=True)
    hook = """
if req["action"] == "restore" and req["side"] == "target":
    import os
    replace = os.replace
    def interrupt(before, after, *args, **kwargs):
        replace(before, after, *args, **kwargs)
        if str(after).endswith("/gate/state.json"):
            os._exit(77)
    os.replace = interrupt
"""
    fail_sync = """
if req["action"] == "observe" and req["side"] == "target":
    def fail(path):
        raise OSError("synthetic directory sync error")
    modules.portable_target.sync = fail
"""
    for injection, reason in ((hook, "OUTCOME_UNKNOWN"), (fail_sync, "GATE_NOT_DURABLE")):
        remote = controller.REMOTE.replace("try:\n    out =", injection + "\ntry:\n    out =", 1)
        with tempfile.TemporaryDirectory(dir=p.HOME) as temp, lock(STATE) as fd, \
                patch.object(controller, "REMOTE", remote):
            try:
                controller.workflow(controller.Session(args, STATE, fd, Path(temp)))
            except Stop as exc:
                need(str(exc) == reason, "unexpected publication fault")
            else:
                raise RuntimeError("fault not reached")
        args.action = "activate-plan"
    state = cli("status", state=STATE, expected="STAGED")
    need(state["direction"] == "NOT_RELEASED", "peer advanced after failed sync")
    print("PASS handler exit between rename and fsync, failed durability refused, staged proof recovered")


def before():
    with lock(STATE):
        cli("stage-plan", state=STATE, expected="OPERATION_ACTIVE")
    lost("stage", "reserve", "RESERVED")
    web("prod", "read", "first", "200 1|file-first")
    no_writer("edge", "next")
    lost("stage", "close", "CLOSING")
    lost("stage", "freeze", "COPYING")
    no_writer("prod")
    no_writer("edge", "next")
    publication_crash()
    apply("stage", STATE, code="NO_OP")
    no_writer("prod")
    no_writer("edge", "next")
    rows("edge", ["first"], "next")
    check_copy(STATE)


def reboot_guests(panel_slot="notes"):
    for node in NODES:
        guest(node, "systemctl is-enabled --quiet portable-lab.service")
        old = guest(node, "cat /proc/sys/kernel/random/boot_id").stdout
        guest(node, "systemctl reboot", check=False)
        for _ in range(120):
            time.sleep(2)
            now = guest(node, "systemctl is-active --quiet docker; cat /proc/sys/kernel/random/boot_id", check=False)
            if not now.returncode and now.stdout.strip() and old != now.stdout:
                break
        else:
            raise RuntimeError("guest not up")
        p.login(node)
        guest(node, "systemctl is-active --quiet portable-lab.service; nft list table inet portable_lab >/dev/null")
        for _ in range(120):
            ref = service(node, panel_slot if node == "prod" else "next")
            health = guest(node, "docker inspect -f '{{.State.Health.Status}}' database-" + ref, check=False)
            if health.stdout.strip() == b"healthy":
                break
            time.sleep(2)
        else:
            raise RuntimeError("no database after restart")
    outbound()


def reboot():
    before = cli("status", state=STATE)
    reboot_guests()
    after = cli("status", state=STATE)
    need(before["operation"] == after["operation"] and before["phase"] == after["phase"], "restart cursor")
    no_writer("prod")
    if after["phase"] == "STAGED":
        no_writer("edge", "next")
    else:
        need(after["phase"] == "PRIVATE_READY", "restart state")
        rows("edge", ["first", "second"], "next")
        web("edge", "read", "second", "200 2|file-second", "next")
    p.fixture("probe")
    print("PASS guest reboot and private state", after["phase"])


def released():
    lost("activate", "release", "RELEASED")
    status = cli("status", state=STATE)
    archive = STATE / ("transfer-" + status["operation"])
    preserved = STATE.parent / "first-encryption"
    need(not preserved.exists(), "second attempt")
    archive.rename(preserved)
    status = cli("status", state=STATE, expected="ARCHIVE_REQUIRED")
    need(status["phase"] == "RELEASED" and status["direction"] == "FORWARD_ONLY", "lost history")
    cli("return-plan", state=STATE, expected="DIRECTION_LOCKED")
    no_writer("prod")
    no_writer("edge", "next")
    apply("archive", STATE, code="ARCHIVED")
    check_copy(STATE)
    lost("activate", "accept", "OPENING")


def password():
    ref = service("edge", "next")
    # This exercise only touches a synthetic role on the isolated replacement.
    need(cli("status", state=STATE)["phase"] == "OPENING", "wrong phase")
    sql = "docker exec -i -u postgres database-" + ref + " psql -Xqv ON_ERROR_STOP=1 -d portable"
    try:
        guest("edge", sql, b"ALTER ROLE solo_app PASSWORD NULL;\n")
        apply("activate", STATE, code="APPLICATION_DATABASE")
        no_writer("prod")
        web("edge", "write", "denied", "CLOSED", "next")
        file_mode = guest("edge", "stat -c '%u %a' /srv/solo-portable/" + physical("next") + "/files/data").stdout
        login = guest("edge", sql + " -Atc \"select rolcanlogin from pg_roles where rolname='solo_app'\"").stdout
        need(login.strip() == b"f" and file_mode.strip() == b"0 700", "role and file fence")
        rows("edge", ["first"], "next")
    finally:
        guest("edge", sql, b"\\getenv secret APP_PASSWORD\nALTER ROLE solo_app PASSWORD :'secret';\n")
    no_writer("edge", "next")
    print("PASS wrong role password prevented handoff and both gates stayed closed")


def finish():
    lost("activate", "start", "PRIVATE_READY")
    web("edge", "read", "first", "200 1|file-first", "next")
    web("edge", "write", "second", "201 2|file-second", "next")
    web("edge", "read", "second", "200 2|file-second", "next")
    rows("edge", ["first", "second"], "next")
    no_writer("prod")
    rows("prod", ["first"])
    cli("return-plan", state=STATE, expected="DIRECTION_LOCKED")
    apply("activate", STATE, code="NO_OP")
    p.fixture("probe")


if __name__ == "__main__":
    if sys.argv[1] == "crash":
        _, _, action, plan, temp, point = sys.argv
        crash(argparse.Namespace(action=action, approve_plan=plan, lab=True, exclusive=True, restore_tested=True),
              Path(temp), point)
        raise RuntimeError("no crash")
    for step in sys.argv[1:]:
        {"before": before, "reboot": reboot, "release": released, "password": password, "finish": finish}[step]()
