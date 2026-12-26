"""Run the new ingress playbook on the spare QMP guest."""
import json
import subprocess
import sys

import pair as p
from v1_writers import invocation

ROLE = "probe"


def stage(phase, *, mismatch=False):
    guest, args, env = invocation(ROLE, "playbooks/ingress.yml")
    root = phase == "prepare"
    p.invoke(ROLE, "test ! -e /usr/bin/docker", root=root)
    if root and not (guest / "human").exists():
        p.lab.proof.generate_key(guest / "human", "solo-lab-human")
    params = json.loads(args[-2])
    params.update(solo_vps_ingress_stage=phase,
                  solo_vps_ingress_confirm="I_VERIFIED_DEDICATED_INGRESS_AND_CONSOLE",
                  admin=dict(user="ops", ssh_public_key_file=str(guest / "admin.pub"),
                             human_ssh_public_key=(guest / "human.pub").read_text().strip()))
    if root:
        params.update(ansible_user="root", ansible_ssh_private_key_file=str(guest / "bootstrap"))
    else:
        p.lab.require(p.lab.monitor(guest, "query-status")["running"], "no console")
        subprocess.run(["ssh", "-F", "/dev/null", "-T", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                        "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
                        "-oUserKnownHostsFile=" + str(guest / "pins"), "-i", guest / "human",
                        "-p", str(p.port(ROLE)), "ops@127.0.0.1", "sudo -n true"], check=True, timeout=15)
        params.update(solo_vps_ssh_hardening_confirm="I_HAVE_VERIFIED_PROVIDER_RECOVERY",
                      solo_vps_ssh_human_login_confirm="I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN")
    args[-2] = json.dumps(params)
    if mismatch:
        p.invoke(ROLE, """set -eu
test "$(sshd -T | grep '^port ')" = 'port 22'
systemd-run --quiet --unit solo-lab-extra-socket --property=RuntimeMaxSec=120 \
 /usr/sbin/sshd -D -e -f /dev/null -o ListenAddress=127.0.0.1 -o 'DenyUsers=*' -p 2209 -o PidFile=none
sleep 2
ss -Hlnpt 'sport = :2209' | grep -q '127.0.0.1:2209'
""", root=True)
    with (guest / (("mismatch" if mismatch else phase) + ".log")).open("w") as log:
        result = subprocess.run(args, cwd=p.ROOT / "ansible", env=env, stdout=log, stderr=log, timeout=1200)
    if mismatch:
        p.invoke(ROLE, """set -eu
systemctl stop solo-lab-extra-socket
test ! -e /var/lib/solo-vps/operation-guard/ansible-writer.json
! id ops
""", root=True)
        output = (guest / "mismatch.log").read_bytes()
        p.lab.require(result.returncode == 2 and b"ACCESS_PORT" in output and b"changed=0" in output, phase)
        print("PASS extra loopback listener refused with no identity or firewall change")
        return
    p.lab.require(result.returncode == 0, phase)
    p.invoke(ROLE, "sudo -n true && test ! -e /usr/bin/docker")
    if not root:
        p.login(ROLE)
    print("PASS dedicated ingress", phase)


if __name__ == "__main__":
    p.NODES += ("probe",)
    ROLE = sys.argv[1]
    p.lab.require(ROLE in ("edge", "probe"), "wrong role")
    for value in sys.argv[2:]:
        if value == "mismatch":
            stage("prepare", mismatch=True)
        else:
            stage(value)
