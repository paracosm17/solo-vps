"""Move back into a new service, with remote process death inside OPENING."""
import argparse
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from v14_pair import RUN, cli, config, enroll, guest, initialize, need, p, physical
from v14_checks import no_writer, rows, service, web
from v14_run import SECOND, apply, check_copy, protected_copy
from scripts import portable_controller as ctl
from scripts.existing_common import Stop, lock

BACK = RUN / "reverse" / "solo-migration"
SLOT = "returning"


def unhealthy():
    """A new commit exists. A failed HTTP probe must not suggest rollback."""
    need(cli("status", state=SECOND)["phase"] == "PRIVATE_READY", "setup")
    sql = "docker exec -i -u postgres database-" + service("edge", "next") + " psql -Xqv ON_ERROR_STOP=1 -d portable"
    try:
        guest("edge", sql, b"ALTER ROLE solo_app PASSWORD NULL;\n")
        state = cli("status", state=SECOND, expected="APPLICATION_HEALTH")
        need(state["phase"] == "UNVERIFIED" and state["direction"] == "FORWARD_ONLY"
             and state["receipts"] == {"source": "RELEASED", "target": "ACTIVE"}
             and not state["return_authorized"] and state["exit_code"] == 2, "unsafe diagnostics")
    finally:
        guest("edge", sql, b"\\getenv secret APP_PASSWORD\nALTER ROLE solo_app PASSWORD :'secret';\n")
    cli("status", state=SECOND, expected="PRIVATE_READY")
    rows("edge", ("first", "second"), "next")
    print("PASS health failure after target write, receipts only, no reopening")


def fresh():
    initialize("prod", SLOT, "target")
    enroll("prod", SLOT)
    BACK.parent.mkdir(mode=0o700)
    config(left="edge", right="prod", start="next", end=SLOT, state=BACK)
    for _ in range(120):
        probe = guest("prod", "docker inspect -f '{{.State.Health.Status}}' database-" + service("prod", SLOT),
                      check=False)
        if probe.returncode == 0 and probe.stdout.strip() == b"healthy":
            break
        time.sleep(1)
    no_writer("prod", SLOT)
    cli("stage-plan", state=BACK, expected="STAGE")
    protected_copy("edge", "next", BACK, ("first", "second"))


def stage():
    apply("stage", BACK, code="STAGED")
    check_copy(BACK)
    for node, slot in (("edge", "next"), ("prod", SLOT)):
        no_writer(node, slot)
        rows(node, ("first", "second"), slot)


def interrupted(injection):
    # The only injection is an exit of the remote Python process. The real
    # handler takes its normal locks and performs each preceding operation.
    approval = cli("activate-plan", state=BACK)["plan_id"]
    args = argparse.Namespace(lab=True, action="activate", approve_plan=approval, exclusive=True)
    hook = 'if req["action"] == "start" and req["side"] == "target":\n' + injection
    remote = ctl.REMOTE.replace("try:\n    out =", hook + "\ntry:\n    out =", 1)
    with tempfile.TemporaryDirectory(dir=p.HOME) as temp, lock(BACK) as fd, patch.object(ctl, "REMOTE", remote):
        try:
            ctl.workflow(ctl.Session(args, BACK, fd, Path(temp)))
        except Stop as exc:
            need(str(exc) == "OUTCOME_UNKNOWN", "remote outcome")
        else:
            raise RuntimeError("expected interruption")
    status = cli("status", state=BACK)
    need(status["phase"] == "OPENING" and status["direction"] == "FORWARD_ONLY", "lost decision")
    web("prod", "write", "denied", "CLOSED", SLOT)
    no_writer("edge", "next")
    rows("prod", ("first", "second"), SLOT)
    return status["interrupted_access"]


def granted():
    grants = interrupted("""    import os
    publish = modules.portable_target.Host.change
    def abort(self, phase, *args):
        if phase == "ACTIVE":
            os._exit(77)
        return publish(self, phase, *args)
    modules.portable_target.Host.change = abort""")
    need(grants == dict(side="target", database_login=True, application_owns_files=True), "missing grant evidence")
    query = "SELECT rolcanlogin FROM pg_roles WHERE rolname='solo_app'"
    perms = guest("prod", 'docker exec -u postgres database-' + service("prod", SLOT) +
                  ' psql -XAtq -d portable -c "' + query + '"\nstat -c "%u %a" /srv/solo-portable/' + physical(SLOT) + '/files/data')
    need(perms.stdout.splitlines() == [b"t", b"10001 700"], "did not reach permission change")
    print("PASS handler died after granting access, LOGIN and UID present but foreground gate closed")
    web_name = "web-" + service("prod", SLOT)
    guest("prod", "docker pause " + web_name)
    try:
        state = cli("status", state=BACK, expected="IMAGE_OR_RUNTIME")
        need(state["phase"] == "UNVERIFIED" and state["direction"] == "FORWARD_ONLY"
             and state["receipts"] == {"source": "RELEASED", "target": "OPENING"}
             and state["interrupted_access"] == "UNKNOWN" and not state["return_authorized"],
             "unknown access after combined failure")
    finally:
        guest("prod", "docker unpause " + web_name)
    need(cli("status", state=BACK)["interrupted_access"] == grants, "lost interrupted permissions")
    print("PASS unobservable web during OPENING, rights unknown, same grant evidence on resumption")


def reclosed():
    grants = interrupted("""    import os
    modules.portable_database.Database.open = lambda self: os._exit(78)""")
    need(grants == dict(side="target", database_login=False, application_owns_files=False), "missing fence evidence")
    no_writer("prod", SLOT)
    print("PASS handler died on retry after re-fencing and before login")


def finish():
    apply("activate", BACK, code="PRIVATE_READY")
    web("prod", "read", "second", "200 2|file-second", SLOT)
    web("prod", "write", "third", "201 3|file-third", SLOT)
    rows("prod", ("first", "second", "third"), SLOT)
    no_writer("edge", "next")
    no_writer("prod")
    apply("activate", BACK, code="NO_OP")
    cli("return-plan", state=BACK, expected="DIRECTION_LOCKED")
    p.fixture("probe")


def after_boot():
    from v14_fault import reboot_guests
    before = cli("status", state=BACK, expected="PRIVATE_READY")
    reboot_guests(SLOT)
    after = cli("status", state=BACK, expected="PRIVATE_READY")
    need(after["operation"] == before["operation"], "operation changed")
    web("prod", "write", "fourth", "201 4|file-fourth", SLOT)
    web("prod", "read", "fourth", "200 4|file-fourth", SLOT)
    rows("prod", ("first", "second", "third", "fourth"), SLOT)
    no_writer("edge", "next")
    no_writer("prod")
    apply("activate", BACK, code="NO_OP")
    p.fixture("probe")
    print("PASS new private transaction after reboot, two old writers denied")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"unhealthy": unhealthy, "fresh": fresh, "stage": stage, "granted": granted,
         "reclosed": reclosed, "finish": finish, "after-boot": after_boot}[step]()
