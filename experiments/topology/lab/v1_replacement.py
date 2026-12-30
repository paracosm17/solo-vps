"""Cold private spare with the actual primary guest paused via QMP."""
import hashlib
import json
import os
import subprocess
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


def spare_cmd(command):
    with patch.object(p, "NODES", (*p.NODES, "probe")):
        return run("probe", "cd /etc/solo-vps\n" + command)


def spare_transport():
    """Prove the standby path after boot, even when wg-quick reports active."""
    spec = json.loads(PROFILE.read_bytes())
    need(spec["standby"]["origin"] == "10.66.8.2" and spec["standby"]["interface"] == "wgspare",
         "wrong spare transport")
    response = run("probe", """
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
ip -j route get 192.168.249.1 | python3 -c 'import json,sys
route, = json.load(sys.stdin)
sys.exit(route.get("prefsrc") != "192.168.249.2" or "gateway" in route)'
test "$(ip -j route get 10.66.8.2 | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["dev"])')" = wgspare
curl -qfsS --noproxy '*' --retry 4 --retry-all-errors --max-time 7 \\
  --resolve app.solo.test:443:10.66.8.2 --cacert /etc/solo-vps/origin-ca.pem https://app.solo.test/canary
""")
    need(hashlib.sha256(response).hexdigest() == spec["marker"], "wrong origin response after boot")


def disposable_boot(*, snapshot):
    """Rehearse in a throwaway QEMU overlay before using the prepared disk."""
    with patch.object(p, "NODES", (*p.NODES, "probe")):
        work = p.lab.owned(p.work("probe"))
        if snapshot:
            run("probe", "test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
        run("probe", "systemd-run --quiet --on-active=1 /usr/bin/systemctl poweroff")
        for _ in range(120):
            time.sleep(2)
            if p.lab.stopped(work):
                break
        need(p.lab.stopped(work), "spare not stopped")
        real = p.lab.run

        def launch(cmd, *args, **kw):
            need(cmd == "qemu-system-x86_64" and kw["cwd"] == work, "unexpected VM")
            return real(cmd, "-snapshot", *args, **kw)

        with patch.object(p.lab, "run", launch if snapshot else real):
            p.launch("probe", routing=True)
        for _ in range(60):
            time.sleep(3)
            try:
                result = p.invoke("probe", "sudo -n systemctl is-active wg-quick@wgspare",
                                  timeout=12, check=False)
                if not result.returncode:
                    p.login("probe")
                    spare_transport()
                    print("PASS spare boot, private route and TLS marker",
                          "temporary overlay" if snapshot else "prepared disk")
                    return
            except (ValueError, subprocess.TimeoutExpired):
                pass
        raise RuntimeError("no standby return")


def exercise(interrupt):
    bind()
    with patch.object(p, "NODES", (*p.NODES, "probe")), patch.dict(HOSTS, probe="10.66.8.1"):
        spec = json.loads(PROFILE.read_bytes())
        spare = spec["standby"]
        need(spare["ingress"] == credentials("probe", spec["schema"]), "wrong spare")
        p.login("probe")
    primary = p.lab.owned(p.work("edge"))
    before = witness()
    permit = p.HOME / "rehearsal.json" if interrupt else PERMIT
    args = ("--permit", permit)
    plan = command("replacement-plan")
    test = permit.with_suffix(".healthy")
    sign(plan["permit"], test)
    need(command("recover", "--permit", test, expected=2)["reason_code"] == "PRIMARY_HEALTHY", "active primary")
    old = permit.with_suffix(".expired")
    sign(dict(plan["permit"], expires=int(time.time())+1), old)
    time.sleep(2)
    start = time.monotonic()
    p.lab.monitor(primary, "stop")
    try:
        need(command("recover", "--permit", old, expected=2)["reason_code"] == "PERMIT_EXPIRED", "expired")
        outage = command("replacement-plan")
        need(outage["plan_id"] == plan["plan_id"], "incident planning changed")
        sign(outage["permit"], permit)
        if interrupt:
            child = os.fork()
            if child == 0:
                def stop(step, phase):
                    if (step, phase) == (2, "before_receipt"):
                        os._exit(73)
                try:
                    recovery.execute(PROFILE, "recover", auto.Grant(permit, auto.REPLACE), hook=stop)
                finally:
                    os._exit(74)
            need(os.waitpid(child, 0)[1] == 73 << 8, "interruption missed")
            time.sleep(1)
            need(command("replacement-status", expected=2)["completed"] == 2, "missing cursor")
            need(command("recover", "--permit", test, expected=2)["reason_code"] == "PERMIT_MISMATCH",
                 "foreign operation")
            spare_cmd("cp second.pem renew.pem && mv renew.pem ingress.pem")
            need(command("recover", *args, expected=2)["reason_code"] == "PERMIT_MISMATCH",
                 "stale leaf was accepted")
            resumed = command("replacement-plan")
            need(resumed["permit"]["operation"] == outage["permit"]["operation"], "new operation")
            approved = p.HOME / "renewal.json"
            sign(resumed["permit"], approved)
            args = ("--permit", approved)
            need(command("recover", *args, expected=2)["reason_code"] == "CERT_NOT_LOADED",
                 "unloaded certificate")
            spare_cmd("haproxy -c -f ingress.cfg && systemctl reload solo-ingress")
            time.sleep(2)
            print("PASS standby renewal requires new approval and actual reload")
        ready = command("recover", *args)
        need(ready["reason_code"] == "REPLACEMENT_READY" and ready["traffic"] == "UNCHANGED"
             and ready["old_ingress"] == "FENCING_UNPROVEN", "unsafe result")
        need(ready["operation"] == outage["permit"]["operation"]
             and ready["changes"] == (1 if interrupt else 3), "wrong coverage")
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
    need(sys.argv[1:] in (["interrupt"], ["cold"], ["cold-only"]), "choose mode")
    if sys.argv[1:] == ["cold"]:
        disposable_boot(snapshot=True)
        exercise(True)
        disposable_boot(snapshot=False)
    exercise(sys.argv[1:] == ["interrupt"])
