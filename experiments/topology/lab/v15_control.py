"""One disposable guided guest. Keep the setup tree separate from later controllers."""
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import time

import copy_data
import pair as p
import v11_history as history

BASELINE = "107e740b77fb39691bded23c5b8ce55f9be7f3a6"
need = p.lab.require
PIN = "/etc/apt/preferences.d/solo-lab-engine"
PREFERENCE = """Package: docker-ce docker-ce-cli docker-ce-rootless-extras
Pin: version 5:29.10.1-1~ubuntu.24.04~noble
Pin-Priority: 990
"""
PROBE = "/opt/solo-lab/tests/v15_probe.py"


def invoke(command, data=b"", root=False, check=True):
    return p.invoke("prod", "set -eu; umask 077\n" + command, data, root=root, check=check)


def security_component():
    """Derive the expected grant independently of the maintenance response."""
    probe = invoke('. /etc/os-release; printf "%s %s %s " "$ID" "$VERSION_ID" "$VERSION_CODENAME"; '
                   'dpkg --print-architecture').stdout.strip()
    systems = {b"ubuntu 24.04 noble amd64": "ubuntu", b"ubuntu 26.04 resolute amd64": "ubuntu",
               b"debian 13 trixie amd64": "debian"}
    need(probe in systems, "unexpected security guest")
    return systems[probe]


def prepare():
    p.BASE = BASELINE
    p.pin("prod")
    result = invoke("df -h /; free -h; test ! -e " + PIN + "; test ! -e /var/lib/docker", root=True)
    print(result.stdout.decode())
    p.source(p.HOME / "controller.bundle")
    invoke("set -C; cat > " + PIN, PREFERENCE.encode(), root=True)
    print("PASS isolated Docker version preference")
    p.setup("prepare", "APPLIED")
    invoke("sudo -n true")
    p.setup("secure", "SECURED")
    p.login("prod")
    p.setup("platform", "PLATFORM_READY")
    p.fixture("owner", "proxy", "route", "sentinel")
    p.setup("verify", "DASHBOARD_READY")
    p.fixture("application", "probe")


def baseline():
    p.login("prod")
    p.fixture("probe")
    copy_data.backup()
    need(invoke("sudo -n cat " + PIN).stdout == PREFERENCE.encode(), "unknown preference")
    before = invoke("sudo -n docker version --format '{{.Server.Version}}'").stdout.strip()
    need(before == b"29.10.1", "unexpected initial version")
    invoke("sudo -n unlink " + PIN)
    print("PASS isolated copy and Docker baseline 29.10.1")



def code():
    revision = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    need(re.fullmatch("[a-f0-9]{40}", revision), "revision")
    bundle = p.HOME / "candidate.bundle"
    need(bundle.is_file() and not bundle.is_symlink() and bundle.stat().st_size < 64 << 20, "candidate bundle")
    # Never swap a checkout with a pending job. Keep the original guided checkout intact.
    script = """umask 077
cd /root
guard=/var/lib/solo-vps/operation-guard
test ! -e "$guard/reservation.json"
test ! -e "$guard/stable-job.json"
job=/var/lib/solo-vps-maintenance/package.json
if test -e "$job"; then
    python3 -IB -c 'import json,sys; assert json.load(open(sys.argv[1]))["state"] in ("VERIFIED", "CANCELLED")' "$job"
fi
test ! -e maintenance.bundle
trap 'rm -f maintenance.bundle' EXIT
set -C
cat > maintenance.bundle
if test ! -d solo-maintenance; then
    git init -q solo-maintenance
    git -C solo-maintenance remote add origin https://github.com/smisla-net/solo-vps.git
fi
dirty=$(git -C solo-maintenance status --porcelain --ignored)
test -z "$dirty"
git -C solo-maintenance fetch -q --no-tags /root/maintenance.bundle HEAD
test "$(git -C solo-maintenance rev-parse FETCH_HEAD)" = """ + revision + """
git -C solo-maintenance checkout -q --detach FETCH_HEAD
dirty=$(git -C solo-maintenance status --porcelain --ignored)
test -z "$dirty"
install -m 600 solo-maintenance/experiments/topology/lab/v15_probe.py /opt/solo-lab/tests/
"""
    invoke("sudo -n bash -euc " + shlex.quote(script), bundle.read_bytes())
    print("PASS installed candidate in a separate checkout", revision)


def cli(*args, feed="4.7.11", fault="clean", expected=None):
    cmd = shlex.join(["sudo", "-n", "/usr/bin/python3", "-IB", PROBE, p.token("prod"), feed, fault, "cli", *args])
    result = invoke(cmd, check=False)
    if not result.stdout:
        print("probe error", [line.rsplit(":", 1)[0] for line in result.stderr.decode().splitlines()
                              if re.fullmatch(r"[A-Za-z]+Error:.*", line)][:2])
        raise RuntimeError("no maintenance reply")
    doc = json.loads(result.stdout)
    need(doc["schema"] == "solo-vps.maintenance.v1" and doc["exit_code"] == result.returncode
         and doc["request_ok"] == (result.returncode == 0), "invalid response")
    print(*args[:2], fault, doc["reason_code"], doc.get("package_state", "-"), doc.get("changes", "-"))
    if expected:
        allowed = expected if isinstance(expected, tuple) else (expected,)
        need(doc["reason_code"] in allowed, "check " + " or ".join(allowed))
    else:
        need(result.returncode == 0, "unexpected refusal")
    return doc


def preview():
    data = cli("status", expected="HOST_INSPECTED")
    print(data["coolify"], data["runtime"], "containers", data["services"])
    system = security_component()
    for name in ("docker", system):
        subset = data["packages"][name]
        print(name, [(c["name"], c["installed"], c["target"]) for c in subset["changes"]], subset["blocked"])
        plan = cli("plan", name)
        need(plan["packages"] == subset["changes"], "unexpected selection")
    print("outside profile", data["packages"][system + "_security_outside_profile"])
    cli("plan", "coolify")


def package_inventory():
    data = invoke(r"dpkg-query -W -f='${binary:Package} ${Version}\n'").stdout.decode().splitlines()
    values = dict(row.split(" ", 1) for row in data)
    need(len(values) == len(data) > 100, "package inventory")
    return values


def containers():
    script = r"""D=$(sudo -n docker ps -q --no-trunc)
test -n "$D"
sudo -n docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}}' $D
"""
    rows = invoke(script).stdout.decode().splitlines()
    need(len(rows) >= 6, "workloads")
    return sorted(rows)


def checked():
    p.login("prod")
    invoke("sudo -n systemctl is-active --quiet docker; sudo -n systemctl is-active --quiet containerd; "
           "sudo -n /usr/sbin/sshd -t; sudo -n docker info --format '{{.LiveRestoreEnabled}}' | grep -Fx true")
    p.fixture("probe")
    cli("status", expected="HOST_INSPECTED")


def execute(action, component, plan_id, **options):
    return cli(action, component, "--approve-plan", plan_id, "--restore-tested", "--exclusive", **options)


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"prepare": prepare, "baseline": baseline, "code": code, "preview": preview, "check": checked}[step]()
