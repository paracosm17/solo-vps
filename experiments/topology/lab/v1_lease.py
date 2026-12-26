"""Reconcile a failed handler on the disposable, not-yet-enrolled standby."""
import subprocess
import time

import pair as p
from v1_pair import run
from v1_writers import invocation

NODE = "probe"
CLAIM = "/var/lib/solo-vps/operation-guard/ansible-writer.json"
need = p.lab.require


def play(name, *args, expected=0):
    guest, command, env = invocation(NODE, name)
    result = subprocess.run([*command, *args], capture_output=True, cwd=p.ROOT / "ansible",
                            env=env, timeout=90)
    if result.returncode != expected:
        (guest / "handler.log").write_bytes(result.stdout + result.stderr)
        raise RuntimeError("unexpected play result")
    return result.stdout


def receipt():
    return "sha256:" + run(NODE, "sha256sum " + CLAIM).decode().split()[0]


def recover(value, expected):
    play("playbooks/recover-play.yml", "-e",
         "solo_vps_play_recovery_confirm=I_STOPPED_ALL_CONTROLLERS_AND_REVIEWED_EFFECTS",
         "-e", "solo_vps_play_receipt=" + value, expected=expected)


def exercise():
    p.NODES += (NODE,)
    p.login(NODE)
    run(NODE, f"test ! -e {CLAIM} && test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    source = (p.ROOT / "ansible/playbooks/firewall.yml").read_text()
    witness = p.HOME / "interrupted.yml"
    witness.write_text(source.split("  roles:")[0] + """
  tasks:
    - name: Queue an interrupted handler
      ansible.builtin.command: /usr/bin/true
      changed_when: true
      notify: Stop for reconciliation
  handlers:
    - name: Stop for reconciliation
      ansible.builtin.command: /usr/bin/false
  post_tasks:
""" + source.split("  post_tasks:\n")[1])
    need(b"RUNNING HANDLER" in play(witness, expected=2), "no handler")
    exact = receipt()
    need(exact.encode() in play("playbooks/recover-play.yml", "--check"), "wrong digest")
    recover(exact, 2)
    need(exact == receipt(), "claim changed before reboot")
    print("PASS failed handler retained, same boot release refused")
    check = "cat /proc/sys/kernel/random/boot_id"
    before = run(NODE, check)
    run(NODE, "systemd-run --quiet --on-active=2 /usr/bin/systemctl reboot")
    deadline = time.monotonic()+300
    while time.monotonic() < deadline:
        time.sleep(3)
        try:
            result = p.invoke(NODE, check, check=False, timeout=10)
            if result.returncode == 0 and result.stdout.strip() and result.stdout != before:
                break
        except (ValueError, subprocess.TimeoutExpired):
            pass
    else:
        raise RuntimeError("new boot not confirmed")
    recover("sha256:" + "0"*64, 2)
    need(exact == receipt(), "claim changed on wrong digest")
    recover(exact, 0)
    run(NODE, "test ! -e " + CLAIM)
    p.login(NODE)
    print("PASS new boot wrong digest refused, exact child released, admin rechecked")


if __name__ == "__main__":
    exercise()
