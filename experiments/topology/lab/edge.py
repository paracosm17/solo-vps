"""Solo VPS roles for a pinned, disposable TCP-only ingress."""
import json
import os
import subprocess

import pair as p


def play(initial):
    w = p.lab.owned(p.work("edge"))
    person = w / "human"
    if not person.exists():
        p.lab.proof.generate_key(person, "disposable-human")
    vars_ = dict(ansible_host="127.0.0.1", ansible_port=p.port("edge"),
                 ansible_user="root" if initial else "ops", ansible_python_interpreter="/usr/bin/python3",
                 ansible_ssh_private_key_file=str(w / ("bootstrap" if initial else "admin")),
                 ansible_ssh_common_args="-F /dev/null -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null "
                 "-o IdentitiesOnly=yes -o IdentityAgent=none -o UserKnownHostsFile=" + str(w / "pins"),
                 admin=dict(user="ops", ssh_public_key_file=str(w / "admin.pub"),
                            human_ssh_public_key=(w / "human.pub").read_text().strip()),
                 solo_vps_ssh_hardening_confirm="I_HAVE_VERIFIED_PROVIDER_RECOVERY",
                 solo_vps_ssh_human_login_confirm="I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN")
    guard = dict(name="Confirm local guest and per-VM serial identity",
                 **{"ansible.builtin.shell": "test \"$(cat /root/.solo-vps-disposable-clean-target)\" = "
                    + p.token("edge") + " && test \"$(systemd-detect-virt)\" = kvm "
                    "&& ip -4 addr | grep -q '192.168.247.1/30' && test ! -e /run/docker.sock "
                    "&& test ! -e /usr/bin/docker"}, changed_when=False)
    tasks = []
    if initial:
        tasks.append(dict(name="Install minimal ingress packages", **{"ansible.builtin.apt": dict(
            name=["haproxy", "ufw", "unattended-upgrades"], state="present", update_cache=True,
            cache_valid_time=3600)}))
        for item in ("default deny incoming", "allow 22/tcp", "allow 443/tcp", "--force enable"):
            tasks.append({"name": "Ingress firewall " + item, "ansible.builtin.command": "ufw " + item,
                          "register": "ufw", "changed_when": "'Skipping' not in ufw.stdout"})
    playbook = [dict(name="Disposable Solo VPS ingress", hosts="p2edge", gather_facts=False,
                     become=True, pre_tasks=[guard], vars=vars_,
                     roles=["users", "updates"] if initial else ["ssh"], tasks=tasks)]
    path = w / "edge.json"
    path.write_text(json.dumps(playbook))
    env = dict(PATH=os.environ["PATH"], HOME=str(w), LANG="C.UTF-8",
               ANSIBLE_SSH_ARGS="-o ControlMaster=no -o ControlPath=none", ANSIBLE_HOST_KEY_CHECKING="True",
               ANSIBLE_ROLES_PATH=str(p.ROOT / "ansible/roles"), ANSIBLE_NOCOLOR="1")
    with (w / "ansible.log").open("w") as log:
        subprocess.run([p.HOME / "env/bin/ansible-playbook", "-i", "p2edge,", path],
                       cwd=w, env=env, stdout=log, stderr=log, check=True, timeout=1000)
    print("PASS edge", "users updates firewall" if initial else "secure")


def main():
    w = p.lab.owned(p.work("edge"))
    if p.invoke("edge", "true", root=True, check=False).returncode == 0:
        play(True)
        p.invoke("edge", "sudo -n true")
        p.lab.require(p.lab.monitor(w, "query-status")["running"], "console")
        cmd = ["ssh", "-F", "/dev/null", "-T", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
               "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
               "-oUserKnownHostsFile=" + str(w / "pins"), "-i", w / "human", "-p", str(p.port("edge")),
               "ops@127.0.0.1", "sudo -n true"]
        subprocess.run(cmd, timeout=20, check=True)
        play(False)
    p.login("edge")
    p.invoke("edge", "sudo -n ufw status | grep -q 'Status: active' && test ! -e /usr/bin/docker "
             "&& test ! -e /run/docker.sock && systemctl is-active apt-daily-upgrade.timer")
    print("PASS no Docker, firewall, security update timer")


if __name__ == "__main__":
    main()
