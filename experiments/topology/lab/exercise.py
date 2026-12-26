"""Fault injection is deliberately separate from the cooperating operator."""
import fcntl
import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import mini as m
from mini import need, p


def wrong_marker():
    with patch.object(p, "token", return_value="svlab-0000000000000000"):
        probe = p.invoke("edge", "true\necho unexpected", check=False)
        need(probe.returncode == 91 and not probe.stdout, "multiline guard")
    print("PASS foreign guest rejected before shell list")


def legacy():
    # Baseline CLI reads the reservation before any registry discovery.
    result = p.invoke("prod", "sudo -n /root/solo-vps/bin/solo-vps update --channel stable --plan --json",
                      check=False)
    need(result.returncode == 2 and json.loads(result.stdout)["reason_code"] == "REVIEW_INSTALLATION",
         "legacy reader did not reject experimental ownership")
    print("PASS baseline Stable planning refused experimental reservation")


def claim_race():
    data = m.read()
    other = m.secrets.token_hex(32)
    m.check_completed(data)
    try:
        m.check_completed(dict(data, operation=other))
    except BlockingIOError:
        print("PASS status checks first pending receipt")
    else:
        raise RuntimeError("ignored pending reservation")
    try:
        m.remote("prod", "reserve", data["plan"], other)
    except BlockingIOError:
        print("PASS independent operator refused by target despite lost controller")
    else:
        raise RuntimeError("competing claim")
    with (p.HOME / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            m.transition("resume", data["operation"])
        except BlockingIOError:
            print("PASS second process excluded locally")
        else:
            raise RuntimeError("concurrent writer")
    legacy()


def witness():
    records = {}
    for node in p.NODES:
        records[node] = p.invoke(node,
            "sudo -n sh -c 'stat -c \"%i %Y\" /var/lib/solo-vps/operation-guard/reservation.json "
            "/etc/solo-vps/*.md; sha256sum /var/lib/solo-vps/operation-guard/reservation.json "
            "/etc/solo-vps/*.md; systemctl show -p InvocationID solo-" +
            ("entry" if node == "edge" else "filter") + "'").stdout
    records["containers"] = p.invoke("prod", "sudo -n docker ps --no-trunc --format '{{.ID}}' | sort").stdout
    records["journal"] = m.JOURNAL.read_bytes()
    return records


def drift():
    # Only the new synthetic guide is touched and restored by the lab owner.
    path = "/etc/solo-vps/AGENTS.md"
    p.invoke("edge", "sudo -n chmod 0600 " + path)
    try:
        try:
            m.transition("resume", m.read()["operation"])
        except ValueError as exc:
            need(str(exc) == "POINTER_CONFLICT", "unexpected rejection")
        else:
            raise RuntimeError("drift not rejected")
        need(p.invoke("edge", "sudo -n stat -c %a " + path).stdout.strip() == b"600", "overwritten")
    finally:
        p.invoke("edge", "sudo -n chmod 0644 " + path)
    print("PASS guide drift rejected and preserved")


def cursor():
    data = m.read()
    end = len(m.ACTIONS)
    with tempfile.TemporaryDirectory(dir=p.HOME) as tmp, patch.object(m, "JOURNAL", Path(tmp) / "journal"):
        for index, intent in ((-1, None), (end + 1, None), (True, None), (float(end), None),
                              (end, ["edge", "complete"]), (0, ["edge", "reserve"])):
            m.write(dict(data, index=index, intent=intent))
            try:
                m.transition("resume", data["operation"])
            except ValueError as error:
                need(str(error) == "journal cursor", "unexpected refusal")
            else:
                raise RuntimeError("corrupt journal accepted")
    print("PASS six invalid journal cursors rejected")


def restart():
    def invocation():
        return p.invoke("edge", "systemctl show --property=InvocationID --value solo-entry").stdout.strip()

    previous = invocation()
    p.invoke("edge", "sudo -n systemctl restart solo-entry")
    need(previous and previous != invocation(), "service did not restart")
    before = witness()
    plan = json.loads(sp.check_output([sys.executable, "-Bu", p.HERE / "mini.py", "plan"]))
    need(plan["plan_id"] == m.read()["plan"]["id"] and plan["changes"] == 0 and before == witness(),
         "restart false drift or plan mutated state")
    print("PASS real HAProxy restart and read-only plan changes=0")


def run():
    wrong_marker()
    key = m.preview()["id"]
    need(m.preview()["id"] == key and not m.JOURNAL.exists(), "plan changed")
    print("PASS repeat plan, no operation")
    try:
        m.transition("apply", "0"*64)
    except ValueError as exc:
        need(str(exc) == "PLAN_CHANGED" and not m.JOURNAL.exists(), "stale approval")
    else:
        raise RuntimeError("bad approval")
    print("PASS stale approval refused")
    for i, (node, stage) in enumerate(m.ACTIONS):
        args = ["resume", "--operation", m.read()["operation"]] if i else ["apply", "--approve-plan", key]
        status = sp.run([sys.executable, "-Bu", p.HERE / "mini.py", *args, "--lab-crash", str(i)]).returncode
        need(status == 73, "fault not reached")
        data = m.read()
        need(data["index"] == i and data["intent"] == [node, stage], "missing intent")
        print("PASS crash after effect before journal", i)
        if i == 0:
            claim_race()
    need(m.transition("resume", m.read()["operation"]) == "COMPLETE", "completion")
    cursor()
    restart()
    saved = witness()
    need(m.transition("apply", key) == "NO_OP" and saved == witness(), "repeat changed resources")
    print("PASS NO_OP journal, units, guides, containers and reservations unchanged")
    drift()
    legacy()
    m.verify()
    print("PASS P2")


if __name__ == "__main__":
    run()
