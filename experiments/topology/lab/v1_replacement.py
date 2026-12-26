"""Cold private spare with the actual primary guest paused via QMP."""
import json
import os
import sys
import time
from unittest.mock import patch

import pair as p
from scripts import operator_autopilot as auto
from scripts import operator_replacement as recovery
from v1_autopilot import command, sign, PROFILE
from v1_checks import bind, readback
from v1_pair import HOSTS, credentials, run

need = p.lab.require
PERMIT = p.HOME / "replacement.json"


def witness():
    return run("prod", """
sha256sum /var/lib/solo-vps/operation-guard/reservation.json /etc/solo-vps/origin.nft /opt/solo-lab/uploads/canary
nft -s list table inet solo_vps_mini | sha256sum
docker inspect --format '{{.Id}} {{.State.StartedAt}}' coolify solo-lab-db solo-lab-app
docker exec solo-lab-db psql -XAt -U postgres -d postgres -c 'select count(*) from lab_data'
""")


def exercise(interrupt):
    bind()
    with patch.object(p, "NODES", (*p.NODES, "probe")), patch.dict(HOSTS, probe="10.66.8.1"):
        spare = json.loads(PROFILE.read_bytes())["standby"]
        need(spare["ingress"] == credentials("probe"), "wrong spare")
        p.login("probe")
    primary = p.lab.owned(p.work("edge"))
    before = witness()
    args = ("--permit", PERMIT)
    if not PERMIT.exists():
        plan = command("replacement-plan")
        sign(plan["permit"], PERMIT)
        need(command("recover", *args, expected=2)["reason_code"] == "PRIMARY_HEALTHY", "active primary")
    start = time.monotonic()
    p.lab.monitor(primary, "stop")
    try:
        if interrupt:
            child = os.fork()
            if child == 0:
                def stop(step, phase):
                    if (step, phase) == (2, "before_receipt"):
                        os._exit(73)
                try:
                    recovery.execute(PROFILE, "recover", auto.Grant(PERMIT, auto.REPLACE), hook=stop)
                finally:
                    os._exit(74)
            need(os.waitpid(child, 0)[1] == 73 << 8, "interruption missed")
            time.sleep(1)
            need(command("replacement-status", expected=2)["completed"] == 2, "missing cursor")
        ready = command("recover", *args)
        need(ready["reason_code"] == "REPLACEMENT_READY" and ready["traffic"] == "UNCHANGED"
             and ready["old_ingress"] == "FENCING_UNPROVEN", "unsafe result")
        print("Time to private standby readiness, seconds", round(time.monotonic() - start, 2))
        need(command("recover", *args)["coverage"] == "REPEAT", "replay")
        need(command("replacement-status")["changes"] == 0, "receipt")
        p.fixture("probe")
        need(witness() == before, "origin changed")
    finally:
        p.lab.monitor(primary, "cont")
    readback()
    need(witness() == before, "primary return changed origin")
    print("PASS private readiness, unchanged single writer and primary return")


if __name__ == "__main__":
    need(sys.argv[1:] in (["interrupt"], ["cold"]), "choose mode")
    exercise(sys.argv[1:] == ["interrupt"])
