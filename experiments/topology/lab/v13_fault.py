"""Terminate the lab controller on each side of an Ansible service change."""
import argparse
from pathlib import Path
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
                                 exclusive=True, console=True, jobs_paused=True, login_verified=True)
    os.environ["ANSIBLE_PLAYBOOK"] = w.playbook()
    orig = op.play

    def stop(*args):
        if point == "before":
            os._exit(71)
        need(orig(*args) is None, "play")
        if point == "after":
            os._exit(71)

    with patch.object(op, "play", stop):
        need(op.execute(request)["phase"] == op.model.STAGES[action][1], "ack")
        os._exit(71)


def loader_conflict(original, before):
    # Enable only. Never execute the stock ruleset or flush lab firewall state.
    load = link.worker("systemctl show -p LoadState --value nftables.service").stdout.strip()
    need(load in (b"not-found", b"loaded"), "unknown loader")
    missing = load == b"not-found"
    if missing:
        # The minimal Debian image has no nftables package before secure.
        # Keep that initial condition for the actual installation.
        path = "/run/systemd/system/nftables.service"
        unit = b"[Service]\nType=oneshot\nExecStart=/usr/bin/true\n[Install]\nWantedBy=multi-user.target\n"
        link.worker("test ! -e /usr/sbin/nft && test ! -L /usr/sbin/nft || exit 1")
        p.invoke("edge", f"set -Ceu; test ! -L {path}; cat > {path}", unit, root=True)
    else:
        link.worker('state=$(systemctl show -p UnitFileState --value nftables.service); '
                    'test "$state" = disabled; tables=$(nft list tables); test -z "$tables"')
    try:
        if missing:
            link.worker('systemctl daemon-reload; systemctl --runtime enable nftables.service; '
                        'state=$(systemctl show -p UnitFileState --value nftables.service); '
                        'test "$state" = enabled-runtime')
        else:
            link.worker('systemctl enable nftables.service; tables=$(nft list tables); test -z "$tables"')
        link.worker('state=$(systemctl show -p ActiveState --value nftables.service); test "$state" = inactive')
        need(w.approved("secure", original["plan_id"], code=2)["reason_code"] == "EXISTING_FILTER"
             and w.witness() == before, "enabled generic loader")
    finally:
        if missing:
            p.invoke("edge", f"set -eu; cmp - {path}; systemctl --runtime disable nftables.service; "
                     f"rm -f -- {path}; systemctl daemon-reload", unit, root=True)
            link.worker('state=$(systemctl show -p LoadState --value nftables.service); test "$state" = not-found')
        else:
            link.worker("systemctl disable nftables.service")
    print("PASS inactive but enabled loader refused", "temporary unit" if missing else "stock unit")


def interstage():
    """Only on this freshly PREPARED guest. The root session stays available."""
    need(w.call("status")["phase"] == "PREPARED", "worker already sealed")
    before = w.witness()
    original = w.call("secure-plan")
    loader_conflict(original, before)
    key = w.state() / "bootstrap"
    saved = key.with_name("bootstrap.saved")
    need(not saved.exists(), "backup conflict")
    key.rename(saved)
    try:
        p.lab.proof.generate_key(key, "disposable-unapproved")
        need(w.approved("secure", original["plan_id"], code=2)["reason_code"] == "BOOTSTRAP_KEY"
             and w.witness() == before, "different bootstrap key")
    finally:
        key.unlink(missing_ok=True)
        Path(str(key) + ".pub").unlink(missing_ok=True)
        saved.rename(key)
    print("PASS distinct valid bootstrap key refused before claim")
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


def inject(action, point):
    before = w.call(action + "-plan")
    need(before["changes"] == 1, "initial state")
    existing = set(w.state().iterdir())
    observed = subprocess.run([sys.executable, "-B", __file__, action, point, before["plan_id"]],
                              timeout=2800, capture_output=True)
    need(observed.returncode == 71, "injection")
    for path in set(w.state().iterdir()) - existing:
        need(path.name.startswith("tmp") and path.is_dir() and not path.is_symlink(), "foreign artifact")
        # Only temporary directories created by the cut-off controller in our private guest folder.
        import shutil
        shutil.rmtree(path)
    return before


