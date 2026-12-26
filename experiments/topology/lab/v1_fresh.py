"""Replay a clean guided single with the exact candidate Git objects."""
import json
import subprocess
import sys

import pair as p


def provision():
    p.BASE = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    p.lab.require(not p.lab.output("git", "status", "--porcelain", cwd=p.ROOT), "dirty source")
    source = subprocess.run(["git", "bundle", "create", "-", "HEAD"], cwd=p.ROOT,
                            check=True, capture_output=True).stdout
    p.invoke("prod", """set -eu
umask 077
test ! -e /root/solo-vps
test ! -e /data/coolify
test ! -e /usr/bin/docker
test ! -e /root/candidate.bundle
cat > /root/candidate.bundle""", source, root=True)
    p.invoke("prod", f"""set -eu
umask 077
export DEBIAN_FRONTEND=noninteractive
apt-get -qq -o Acquire::Retries=3 update
apt-get -y --no-install-recommends install make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
mkdir /root/solo-vps
cd /root/solo-vps
git init -q
git remote add origin https://github.com/paracosm17/solo-vps.git
git fetch -q --no-tags /root/candidate.bundle HEAD
git checkout -q --detach {p.BASE}
rm /root/candidate.bundle
test "$(git rev-parse HEAD)" = {p.BASE}
test -z "$(git status --porcelain --ignored)"
install -d -m 0700 /opt/solo-lab
git archive HEAD scripts ansible config tests/lab_guest.py tests/lab_guided.py | tar xf - -C /opt/solo-lab
""", root=True)
    check = p.invoke("prod", "cd /root/solo-vps && (bin/solo-vps setup --check --json || test $? = 2)", root=True)
    p.lab.require(json.loads(check.stdout)["reason_code"] == "ADDRESS", "address guard")
    print("PASS checkout", p.BASE)
    p.setup("prepare", "APPLIED")
    p.invoke("prod", "sudo -n true && test -r /etc/solo-vps/AGENTS.md")
    p.setup("secure", "SECURED")
    p.login("prod")
    p.setup("platform", "PLATFORM_READY")
    p.fixture("owner", "proxy", "route", "sentinel")
    p.setup("verify", "DASHBOARD_READY")
    p.fixture("application", "probe")


def replay():
    p.login("prod")
    command = "sudo -n docker inspect --format '{{.Id}}' coolify coolify-db coolify-redis coolify-proxy coolify-sentinel"
    before = p.invoke("prod", command).stdout
    out = p.invoke("prod", "cd /home/ops/solo-vps && make platform").stdout.decode()
    rows = list(p.lab.proof.RECAP_RE.finditer(out))
    p.lab.require(rows and all(int(row[k]) == 0 for row in rows for k in ("changed", "unreachable", "failed")),
                  "replay changed")
    p.lab.require(before == p.invoke("prod", command).stdout, "recreated component")
    p.fixture("probe")
    print("PASS platform replay changed=0 and unchanged containers")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"provision": provision, "replay": replay}[step]()
