"""Read a narrow proxy outcome after a native error during the first owner fixture.

Only the reviewed image on the untouched private test panel qualifies. Do not
call StartProxy again. This program never issues the next setup transition.
"""
import sys

import v17_agent as lab

READ = r"""
set -euo pipefail
cd /root/solo-vps
for file in /data/coolify/proxy/dynamic/solo-lab.yml /opt/solo-lab/ca.crt /opt/solo-vps-agent \
        /etc/sudoers.d/solo-agent-lab /var/lib/solo-vps/operation-guard/{reservation,ansible-writer,stable-job}.json; do
    test ! -e "$file" && test ! -L "$file" || exit 1
done
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 /usr/bin/python3 -IB - <<'PY'
from pathlib import Path
import sys
import time

import yaml

sys.path.insert(0, "/root/solo-vps")
from scripts import coolify_proxy_policy as policy
from scripts.coolify_release import load_release
from scripts.coolify_proxy_upgrade import replace_image


def require(ok):
    if not ok:
        raise ValueError("review test proxy state")


pin = load_release(Path("config/coolify-release.yml"))["proxy"]
require(pin["version"] == "3.7.16")


def read():
    docker = "/usr/bin/docker"
    s = policy.proxy_state(docker)
    require(s["State"]["Running"] and s["State"]["Health"]["Status"] == "healthy" and not s["RestartCount"])
    require(s["Config"]["Image"] == pin["image"]
            and s["Image"] in {pin["image_id_x86_64"], pin["image_config_id_x86_64"]})
    require(policy.safe_publications(s))
    doc = policy.native(docker, {"mode": "check", "admin_user": "ops"})["configuration"]
    require(doc == Path("/data/coolify/proxy/docker-compose.yml").read_text()
            and not policy.policy_configuration(doc)[1])
    require(yaml.safe_load(doc)["services"]["traefik"]["image"] == pin["image"]
            and replace_image(doc, pin["image"]) == doc)
    return s["Id"], s["State"]["StartedAt"], doc


before = read()
time.sleep(3)
require(read() == before)
print("PASS identical proxy file, saved configuration, approved identity, process, health and safe ports x2")
PY
query="SELECT (SELECT count(*) FROM users), (SELECT count(*) FROM users WHERE email='owner@solo.test'),
       (SELECT count(*) FROM applications), (SELECT count(*) FROM services),
       (SELECT count(*) FROM application_deployment_queues)"
rows=$(docker --host unix:///var/run/docker.sock exec coolify-db sh -ec \
    'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' lab "$query")
test "$rows" = '1|1|0|0|0'
"""


if __name__ == "__main__":
    lab.need(not sys.flags.optimize and sys.argv[1:] == ["inspect"], "explicit inspection only")
    lab.real_guest()
    lab.need(lab.root(READ).strip() ==
             b"PASS identical proxy file, saved configuration, approved identity, process, health and safe ports x2",
             "check the lab proxy outcome manually")
    print("PASS empty guest with the original owner and reviewed Traefik profile, read only")
