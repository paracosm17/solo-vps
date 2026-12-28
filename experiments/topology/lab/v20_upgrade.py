"""Check a real administrator's single-host registration on an isolated guest."""
import json
import re
import sys

import copy_data
import pair as p
import v15_source as selector
import v17_agent as grants
import v20_journey as journey

need = p.lab.require
selector.RELEASE = {
    "v1.8.0": "985524017e98749ffb6fd2aa27bc1c141b6e902f",
    "v1.9.0": "396b696582a8771731f091f25b21508e75a28bde",
}


def check(channel):
    """Give only the public status and diagnosis to the unprivileged interpreter."""
    before = selector.witness()
    need(json.loads(before)["release"]["tag"] == "v1.8.0", "unexpected original selection")
    workload = selector.containers()
    for reader in ("v1.8.0", "v1.9.0", "admin-candidate"):
        for cmd in ("status --json", "diagnose --brief"):
            data = json.loads(selector.invoke('"$HOME/' + reader + '/bin/solo-vps" ' + cmd).stdout)
            need(data["reason_code"] == "OK" and data["request_ok"] is True, "reader failed")
            if cmd.startswith("status"):
                need(data.get("channel", "reviewed") == channel
                     and data["coolify"]["observed"] == ("4.7.13" if channel == "stable" else "4.7.10")
                     and data["source"]["tag"] == "v1.8.0" and data["checks"]["skipped"] == ["audit"],
                     "unconfirmed input")
            answer = journey.supplied(data, "single", "RECHECK_CURRENT_HOST")
            need(answer["owner"] == "CONTROLLER_OWNER", "not an owner workflow")
    need(before == selector.witness() and workload == selector.containers(), "read changed registration or fleet")
    p.fixture("probe", "heartbeat")
    print("PASS three official or candidate readers, live status and brief to UID 65534", channel)


def preflight():
    grants.real_guest()
    p.login("prod")
    grants.root(journey.POLICY)
    grants.root("""test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /var/lib/solo-vps/operation-guard/ansible-writer.json
test ! -e /var/lib/solo-vps/operation-guard/stable-job.json""")
    need(grants.command("status", expect="DONE")["installer"] == "SUCCESS", "unfinished job")


def published(revision):
    """Run once on a fresh guided host after a real release, without a delegated job."""
    need(re.fullmatch("[a-f0-9]{40}", revision) and
         revision == p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT), "check the public release id")
    grants.real_guest()
    grants.root("""for path in /etc/sudoers.d/solo-agent-lab /var/lib/solo-vps-agent/permission.json \\
/var/lib/solo-vps/operation-guard/{reservation,stable-job,ansible-writer}.json; do
 test ! -e "$path" && test ! -L "$path" || exit 1
done""")
    p.fixture("probe", "heartbeat")
    copy_data.restore()
    selector.RELEASE = {"v1.9.0": selector.RELEASE["v1.9.0"], "v2.0.0": revision}
    selector.stage()
    selector.exercise(executor="v2.0.0", check_guidance=True)
    p.fixture("probe", "heartbeat")
    print("PASS published 1.9 to 2.0 and back with the released 2.0 selector", revision)


if __name__ == "__main__":
    need(len(sys.argv) > 1 and not sys.flags.optimize, "missing stage")
    if sys.argv[1] == "published":
        need(len(sys.argv) == 3, "published revision required")
        published(sys.argv[2])
        raise SystemExit(0)
    for action in sys.argv[1:]:
        preflight()
        if action in ("reviewed", "stable"):
            check(action)
        else:
            {"stage": selector.stage, "candidate": selector.candidate, "switch": lambda: selector.exercise(check_guidance=True)}[action]()