def restart():
    boot = p.invoke("edge", "cat /proc/sys/kernel/random/boot_id").stdout
    p.invoke("edge", "sudo -n systemctl reboot", check=False)
    for _ in range(90):
        time.sleep(2)
        now = p.invoke("edge", "systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                       check=False)
        if not now.returncode and now.stdout and now.stdout != boot:
            return
    raise RuntimeError("boot")


def harden():
    before = inject("secure", "after")
    need(w.call("status", code=2)["pending"] == "secure", "missing operation")
    p.login("edge")
    restart()
    held = w.witness()
    link.worker('ids=$(docker ps -aq); volumes=$(docker volume ls -q); test -z "$ids"; test -z "$volumes"')
    try:
        link.worker("systemctl stop docker.socket docker.service")
        need(w.call("secure-plan", code=2)["reason_code"] == "CHECK_DOCKER_INSTALL"
             and w.witness() == held, "partial daemon state")
    finally:
        from scripts import worker_model as model, worker_filter
        import json
        import hashlib
        files = model.files(json.loads((w.state() / "worker.json").read_text()))
        checks = " ".join(hashlib.sha256(files[name].encode()).hexdigest()
                          for name in (*worker_filter.SERVICES, "inbound.nft"))
        p.invoke("edge", "sudo -n python3 -IB - " + checks + " && sudo -n systemctl start docker.service",
                 (p.ROOT / "scripts/worker_filter.py").read_bytes())
    print("PASS stopped Docker refused, policy rechecked before isolated operator restart")
    fresh = w.call("secure-plan")
    need(fresh["reason_code"] == "RESUME" and fresh["plan_id"] != before["plan_id"], "secure retry")
    w.stage("secure")
    key = w.state() / "bootstrap"
    key.unlink()
    need(w.call("secure-plan")["reason_code"] == "NO_OP", "completed host must not require bootstrap")
    print("PASS secure replay after lost play response, no bootstrap copy required after READY")


def override():
    w.stage("pause")
    before = inject("unpause", "before")
    restart()
    link.login(False)
    held = w.witness()
    fresh = w.call("unpause-plan")
    need(fresh["reason_code"] == "RESUME" and fresh["plan_id"] != before["plan_id"], "claim not held")
    folder = "/etc/systemd/system/solo-worker-ssh.service.d"
    path = folder + "/test-drift.conf"
    data = "[Service]\nRestartSec=97\n"
    link.worker(f"mkdir -m755 {folder}")
    try:
        p.invoke("edge", f"sudo -n tee {path} >/dev/null && sudo -n systemctl daemon-reload", data.encode())
        need(w.approved("unpause", fresh["plan_id"], code=2)["reason_code"] == "SERVICE_DRIFT",
             "foreign unit accepted")
        need(w.witness() == held, "claim changed")
        link.login(False)
    finally:
        need(link.worker(f"cat {path}").stdout == data.encode(), "foreign change during test")
        link.worker(f"rm -- {path}; rmdir {folder}; systemctl daemon-reload")
    w.stage("unpause")
    link.login(True)
    print("PASS foreign overlay prevented unpause and left socket closed")


def interrupt(point):
    before = inject("pause", point)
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
        restart()
        fresh = w.call("pause-plan")
        need(fresh["reason_code"] == "RESUME" and fresh["plan_id"] != before["plan_id"], "fresh approval")
        need(w.approved("pause", before["plan_id"], code=2)["reason_code"] == "PLAN_CHANGED", "old approval")
        need(w.approved("pause", fresh["plan_id"])["phase"] == "PAUSED", "resume")
    link.login(False)
    w.stage("unpause")
    link.login(True)
    print("PASS controlled interruption", point)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] in ("pause", "unpause", "secure") and len(sys.argv[3]) == 64:
        run(*sys.argv[1:])
    else:
        for case in sys.argv[1:]:
            if case in ("interstage", "harden", "override"):
                {"interstage": interstage, "harden": harden, "override": override}[case]()
                continue
            need(case in ("before", "after", "ack"), "unknown injection")
            interrupt(case)
