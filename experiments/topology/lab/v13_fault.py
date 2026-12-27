"""Terminate the lab controller on each side of an Ansible service change."""
import argparse
import os
import subprocess
import sys
import time
from unittest.mock import patch

import pair as p
import v13_worker as w
import v13_network as link
from scripts import operator_worker as op

need = p.lab.require


def run(action, point, plan):
    # A separate process owns the controller directory lock. Terminate before
    # the play, after its success, or just after the durable host commit.
    request = argparse.Namespace(action=action, state=w.state(), lab=True, approve_plan=plan,
                                 exclusive=True, console=True, jobs_paused=True)
    os.environ["ANSIBLE_PLAYBOOK"] = str(p.HOME.parent / "tools/bin/ansible-playbook")
    orig = op.play

    def stop(*args):
        if point == "before":
            os._exit(71)
        need(orig(*args) is None, "play")
        if point == "after":
            os._exit(71)

    with patch.object(op, "play", stop):
        need(op.execute(request)["phase"] == "PAUSED", "ack")
        os._exit(71)


def interstage():
    """Only on this freshly PREPARED guest. The root session stays available."""
    need(w.call("status")["phase"] == "PREPARED", "worker already sealed")
    before = w.witness()
    original = w.call("secure-plan")
    for path, payload, code in (
        ("/etc/ssh/sshd_config.d/99-foreign.conf",
         b"Match User root\n    PermitRootLogin yes\n", "UNSUPPORTED_SSH"),
        ("/etc/solo-vps-worker", b"foreign\n", "DEDICATED_HOST_REQUIRED"),
    ):
        p.invoke("edge", f"set -Ceu; umask 077; cat > {path}", payload, root=True)
        try:
            need(w.approved("secure", original["plan_id"], code=2)["reason_code"] == code, "unexpected drift")
            need(p.invoke("edge", f"cat {path}", root=True).stdout == payload
                 and w.witness() == before, "claim or foreign file modified")
        finally:
            if p.invoke("edge", f"cat {path}", root=True).stdout == payload:
                p.invoke("edge", f"rm -- {path}", root=True)
    need(w.call("secure-plan")["plan_id"] == original["plan_id"], "clean result")
    print("PASS foreign SSH directive and occupied service path both refused before claim")


def interrupt(point):
    before = w.call("pause-plan")
    need(before["changes"] == 1, "initial state")
    existing = set(w.state().iterdir())
    observed = subprocess.run([sys.executable, "-B", __file__, "pause", point, before["plan_id"]],
                              timeout=180, capture_output=True)
    need(observed.returncode == 71, "injection")
    for path in set(w.state().iterdir()) - existing:
        need(path.name.startswith("tmp") and path.is_dir() and not path.is_symlink(), "foreign artifact")
        # Only temporary directories created by the cut-off controller in our private guest folder.
        import shutil
        shutil.rmtree(path)
    held = w.witness()
    if point == "ack":
        need(w.call("status")["phase"] == "PAUSED", "missing final commit")
        need(w.approved("pause", before["plan_id"])["reason_code"] == "NO_OP" and w.witness() == held, "ack")
    else:
        need(w.call("status", code=2)["pending"] == "pause", "lost intent")
        need(w.call("pause-plan", code=2)["reason_code"] == "REBOOT_REQUIRED", "same boot")
        need(w.call("retire-plan", code=2)["reason_code"] == "OPERATION_PENDING" and w.witness() == held,
             "different writer")
        link.login(point == "before")
        boot = p.invoke("edge", "cat /proc/sys/kernel/random/boot_id").stdout
        p.invoke("edge", "sudo -n systemctl reboot", check=False)
        for _ in range(90):
            time.sleep(2)
            now = p.invoke("edge", "systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                           check=False)
            if not now.returncode and now.stdout and now.stdout != boot:
                break
        else:
            raise RuntimeError("boot")
        fresh = w.call("pause-plan")
        need(fresh["reason_code"] == "RESUME" and fresh["plan_id"] != before["plan_id"], "fresh approval")
        need(w.approved("pause", before["plan_id"], code=2)["reason_code"] == "PLAN_CHANGED", "old approval")
        need(w.approved("pause", fresh["plan_id"])["phase"] == "PAUSED", "resume")
    link.login(False)
    w.stage("unpause")
    link.login(True)
    print("PASS controlled interruption", point)


if __name__ == "__main__":
    if sys.argv[1:2] == ["pause"]:
        run(*sys.argv[1:])
    else:
        for case in sys.argv[1:]:
            if case == "interstage":
                interstage()
                continue
            need(case in ("before", "after", "ack"), "unknown injection")
            interrupt(case)
