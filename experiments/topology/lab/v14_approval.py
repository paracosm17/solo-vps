"""Fourth transfer on the private pair. Fail a previously approved apply and a return."""
import argparse
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from v14_checks import no_writer, rows, service, web
from v14_pair import RUN, cli, config, enroll, initialize, need, p, wait_service
from v14_reverse import SLOT as SOURCE
from v14_run import apply, check_copy, protected_copy
from scripts import portable_controller as controller
from scripts.existing_common import Stop, lock

STATE = RUN / "approval" / "solo-migration"
TARGET = "unopened"
VALUES = ("first", "second", "third", "fourth")


def prepare():
    initialize("edge", TARGET, "target")
    enroll("edge", TARGET)
    STATE.parent.mkdir(mode=0o700)
    config(start=SOURCE, end=TARGET, state=STATE)
    wait_service("edge", service("edge", TARGET))
    no_writer("edge", TARGET)
    cli("stage-plan", state=STATE, expected="STAGE")
    protected_copy("prod", SOURCE, STATE, VALUES)


def stage():
    apply("stage", STATE, code="STAGED")
    check_copy(STATE)
    for node, slot in (("edge", TARGET), ("prod", SOURCE)):
        no_writer(node, slot)
        rows(node, VALUES, slot)


def injected(action, fault, refusal):
    plan = cli(action + "-plan", state=STATE)
    need(plan["changes"] == 1, "expected real change")
    args = argparse.Namespace(action=action, lab=True, exclusive=True, approve_plan=plan["plan_id"])
    remote = controller.REMOTE.replace("try:\n    out =", fault + "\ntry:\n    out =", 1)
    with tempfile.TemporaryDirectory(dir=p.HOME) as folder, lock(STATE) as fd, patch.object(controller, "REMOTE", remote):
        try:
            controller.workflow(controller.Session(args, STATE, fd, Path(folder)))
        except Stop as exc:
            need(str(exc) == refusal, "wrong rejection")
        else:
            raise RuntimeError("expected stop")
    return plan


def refused():
    plan = injected("activate", """
if req["action"] == "observe" and req["side"] == "target":
    def fail(path):
        raise OSError("directory sync error on apply")
    modules.portable_target.sync = fail
""", "GATE_NOT_DURABLE")
    now = cli("activate-plan", state=STATE)
    need(plan == now and now["phase"] == "STAGED", "decision changed")
    no_writer("prod", SOURCE)
    no_writer("edge", TARGET)
    print("PASS sync error during approved activate, same plan, both closed")


def interrupted():
    plan = injected("return", """
if req["action"] == "reopen" and req["side"] == "source":
    import os
    original = modules.portable_target.Host.change
    def fail(self, phase, *args):
        if phase == "RETURNED":
            os._exit(77)
        return original(self, phase, *args)
    modules.portable_target.Host.change = fail
""", "OUTCOME_UNKNOWN")
    state = cli("status", state=STATE)
    need(state["phase"] == "RETURNING" and state["operation"] == plan["operation"]
         and state["interrupted_access"] == dict(side="source", database_login=True,
                                                   application_owns_files=True), "return grants")
    web("prod", "write", "denied", "CLOSED", SOURCE)
    no_writer("edge", TARGET)
    apply("return", STATE, approval=plan["plan_id"], code="PLAN_CHANGED")
    cli("activate-plan", state=STATE, expected="DIRECTION_LOCKED")
    print("PASS interrupted return reports grants, old decision rejected")


def finish():
    apply("return", STATE, code="RETURNED")
    web("prod", "write", "fifth", "201 5|file-fifth", SOURCE)
    web("prod", "read", "fifth", "200 5|file-fifth", SOURCE)
    rows("prod", (*VALUES, "fifth"), SOURCE)
    rows("edge", VALUES, TARGET)
    no_writer("edge", TARGET)
    no_writer("edge", "next")
    no_writer("prod")
    apply("return", STATE, code="NO_OP")
    p.fixture("probe")
    print("PASS new record after resuming a return, three old services closed")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"prepare": prepare, "stage": stage, "refused": refused, "interrupted": interrupted, "finish": finish}[step]()
