"""Read real grants, inventory and local role guides as an unprivileged guest user.

Run only after the private panel, deployment worker and completed, withdrawn
guest grant exist. Never feed private files to the operator client.
"""
import json
import shlex
import subprocess as sp
import sys

import pair as p
import v17_agent as grants
import v18_advisor as advisor
import v13_worker as worker

need = p.lab.require
READ = "sudo -n -u nobody -- "
POLICY = "test ! -e /etc/sudoers.d/solo-agent-lab"
GUEST = r"""set -euo pipefail
umask 022
case $(id -u nobody) in 65534) ;; *) exit 1 ;; esac
test "$(id -u)" = 0
test -S /var/run/docker.sock
before=$(sha256sum /etc/solo-vps/{AGENTS,INFRA}.md)
test -n "$before"
stage=$(mktemp -d /opt/solo-operator.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
tar --no-same-owner --no-same-permissions -xf - -C "$stage"
chmod 0755 "$stage"
cd /
as_reader() {
  sudo -n -u nobody -- env -i PATH=/usr/bin:/bin HOME=/nonexistent LANG=C "$@"
}
test "$(as_reader id -u)" = 65534
if as_reader sudo -n /usr/bin/true 2>/dev/null; then exit 1; fi
if as_reader test -w /var/run/docker.sock; then exit 1; fi
if as_reader test -r /root/.local/share/solo-nodes/api-token; then exit 1; fi
if as_reader test -r /var/lib/solo-vps-agent/permission.json; then exit 1; fi
if as_reader test -w "$stage/scripts/operator_next.py"; then exit 1; fi
as_reader "$stage/bin/solo-vps" agent
as_reader "$stage/bin/solo-vps" agent --here
as_reader "$stage/bin/solo-vps" agent --here
test "$(sha256sum /etc/solo-vps/{AGENTS,INFRA}.md)" = "$before"
"""


def orientation(data, reason):
    row = json.loads(data)
    need(row["schema"] == "solo-vps.orientation.v1" and row["release"] == "v2.0.0"
         and row["request_ok"] is True and row["exit_code"] == row["changes"] == 0
         and row["authority"] == "NONE" and row["reason_code"] == reason
         and row["runtime"] == "UNKNOWN" and row["requires_owner"] is True
         and row["live_probe"] is False and row["executable"] is False
         and row["read_only"] is True and len(data) < 2048, "unexpected orientation")
    return row


def local_roles(*, expansion=False):
    archive = sp.check_output(["git", "archive", "HEAD", "scripts", "bin/solo-vps", "config",
                               "templates", "ansible"], cwd=p.ROOT, timeout=30)
    roles = [("prod", "single", "v1.0.0"), ("edge", "worker", "v1.3.0")]
    if expansion:
        roles.append(("extra", "worker", "v1.3.0"))
    for node, role, release in roles:
        result = p.invoke(node, "sudo -n /bin/bash -c " + shlex.quote(GUEST), archive, timeout=40)
        first, second, third = result.stdout.splitlines()
        menu = orientation(first, "OFFLINE")
        guide = orientation(second, "LOCAL_GUIDE")
        need(menu["layout"] == "SOURCE" and role in menu["tasks"]
             and guide["role"] == guide["task"] == role and guide["guide_release"] == release
             and guide["guide"] == "/etc/solo-vps/AGENTS.md" and guide["guide_version"] == 1
             and guide["infrastructure"] == "/etc/solo-vps/INFRA.md" and second == third, "guide")
        print("PASS reader UID 65534, role, unchanged guides and repeat", role, release)


def supplied(document, topic, check):
    # This account has neither the controller token nor either of the two
    # sudo commands. The operator supplies just one sanitized response.
    grant = grants.HERE + "/bin/solo-vps"
    raw = json.dumps(document, separators=(",", ":")).encode()
    cmd = "cd / && " + READ + "env -i PATH=/usr/bin:/bin HOME=/nonexistent " + grant + " agent --result -"
    row = orientation(p.invoke("prod", cmd, raw).stdout, "SNAPSHOT_ONLY")
    need(row["task"] == topic and row["source_request_ok"] is True
         and row["source_reason"] == document["reason_code"] and row["check"] == check
         and row["snapshot_only"] is True and row["freshness"] == "UNKNOWN",
         "input status was reinterpreted")
    need(not ({"name", "cluster", "operation", "plan_id", "generation", "expires", "nodes", "agent",
               "packages", "key", "request", "identity"} & set(row)), "private field escaped")
    return row


def check_worker(status):
    doc = supplied(status, "worker", "CHECK_WORKER_REGISTRATION")
    need(doc["worker"]["phase"] == "READY" and doc["worker"]["pending"] is None
         and doc["worker"]["backup"] == doc["worker"]["panel_registration"] == "UNKNOWN"
         and doc["simulated"] is None, "worker status is not a registration")


def run():
    grants.real_guest()
    p.fixture("probe", "heartbeat")
    status = worker.call("status")
    need(status["phase"] == "READY", "worker unavailable")
    check_worker(status)
    need(worker.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "missing workload")
    initial = advisor.witness()
    grants.root(POLICY)
    local_roles()
    grant = grants.command("status", expect="DONE")
    need(grant["installer"] == "SUCCESS", "grant is incomplete")
    supplied(grant, "delegation", "VERIFY_APPLICATION")
    grants.command("run", actor=True, expect="EXECUTOR_UNAVAILABLE")
    status = "sudo -n " + advisor.CLI + " nodes status --state " + advisor.REGISTRY
    nodes = json.loads(p.invoke("prod", status, timeout=120).stdout)
    need(nodes["reason_code"] == "OBSERVED" and nodes["live_probe"] is True, "panel status required")
    saved = supplied(nodes, "nodes", "CHECK_SERVER_ROLES")
    need(saved["simulated"] is None, "nodes supplies no environment proof")
    count = saved["inventory"]
    need(count == dict(groups=2, controller=1, worker=1, planned=1, ingress=1,
                       registered_workers=1, absent_workers=0, pending=False, panel_unavailable=0), "inventory mismatch")
    need(advisor.witness() == initial and grant == grants.command("status"), "witness changed")
    p.fixture("probe", "heartbeat")
    print("PASS operator understood completed permission and actual inventory, no additional rights or writes")


if __name__ == "__main__":
    need(len(sys.argv) == 1 and not sys.flags.optimize, "unexpected arguments")
    run()
