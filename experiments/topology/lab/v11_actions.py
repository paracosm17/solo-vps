"""Local evidence is simulated. All reader observations here use real guest SSH."""
import copy
import json
import shlex
import sys
from pathlib import Path

import pair as p
from scripts.operator_fleet import example
from v11_control import cli, guest, head, need, witnesses, BUNDLE
from scripts.existing_common import encode


def lifecycle():
    before = witnesses()
    home = Path(guest("pwd").decode().strip())
    need(home == Path("/home/ops"), "guest account")
    root = Path(guest("mktemp -d ~/run11.XXXXXXXX").decode().strip())
    state = root/"solo-observer"
    source = root/"inputs"
    export = root/"solo-exports"
    guest(f"mkdir {state} {source} {export}")
    packet = example()
    identity = cli("reader", "identity")
    packet["inventory"]["versions"].update(proxy="3.7.16", sentinel="1.1.5")
    for name, item in packet.items():
        item.update(pair=identity["pair"])
        guest(f"cat > {source}/{name}.json", encode(item))
    summary = export/"current.json"
    planned = cli("fleet", "export", "--inputs", source, "--out", summary)
    need(planned["source"] == "SIMULATED", "lab")
    evidence = ["--summary", summary, "--state", state]
    approved = ["--approve-plan", planned["plan_id"]]
    need(cli("fleet", "accept", *evidence, *approved)["changes"] == 1, "first")
    need(cli("fleet", "accept", *evidence, *approved)["changes"] == 0, "repeat")
    args = [*evidence, "--commit", head(), "--lab"]
    stale = copy.deepcopy(json.loads(guest(f"cat {summary}")))
    stale["inventory"]["observed"] -= 901
    guest(f"cat > {export}/old.json", encode(stale))
    need(cli("reader", "plan", "--summary", export/"old.json", *args[2:], expected=2)
         ["reason_code"] == "CHECK_EVIDENCE", "stale")
    cli("reader", "plan", *evidence, "--commit", "0"*40, "--lab", expected=2)
    need(cli("reader", "plan", *args[:-1], expected=2)["reason_code"] == "CHECK_EVIDENCE", "real owner only")
    plan = cli("reader", "plan", *args)
    select = ["--approve-plan", plan["plan_id"]]
    need(cli("reader", "select", *args, *select)["changes"] == 1, "select")
    need(cli("reader", "status", *args)["selected"] == head(), "selection not effective")
    need(cli("reader", "select", *args, *select)["changes"] == 0, "repeat")
    need(cli("fleet", "forget-plan", "--state", state, expected=2)["reason_code"] == "READER_SELECTED", "dependency")
    # Contention on the actual reservation, without forging an operation record.
    guest("""sudo -n systemd-run --quiet --collect --unit=lab-reader-lease /usr/bin/flock -x \
/var/lib/solo-vps/operation-guard/.reservation.json.lock /bin/sleep 90
sleep 2
sudo -n systemctl is-active --quiet lab-reader-lease""")
    try:
        cli("reader", "status", *args, expected=2)
    finally:
        guest("sudo -n systemctl stop lab-reader-lease")
    token = cli("reader", "rollback-plan", "--state", state)["plan_id"]
    cli("reader", "rollback", "--state", state, *select, expected=2)
    cli("reader", "rollback", "--state", state, "--approve-plan", token)
    need(cli("reader", "status", *args)["reason_code"] == "LEGACY_OK", "rollback")
    token = cli("fleet", "forget-plan", "--state", state)["plan_id"]
    cli("fleet", "forget", "--state", state, "--approve-plan", token)
    need(witnesses() == before, "registration, guard or containers changed")
    print("PASS observer, live reader, contention, rollback, immutable witnesses")


def guides(node):
    edge = node == "edge"
    role = "edge" if edge else "origin"
    folder = "/root/lab-" + head()
    if edge:
        p.invoke(node, f"""set -eu
umask 077
export DEBIAN_FRONTEND=noninteractive
apt-get -y --no-install-recommends install git python3-yaml
test -d /home/ops || useradd -m -s /bin/bash ops
cat > {folder}.bundle
git init -q {folder}
git -C {folder} fetch -q {folder}.bundle HEAD
git -C {folder} checkout -q --detach FETCH_HEAD
test "$(git -C {folder} rev-parse HEAD)" = {head()}""", BUNDLE.read_bytes(), root=True)

    def host(cmd):
        return p.invoke(node, cmd if edge else "sudo -n bash -ec "+shlex.quote(cmd), root=edge).stdout

    def guide(action, plan=None, fail=False):
        cmd = [folder+"/bin/solo-vps", "fleet", "guide-"+action, "--role", role, "--admin", "ops"]
        if plan:
            cmd += ["--approve-plan", plan]
        raw = host(shlex.join(cmd) + (" || test $? = 2" if fail else ""))
        result = json.loads(raw)
        need(result["request_ok"] != fail, "unexpected guide outcome")
        return result

    def apply(action):
        token = guide("plan" if action == "publish" else action+"-plan")["plan_id"]
        return guide(action, token)

    home = "/home/ops/AGENTS.md"
    host(f"test ! -e {home} && test ! -e /root/AGENTS.md && test ! -e /etc/solo-vps")
    plan = guide("plan")
    need(plan["pointers"] == {"root": "MISSING", "admin": "MISSING"}, "missing pointers")
    host(f"set -C; echo preserve > {home}; chown ops:ops {home}")
    need("POINTER_CONFLICT" in guide("plan")["warnings"], "pointer")
    guide("publish", plan["plan_id"], fail=True)
    host(f'test "$(cat {home})" = preserve && unlink {home}')
    token = plan["plan_id"]
    guide("publish", token)
    need(guide("publish", token)["reason_code"] == "NO_OP", "repeat")
    noop = guide("plan")["plan_id"]
    host("echo foreign >> /etc/solo-vps/INFRA.md")
    guide("remove-plan", fail=True)
    host("sed -i '$d' /etc/solo-vps/INFRA.md")
    apply("remove")
    guide("publish", noop, fail=True)
    apply("publish")
    apply("link")
    need(guide("link-plan")["changes"] == 0, "pointer repeat")
    need("POINTER_WILL_DANGLE" in guide("remove-plan")["warnings"], "dangling")
    need(json.loads(host(folder+"/bin/solo-vps inspect --json"))["role"] == "external-"+role, "role")
    host("runuser -u nobody -- cat /etc/solo-vps/AGENTS.md /etc/solo-vps/INFRA.md >/dev/null")
    print("PASS", role, "guide, pointers, collision, change detection, rollback, unprivileged read")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        if step == "reader":
            lifecycle()
        else:
            need(step in ("edge", "prod"), "pair only")
            guides(step)
