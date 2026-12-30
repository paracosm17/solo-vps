"""Real workstation grants on owned test guests. No production credentials."""
import json
import os
from pathlib import Path
import subprocess
import time

import pair as p
from scripts import operator_autopilot as auto
from v1_checks import bind, CLI, PROFILE
from v1_pair import run

AUTH = auto.AUTHORITY
KEY = p.HOME / "offline-test-owner"
PERMIT = p.HOME / "activate.json"
need = p.lab.require


def command(action=None, *args, expected=0):
    options = [action] if action else []
    proc = subprocess.run([CLI, "autopilot", "--profile", PROFILE, *options, *args],
                          timeout=200, capture_output=True)
    report = json.loads(proc.stdout)
    print(action or "preview", proc.returncode, report["reason_code"], report.get("coverage"))
    need(proc.returncode == report["exit_code"] == expected, "wrong result")
    return report


def disposable_controller():
    root = p.HOME.parent
    if root == Path("/tmp") or (root.parent == Path("/tmp") and (root / ".own-lab").is_file()):
        return True
    # The small three-VM runner stores its disks outside /tmp. Require both
    # the isolated container and its distinct root-owned allocation marker.
    marker = root / ".own-lab"
    return (os.environ.get("SOLO_LAB_SMALL_MINI") == "1"
            and os.environ.get("SOLO_VPS_LAB_ROOT") == str(root)
            and Path("/.dockerenv").is_file() and Path("/.dockerenv").stat().st_uid == 0
            and root.parent == Path.home() and root.name.startswith("solo-p2.")
            and marker.is_file() and not marker.is_symlink() and marker.stat().st_uid == 0
            and p.lab.private(root) == root and AUTH.is_relative_to(Path.home()))


def sign(data, destination):
    if not KEY.exists():
        # Workstation identity belongs to this disposable controller only.
        need(disposable_controller() and not os.path.lexists(AUTH), "not an empty disposable controller")
        p.lab.proof.generate_key(KEY, "disposable-signer")
        AUTH.mkdir(mode=0o700, parents=True)
        (AUTH / "owner.pub").write_bytes(KEY.with_suffix(".pub").read_bytes())
    need((AUTH / "owner.pub").read_bytes() == KEY.with_suffix(".pub").read_bytes(), "signer changed")
    payload = auto.encode(data)
    with destination.open("xb") as grant:
        grant.write(payload)
    with Path(str(destination) + ".sig").open("xb") as signature:
        subprocess.run(["ssh-keygen", "-Y", "sign", "-n", auto.NAMESPACE, "-f", KEY],
                       input=payload, stdout=signature, stderr=subprocess.DEVNULL, check=True)


def exercise():
    bind()
    p.invoke("edge", "set -C; printf 'owner document' >/home/ops/AGENTS.md")
    need(command()["coverage"] == "SIMULATED", "offline")
    ready = command("plan")
    need(ready["preserved_home_on"] == ["ingress"], "missed owner pointer")
    sign(ready["permit"], PERMIT)
    args = ("--permit", PERMIT)
    old = PERMIT.read_bytes()
    PERMIT.write_bytes(old+b" ")
    try:
        need(command("run", *args, expected=2)["reason_code"] == "SIGNATURE_INVALID", "tampering")
    finally:
        PERMIT.write_bytes(old)
    child = os.fork()
    if child == 0:
        def stop(index, phase):
            if (index, phase) == (3, "after"):
                os._exit(73)
        try:
            auto.activate(PROFILE, auto.Grant(PERMIT, auto.ACTIVATE), hook=stop)
        finally:
            os._exit(74)
    need(os.waitpid(child, 0)[1] == 73 << 8, "interruption missed")
    time.sleep(1)
    need(command("status", expected=2)["operation"] == ready["permit"]["operation"], "lost receipt")
    need(command("run", *args)["coverage"] == "RESUMED", "resume failed")
    need(command("run", *args)["coverage"] == "REPEAT", "repeat failed")
    need(run("edge", "cat /home/ops/AGENTS.md") == b"owner document", "owner file changed")
    print("PASS lost response, owner signature, exact resume, no duplicate and preserved pointer")


if __name__ == "__main__":
    exercise()
