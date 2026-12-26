"""Run the new ingress playbook on the spare QMP guest."""
import json
import subprocess
import sys

import pair as p
from v1_writers import invocation

ROLE = "probe"


def stage(phase):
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
    with (guest / (phase + ".log")).open("w") as log:
        result = subprocess.run(args, cwd=p.ROOT / "ansible", env=env, stdout=log, stderr=log, timeout=1200)
    p.lab.require(result.returncode == 0, phase)
    p.invoke(ROLE, "sudo -n true && test ! -e /usr/bin/docker")
    if not root:
        p.login(ROLE)
    print("PASS dedicated ingress", phase)


if __name__ == "__main__":
    p.NODES += (ROLE,)
    for value in sys.argv[1:]:
        stage(value)
