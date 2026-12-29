"""Interrupt only our handler on a serial-pinned disposable host. Never repeat a panel write."""
import sys
import tempfile
import time
from pathlib import Path

import pair as p
from v21_charts import KIT, PROGRAM, SITE, check, cli, command, empty


def fail(before):
    plan = cli("prod", "plan", expected="CREATE_VIEWER")
    call = f"""import os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, {PROGRAM!r})
from scripts import chart_service as model, operator_charts as controller
expected = {p.token("prod")!r}
assert Path('/root/.solo-vps-disposable-clean-target').read_text().strip() == expected
original = model.invoke
def cut(panel, profile, mode, pin=None):
    if mode == 'create' and {before!r}:
        os._exit(73)
    result = original(panel, profile, mode, pin)
    if mode == 'create':
        os._exit(74)
    return result
model.invoke = cut
controller.execute(SimpleNamespace(role='viewer', state=Path({KIT!r}), action='apply', exclusive=True,
                                   approve_plan={plan['plan_id']!r}))
"""
    r = command("prod", "/usr/bin/python3 -IB -", call.encode(), success=False)
    check(r.returncode == (73 if before else 74) and not r.stdout, "unexpected interruption")
    cli("prod", "status", expected="INSPECT_DISPATCH")
    return plan["plan_id"]


def hold():
    """Before pair. The first owner bundle stays in the controller and is discarded."""
    from scripts import operator_charts
    with tempfile.TemporaryDirectory(dir=p.HOME) as temp:
        folder = Path(temp) / "solo-charts"
        folder.mkdir(mode=0o700)
        operator_charts.init(folder, "edge", SITE)
        payload = (folder / "viewer.json").read_bytes()
        command("prod", f"mkdir -m 0700 {KIT}; set -C; cat > {KIT}/viewer.json", payload)
        obsolete = fail(True)
        pending = cli("prod", "plan", expected="HOLD_UNUSED_SLOT")
        check(not pending["deploy"] and pending["plan_id"] != obsolete, "unsafe restart")
        cli("prod", "apply", "--exclusive", "--approve-plan", obsolete, expected="PLAN_CHANGED")
        args = ("--exclusive", "--approve-plan", pending["plan_id"])
        cli("prod", "apply", *args, expected="CONFIRM_ABSENCE")
        empty()
        command("prod", """content=$(ls -A /opt/solo-vps-charts/edge/state)
test -z "$content"
names=$(docker ps -a --format '{{.Names}}')
if grep -q '^solo-charts-edge-' <<< "$names"; then exit 2; fi
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /opt/solo-vps-charts/edge/receipt/created""")
        done = cli("prod", "apply", *args, "--confirm-absent", expected="SLOT_HELD")
        check(not done["deploy"], "unexpected deploy")
        cli("prod", "plan", expected="REPLACE_HELD_PAIR")
        command("prod", f"""cmp -s - {KIT}/viewer.json
test ! -e /opt/solo-vps-charts/edge
test -f /opt/solo-vps-chart-holds/*/receipt/intent
mv -T -n {KIT} /root/held-lab-kit
test ! -e {KIT}""", payload)
        print("PASS unused intent held, explicit confirmation, old kit refused")


def instance():
    result = command("prod", """name=$(docker ps -a --filter name=solo-charts-edge- --format '{{.Names}}')
test "$name" != ""
docker inspect --type=container --format '{{.Id}} {{.State.StartedAt}} {{.RestartCount}} {{.State.Health.Status}}' "$name" """,
                     success=False)
    if not result.returncode and result.stdout.endswith(b" 0 healthy\n") and len(result.stdout.splitlines()) == 1:
        return result.stdout
    return None


def lost():
    """After pair, in place of the successful create path tested separately."""
    obsolete = fail(False)
    end = time.monotonic() + 260
    while not (before := instance()):
        check(time.monotonic() < end, "check service before reconciliation")
        time.sleep(4)
    pending = cli("prod", "plan", expected="RECORD_VIEWER")
    check(not pending["deploy"] and pending["plan_id"] != obsolete, "create replay")
    cli("prod", "apply", "--exclusive", "--approve-plan", obsolete, expected="PLAN_CHANGED")
    command("prod", "test ! -e /opt/solo-vps-charts/edge/receipt/created")
    done = cli("prod", "apply", "--exclusive", "--approve-plan", pending["plan_id"], expected="VIEWER_RECORDED")
    check(done["changes"] == 1 and not done["deploy"], "missing receipt")
    check(cli("prod", "plan", expected="NO_OP")["changes"] == 0 and instance() == before, "changed service")
    print("PASS lost panel reply, same instance, recovered receipt and repeat")


def published(revision):
    import copy_data
    import v15_source as selector
    import v17_agent
    import v21_client
    import archive_source
    archive_source.released(v21_client.RELEASE, revision)
    v17_agent.real_guest()
    command("prod", 'test "$(git -C /root/solo-vps rev-parse HEAD)" = ' + revision)
    command("prod", """for path in /etc/sudoers.d/solo-agent-lab /var/lib/solo-vps-agent/permission.json \\
/var/lib/solo-vps/operation-guard/{reservation,stable-job,ansible-writer}.json; do
 test ! -e "$path" && test ! -L "$path" || exit 1
done""")
    check(not copy_data.ARCHIVE.exists() and not copy_data.PRIVATE.exists(), "fresh lab copy required")
    copy_data.backup()
    selector.RELEASE = {v21_client.PREVIOUS: v21_client.BASE, v21_client.RELEASE: revision}
    selector.stage()
    selector.exercise(executor=v21_client.RELEASE, check_guidance=True)
    p.fixture("probe", "heartbeat")
    print("PASS verified published selector 2.0 to 2.1 and back", revision)


if __name__ == "__main__":
    check(not sys.flags.optimize, "assertions required")
    if len(sys.argv) == 3 and sys.argv[1] == "published":
        published(sys.argv[2])
    else:
        check(len(sys.argv) == 2, "one test required")
        {"hold": hold, "lost": lost}[sys.argv[1]]()
