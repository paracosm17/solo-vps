"""Interactive 26.04 baseline on one private, serial-pinned KVM guest."""
import json
import sys

import pair as p
from scripts.solo_lab_platform import wizard_dialogue

need = p.lab.require
ROOT = "prod"


def install():
    bundle = p.HOME / "controller.bundle"
    heads = p.lab.output("git", "bundle", "list-heads", bundle, cwd=p.ROOT).splitlines()
    need(len(heads) == 1 and heads[0].endswith(" HEAD"), "expected a single lab HEAD")
    p.BASE = heads[0].split()[0]
    print("Installing", p.BASE)
    p.pin(ROOT)
    p.invoke(ROOT, '. /etc/os-release; test "$ID:$VERSION_ID" = ubuntu:26.04', root=True)
    p.source(bundle)


def wizard(stage):
    w = p.lab.owned(p.work(ROOT))
    public = (w / "admin.pub").read_text().strip()
    root = stage in ("prepare", "secure")
    user, key = ("root", "bootstrap") if root else ("ops", "admin")
    prompts, expected, resume = {
        "prepare": ([("Public VPS IPv4", p.lab.GUEST), ("New administrator name", "ops"),
                     ("Dashboard DNS name", "panel.solo.test"), ("Paste the public line", public),
                     ("Type INSTALL ", "INSTALL"), ("Type RECOVERY ", "")], "PAUSED", "PROVE_WORKSTATION_LOGIN"),
        "secure": ([("Type RECOVERY ", "RECOVERY"), ("Type SECURE ", "SECURE")], "SSH policy verified", None),
        "platform": ([("Type COOLIFY ", "COOLIFY"), ("Type VERIFY ", "")], "PAUSED", "VERIFY_DASHBOARD"),
        "verify": ([("Type VERIFY ", "VERIFY")], "Dashboard ready", "OPEN_DASHBOARD"),
    }[stage]
    p.invoke(ROOT, "true", root=root)
    cmd = ("" if root else "sudo -n ") + "/usr/bin/python3 -IBu /opt/solo-lab/tests/lab_guided.py " + p.token(ROOT) + " wizard"
    ssh = ["ssh", "-F", "/dev/null", "-p", str(p.port(ROOT)), "-oBatchMode=yes", "-oIdentitiesOnly=yes",
           "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
           "-oUserKnownHostsFile=" + str(w / "pins"), "-oConnectTimeout=10", "-i", str(w / key),
           user + "@127.0.0.1", cmd]
    wizard_dialogue(ssh, prompts, expected, 2 if expected == "PAUSED" else 0)
    if resume:
        check = json.loads(p.invoke(ROOT, cmd + " --check --json", root=root).stdout)
        need(check["read_only"] and check["next_action"] == resume, "wrong continuation")
    if stage == "prepare":
        p.invoke(ROOT, 'sudo -n true && test "$(id -un)" = ops')
    else:
        p.login(ROOT)
    print("PASS interactive wizard", stage)


def replay(targets=("audit", "platform")):
    witness = """sudo -n docker inspect -f '{{.Id}} {{.RestartCount}} {{.State.StartedAt}}' \
coolify coolify-db coolify-redis coolify-proxy coolify-sentinel"""
    p.fixture("probe", "heartbeat")
    before = p.invoke(ROOT, witness).stdout
    need(len(before.splitlines()) == 5, "panel inventory")
    for target in targets:
        out = p.invoke(ROOT, "cd /home/ops/solo-vps && make " + target, timeout=1800)
        matches = list(p.lab.proof.RECAP_RE.finditer(out.stdout.decode()))
        need(matches and all(all(int(row[k]) == 0 for k in ("failed", "unreachable", "changed")) for row in matches),
             "unexpected changes or missing play " + target)
        print("PASS", target, len(matches), "recaps, changed=0")
    need(p.invoke(ROOT, witness).stdout == before, "changed platform")
    p.fixture("probe", "heartbeat")
    print("PASS unchanged platform identity and start times")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        if step == "boot":
            base, _ = p.lab.image(p.HOME, "26.04")
            p.start(ROOT, base)
        elif step == "source":
            install()
        elif step == "onboard":
            p.fixture("owner", "proxy", "route", "sentinel", "application")
        elif step == "replay":
            replay()
        elif step == "baseline":
            replay(("bootstrap", "verify", "audit"))
        else:
            wizard(step)
