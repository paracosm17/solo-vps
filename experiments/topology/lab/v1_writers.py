"""Test single-host Ansible admission on two disposable Mini members."""
import json
import os
import subprocess

import pair as p
from v1_checks import bind


def verify():
    bind()
    for role in p.NODES:
        guest = p.lab.owned(p.work(role))
        params = dict(ansible_host="127.0.0.1", ansible_port=p.port(role), ansible_user="ops",
                      ansible_ssh_private_key_file=str(guest / "admin"),
                      ansible_python_interpreter="/usr/bin/python3",
                      ansible_ssh_common_args="-F /dev/null -o StrictHostKeyChecking=yes "
                      "-o GlobalKnownHostsFile=/dev/null -o UserKnownHostsFile=" + str(guest / "pins")
                      + " -o IdentitiesOnly=yes -o IdentityAgent=none")
        for play in ("firewall", "users", "docker"):
            command = [p.HOME / "env/bin/ansible-playbook", "-i", "member,", "-e", json.dumps(params),
                       "playbooks/" + play + ".yml"]
            env = dict(PATH=os.environ["PATH"], HOME=str(guest), LANG="C.UTF-8",
                       ANSIBLE_CONFIG=str(p.ROOT / "ansible/ansible.cfg"),
                       ANSIBLE_SSH_ARGS="-o ControlMaster=no -o ControlPath=none", ANSIBLE_NOCOLOR="1")
            result = subprocess.run(command, capture_output=True, cwd=p.ROOT / "ansible",
                                    timeout=70, env=env)
            out = result.stdout + result.stderr
            if not (result.returncode == 2 and b"Single-host play blocked" in out and b"changed=0" in out):
                (guest / "guard.log").write_bytes(out)
                raise RuntimeError("unexpected result " + play)
            print("PASS", role, play, "rejected before changes")


if __name__ == "__main__":
    verify()
