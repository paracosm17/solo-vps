"""Test single-host Ansible admission on two disposable Mini members."""
import json
import os
import subprocess
import sys
import time

import pair as p
from v1_checks import bind


def invocation(role, play):
    guest = p.lab.owned(p.work(role))
    params = dict(ansible_host="127.0.0.1", ansible_port=p.port(role), ansible_user="ops",
                  ansible_ssh_private_key_file=str(guest / "admin"),
                  ansible_python_interpreter="/usr/bin/python3",
                  ansible_ssh_common_args="-F /dev/null -o StrictHostKeyChecking=yes "
                  "-o GlobalKnownHostsFile=/dev/null -o UserKnownHostsFile=" + str(guest / "pins")
                  + " -o IdentitiesOnly=yes -o IdentityAgent=none")
    command = [p.HOME / "env/bin/ansible-playbook", "-i", "member,", "-e", json.dumps(params),
               play]
    env = dict(PATH=os.environ["PATH"], HOME=str(guest), LANG="C.UTF-8",
               ANSIBLE_COLLECTIONS_PATH=os.environ["ANSIBLE_COLLECTIONS_PATH"],
               ANSIBLE_CONFIG=str(p.ROOT / "ansible/ansible.cfg"),
               ANSIBLE_SSH_ARGS="-o ControlMaster=no -o ControlPath=none", ANSIBLE_NOCOLOR="1")
    return guest, command, env


def race():
    from v1_checks import command, PROFILE, mini
    from v1_pair import run

    bind()
    plan = command("plan")
    p.lab.require(plan["completed"] == 0, "single required")
    # Keep exactly the real pre/post tasks, insert a canary handler in place
    # of the destructive role and rendezvous while the handler is running.
    template = (p.ROOT / "ansible/playbooks/firewall.yml").read_text()
    play = p.HOME / "paused.yml"
    play.write_text(template.split("  roles:")[0] + """
  tasks:
    - name: Queue a disposable witness
      ansible.builtin.command: /usr/bin/true
      changed_when: true
      notify: Wait for competing writer
  handlers:
    - name: Wait for competing writer
      ansible.builtin.shell: |
        set -eu
        touch /run/solo-lab-waiting
        for i in $(seq 1 60); do
          if test -e /run/solo-lab-go; then exit 0; fi
          sleep 1
        done
        exit 2
  post_tasks:
""" + template.split("  post_tasks:\n")[1])
    for node in p.NODES:
        guest, args, env = invocation(node, play)
        run(node, "rm -f /run/solo-lab-go /run/solo-lab-waiting")
        with (guest / "race.log").open("w") as logs, subprocess.Popen(
                args, cwd=p.ROOT / "ansible", env=env, stdout=logs, stderr=logs) as proc:
            for _ in range(35):
                if proc.poll() is not None:
                    raise RuntimeError("play stopped")
                if p.invoke(node, "test -f /run/solo-lab-waiting", check=False).returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("no pause")
            try:
                check = ("cd /var/lib/solo-vps/operation-guard; test ! -e reservation.json; "
                         "sha256sum ansible-writer.json; stat -c %i:%Z ansible-writer.json")
                prior = run(node, check)
                blocked = command("apply", "--approve-plan", plan["plan_id"], expected=2)
                p.lab.require(blocked["reason_code"] == "GUARD_CONFLICT" and run(node, check) == prior,
                              "concurrent mini writer")
            finally:
                run(node, "touch /run/solo-lab-go")
            p.lab.require(proc.wait(timeout=25) == 0, "writer completion")
        run(node, "test ! -e /var/lib/solo-vps/operation-guard/ansible-writer.json")
        print("PASS handler excludes Mini until release", node)
    data, public, _ = mini.load_profile(PROFILE)
    with mini.connection("prod", data, public, mini.sources()[0], True):
        p.lab.require(command("apply", "--approve-plan", plan["plan_id"], expected=2)["reason_code"]
                      == "GUARD_CONFLICT", "other operator")
    p.lab.require(command("plan")["plan_id"] == plan["plan_id"], "changed")
    print("PASS second controller refused, prior plan unchanged")


def verify():
    bind()
    for role in p.NODES:
        for play in ("firewall", "users", "docker"):
            guest, command, env = invocation(role, "playbooks/" + play + ".yml")
            result = subprocess.run(command, capture_output=True, cwd=p.ROOT / "ansible",
                                    timeout=70, env=env)
            out = result.stdout + result.stderr
            refused = b"Single-host play blocked" in out or (play == "users" and b"GUIDE_CONFLICT" in out)
            if not (result.returncode == 2 and refused and b"changed=0" in out):
                (guest / "guard.log").write_bytes(out)
                raise RuntimeError("unexpected result " + play)
            print("PASS", role, play, "rejected before changes")


if __name__ == "__main__":
    race() if sys.argv[1:] == ["race"] else verify()
