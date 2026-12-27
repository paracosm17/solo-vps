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


def state():
    return p.lab.owned(p.work("edge")) / "solo-worker"


def init(alias="apps"):
    need(alias in ("apps", "replacement"), "alias")
    p.pin("edge")
    out = p.invoke("edge", "ip -j route get 192.168.247.2", root=True).stdout
    route, = json.loads(out)
    need(route["prefsrc"] == "192.168.247.1", "private link")
    parent = state().parent
    state().mkdir()
    for name in ("bootstrap", "admin"):
        shutil.copyfile(parent / name, state() / name)
    for name in ("human", "deployment"):
        p.lab.proof.generate_key(parent / name, "disposable-" + name)

    def pub(name):
        return " ".join((parent / (name + ".pub")).read_text().split()[:2])

    pin, = [line for line in (parent / "pins").read_text().splitlines() if not line.startswith("#")]
    spec = dict(schema="solo-vps.worker.v1", name=alias, role="worker", cluster="blue",
                connect_host="127.0.0.1", connect_port=p.port("edge"),
                ip="192.168.247.1", peer="192.168.247.2", interface=route["dev"], port=2222,
                admin_key=pub("admin"), human_key=pub("human"), panel_key=pub("deployment"),
                ssh_host_key=" ".join(pin.split()[1:3]))
    (state() / "worker.json").write_text(json.dumps(spec))
    print("PASS dedicated profile")


def call(action, *args, code=0):
    env = dict(os.environ, ANSIBLE_PLAYBOOK=str(p.HOME.parent / "tools/bin/ansible-playbook"))
    proc = subprocess.run([p.ROOT / "bin/solo-vps", "worker", action, "--state", state(), "--lab", *args],
                          capture_output=True, env=env, timeout=2700)
    if not proc.stdout:
        (state().parent / "worker.error").write_bytes(proc.stderr)
        raise RuntimeError("no worker protocol")
    result = json.loads(proc.stdout)
    print(action, result["reason_code"], result.get("phase"), result.get("last_task", ""), flush=True)
    need(proc.returncode == result["exit_code"] == code, "unexpected worker status")
    return result


def approved(stage, approval, **kwargs):
    extra = {"prepare": (), "secure": ("--login-verified",), "retire": ("--drained",),
             "pause": ("--jobs-paused",), "unpause": ("--jobs-paused",)}
    return call(stage, "--approve-plan", approval, "--console", "--exclusive", *extra[stage], **kwargs)


def stage(name):
    outcome = {"prepare": "PREPARED", "secure": "READY", "pause": "PAUSED", "unpause": "READY", "retire": "RETIRED"}[name]
    plan = call(name + "-plan")
    if plan["changes"]:
        need(approved(name, "0" * 64, code=2)["reason_code"] == "PLAN_CHANGED", "plan binding")
    result = approved(name, plan["plan_id"])
    need(result["phase"] == outcome, "stage")
    before = witness()
    need(approved(name, plan["plan_id"])["reason_code"] == "NO_OP"
         and call(name + "-plan")["changes"] == 0 and before == witness(), "receipt changed")
    if name == "prepare":
        human()
    else:
        p.login("edge")
    need(call("status")["phase"] == outcome, "status")
    print("PASS", outcome, "repeat")


def witness():
    return p.invoke("edge", """set -eu
f=/var/lib/solo-vps/operation-guard/reservation.json
sudo -n stat -c '%i %y' "$f"
sudo -n sha256sum "$f"
""").stdout


def human():
    w = state().parent
    result = subprocess.run(["ssh", "-T", "-F", "/dev/null", "-p", str(p.port("edge")),
                             "-oStrictHostKeyChecking=yes", "-oUserKnownHostsFile=" + str(w / "pins"),
                             "-oGlobalKnownHostsFile=/dev/null", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                             "-oIdentityAgent=none", "-i", w / "human", "ops@127.0.0.1",
                             'test "$(id -un)" = ops && sudo -n true'], capture_output=True, timeout=20)
    need(result.returncode == 0, "independent login")
    print("PASS independent operator and sudo")


def reboot():
    boot = p.invoke("edge", "cat /proc/sys/kernel/random/boot_id").stdout
    p.invoke("edge", "sudo -n systemctl reboot", check=False)
    for _ in range(90):
        time.sleep(2)
        now = p.invoke("edge", "sudo -n systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                       check=False)
        if not now.returncode and now.stdout and now.stdout != boot:
            human()
            p.login("edge")
            call("status")
            return
    raise RuntimeError("worker reboot")


if __name__ == "__main__":
    for action in sys.argv[1:]:
        if action in ("prepare", "secure", "retire", "pause", "unpause"):
            stage(action)
        else:
            {"init": init, "new": lambda: init("replacement"), "reboot": reboot, "human": human, "status": lambda: call("status")}[action]()
