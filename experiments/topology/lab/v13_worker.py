"""Disposable worker exercise. Run only in the private pair lab from NODES.md."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pair as p

need = p.lab.require


def state(node="edge"):
    return p.lab.owned(p.work(node)) / "solo-worker"


def init(alias="apps", *, node="edge", system=None):
    need((node, alias) in (("edge", "apps"), ("edge", "replacement"), ("extra", "future")), "alias")
    if system is not None:
        from scripts import worker_model
        need(system in worker_model.SYSTEMS, "unreviewed guest")
    p.pin(node)
    local, peer, cluster = (("192.168.246.1", "192.168.246.2", "green") if node == "extra"
                            else ("192.168.247.1", "192.168.247.2", "blue"))
    out = p.invoke(node, "ip -j route get " + peer, root=True).stdout
    route, = json.loads(out)
    need(route["prefsrc"] == local, "private link")
    parent = state(node).parent
    state(node).mkdir()
    for name in ("bootstrap", "admin"):
        shutil.copyfile(parent / name, state(node) / name)
    for name in ("human", "deployment"):
        p.lab.proof.generate_key(parent / name, "disposable-" + name)

    def pub(name):
        return " ".join((parent / (name + ".pub")).read_text().split()[:2])

    pin, = [line for line in (parent / "pins").read_text().splitlines() if not line.startswith("#")]
    spec = dict(schema="solo-vps.worker.v1", name=alias, role="worker", cluster=cluster,
                connect_host="127.0.0.1", connect_port=p.port(node),
                ip=local, peer=peer, interface=route["dev"], port=2222,
                admin_key=pub("admin"), human_key=pub("human"), panel_key=pub("deployment"),
                ssh_host_key=" ".join(pin.split()[1:3]))
    if system is not None:
        spec.update(schema=worker_model.PROFILE, system=system)
    (state(node) / "worker.json").write_text(json.dumps(spec))
    print("PASS dedicated profile")


def playbook():
    return os.environ.get("ANSIBLE_PLAYBOOK", str(p.HOME.parent / "tools/bin/ansible-playbook"))


def call(action, *args, code=0, node="edge"):
    env = dict(os.environ, ANSIBLE_PLAYBOOK=playbook())
    proc = subprocess.run([p.ROOT / "bin/solo-vps", "worker", action, "--state", state(node), "--lab", *args],
                          capture_output=True, env=env, timeout=2700)
    if not proc.stdout:
        (state(node).parent / "worker.error").write_bytes(proc.stderr)
        raise RuntimeError("no worker protocol")
    result = json.loads(proc.stdout)
    print(action, result["reason_code"], result.get("phase"), result.get("last_task", ""), flush=True)
    need(proc.returncode == result["exit_code"] == code, "unexpected worker status")
    return result


def approved(stage, approval, **kwargs):
    extra = {"prepare": (), "secure": ("--login-verified",), "retire": ("--drained",),
             "pause": ("--jobs-paused",), "unpause": ("--jobs-paused",)}
    return call(stage, "--approve-plan", approval, "--console", "--exclusive", *extra[stage], **kwargs)


def stage(name, *, node="edge"):
    outcome = {"prepare": "PREPARED", "secure": "READY", "pause": "PAUSED", "unpause": "READY", "retire": "RETIRED"}[name]
    plan = call(name + "-plan", node=node)
    if plan["changes"]:
        need(approved(name, "0" * 64, code=2, node=node)["reason_code"] == "PLAN_CHANGED", "plan binding")
    result = approved(name, plan["plan_id"], node=node)
    need(result["phase"] == outcome, "stage")
    before = witness(node)
    need(approved(name, plan["plan_id"], node=node)["reason_code"] == "NO_OP"
         and call(name + "-plan", node=node)["changes"] == 0 and before == witness(node), "receipt changed")
    if name == "prepare":
        human(node)
    else:
        p.login(node)
    need(call("status", node=node)["phase"] == outcome, "status")
    print("PASS", outcome, "repeat")


def witness(node="edge"):
    return p.invoke(node, """set -eu
f=/var/lib/solo-vps/operation-guard/reservation.json
sudo -n stat -c '%i %y' "$f"
sudo -n sha256sum "$f"
""").stdout


def human(node="edge"):
    w = state(node).parent
    result = subprocess.run(["ssh", "-T", "-F", "/dev/null", "-p", str(p.port(node)),
                             "-oStrictHostKeyChecking=yes", "-oUserKnownHostsFile=" + str(w / "pins"),
                             "-oGlobalKnownHostsFile=/dev/null", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                             "-oIdentityAgent=none", "-i", w / "human", "ops@127.0.0.1",
                             'test "$(id -un)" = ops && sudo -n true'], capture_output=True, timeout=20)
    need(result.returncode == 0, "independent login")
    print("PASS independent operator and sudo")


def reboot(node="edge", *, enroll=False):
    poll = "sudo -n systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id"
    if enroll:
        need(call("status", node=node)["phase"] == "READY", "unready before reboot")
        peer = {"edge": "192.168.247.1", "extra": "192.168.246.1"}[node]
        # Docker and the private listener can start in either order.
        poll = f"""set -efu
sudo -n systemctl is-active --quiet solo-worker-ssh.service
rows=$(ss -H -lnt sport = :2222)
set -- $rows
test "$#" -ge 4 && test "$4" = "{peer}:2222" || exit 1
""" + poll
    boot = p.invoke(node, "cat /proc/sys/kernel/random/boot_id").stdout
    need(len(boot.strip()) == 36, "missing boot witness")
    p.invoke(node, "sudo -n systemctl reboot", check=False)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline - 2:
        time.sleep(2)
        now = p.invoke(node, poll, check=False, timeout=max(1, min(20, deadline - time.monotonic())))
        if not now.returncode and len(now.stdout.strip()) == 36 and now.stdout != boot:
            need(time.monotonic() <= deadline, "late worker boot")
            human(node)
            p.login(node)
            result = call("status", node=node)
            need(not enroll or result["phase"] == "READY", "unready after reboot")
            return
    raise RuntimeError("worker reboot")


if __name__ == "__main__":
    for action in sys.argv[1:]:
        if action in ("prepare", "secure", "retire", "pause", "unpause"):
            stage(action)
        else:
            {"init": init, "new": lambda: init("replacement"), "reboot": reboot,
             "ready-reboot": lambda: reboot(enroll=True), "human": human, "status": lambda: call("status")}[action]()
