"""Read-only acceptance plus explicit reboot / interruption modes for a QMP-owned pair."""
import json
import os
import subprocess as sp
import sys
import time

import pair as p
from scripts import operator_mini as mini
from scripts.mini_model import need

PROFILE = p.HOME / "profile.json"
CLI = p.ROOT / "bin/solo-vps"


def bind():
    from v1_pair import credentials

    data = json.loads(PROFILE.read_bytes())
    for node in p.NODES:
        role = "prod" if node == "prod" else "ingress"
        need(data[role] == credentials(node), "unexpected profile")
        p.login(node)


def command(action, *args, expected=0):
    r = sp.run([CLI, "mini", action, "--profile", PROFILE, *args],
               timeout=160, capture_output=True)
    report = json.loads(r.stdout)
    print(action, r.returncode, report["reason_code"], report.get("completed"), report.get("changes"))
    need(r.returncode == report["exit_code"] == expected, "wrong outcome")
    return report


def readback():
    bind()
    def evidence():
        return [p.invoke(node, "sudo -n stat -c '%i:%Y:%Z' /var/lib/solo-vps/operation-guard/reservation.json "
                              "/etc/solo-vps/AGENTS.md /etc/solo-vps/INFRA.md; sudo -n sha256sum "
                              "/var/lib/solo-vps/operation-guard/reservation.json").stdout for node in p.NODES]

    for node in p.NODES:
        code = (p.ROOT / "scripts/agent_guide.py").read_text().split('if __name__ == "__main__":')[0]
        result = json.loads(p.invoke(node, "/usr/bin/python3 -IB -",
                            (code + "\nprint(json.dumps(inspect()))\n").encode()).stdout)
        need(result["role"] == ("prod" if node == "prod" else "ingress"), "role mismatch")
        p.invoke(node, "test -r $HOME/AGENTS.md && sudo -n test -r /root/AGENTS.md")
    print("PASS home discovery, guide and role without sudo")
    before = evidence()
    need(command("status")["completed"] == 8, "incomplete")
    plan = command("plan")
    need(plan["changes"] == 0 and command("apply", "--approve-plan", plan["plan_id"])["reason_code"] == "NO_OP",
         "repeat changed")
    need(before == evidence(), "witness changed")
    p.fixture("probe")
    old = p.invoke("prod", "sudo -n /root/solo-vps/bin/solo-vps update --channel stable --plan --json", check=False)
    need(old.returncode == 2 and json.loads(old.stdout)["reason_code"] == "REVIEW_INSTALLATION", "legacy")
    print("PASS data, panel, legacy Stable refusal, repeat with unchanged registration")


def reboot():
    bind()
    test = "cat /proc/sys/kernel/random/boot_id"
    prior = {node: p.invoke(node, test).stdout for node in p.NODES}
    for node in p.NODES:
        p.invoke(node, "sudo -n systemd-run --quiet --on-active=2 /usr/bin/systemctl reboot")
    for node in p.NODES:
        deadline = time.monotonic() + 390
        while time.monotonic() < deadline:
            time.sleep(3)
            try:
                result = p.invoke(node, test, check=False, timeout=10)
                if result.returncode == 0 and result.stdout.strip() and result.stdout != prior[node]:
                    print("PASS new boot", node)
                    break
            except (ValueError, sp.TimeoutExpired):
                continue
        else:
            raise RuntimeError("no reboot")
    for _ in range(40):
        if p.invoke("prod", 'test "$(sudo -n docker inspect --format "{{.State.Health.Status}}" coolify)" = healthy',
                    check=False).returncode == 0:
            break
        time.sleep(3)
    readback()


def interrupt():
    bind()
    plan = command("plan")
    need(plan["completed"] == 0, "fresh pair required")
    need(command("apply", "--approve-plan", "0"*64, expected=2)["reason_code"] == "PLAN_CHANGED", "stale")
    for i in range(1, 8):
        if i == 1:
            action, approval = "apply", plan["plan_id"]
        else:
            action, approval = "resume", state["operation"]
        # Exit between an effect and the coordinator's next receipt.
        child = os.fork()
        if child == 0:
            def stop(index, when):
                if index == i and when == "after":
                    os._exit(73)
            try:
                mini.execute(PROFILE, action, approval, hook=stop)
            finally:
                os._exit(74)
        need(os.waitpid(child, 0)[1] == 73 << 8, "interruption missed")
        time.sleep(1)
        state = command("status", expected=2)
        need(state["completed"] == i and state["reason_code"] == "RESUME_REQUIRED", "lost intent")
        if i == 1:
            command("apply", "--approve-plan", plan["plan_id"], expected=2)
            command("resume", "--operation", "f"*64, expected=2)
    command("resume", "--operation", state["operation"])
    readback()


if __name__ == "__main__":
    {"read": readback, "reboot": reboot, "interrupt": interrupt}[sys.argv[1]]()
