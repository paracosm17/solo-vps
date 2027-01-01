"""One additional upstream patch on an isolated, already restored Stable guest."""
import hashlib
import json
import os
import re
import sys

from experiments.topology.lab.v22_agent import ROOT, revision
from experiments.topology.lab.v22_history import FEED, MARK, TOOL
from experiments.topology.lab.v22_updates import verified_archive
from scripts import solo_lab as lab
from scripts.solo_lab_platform import Guest

need = lab.require
COMMIT = "cd400c4d1364390b203de10fed508b63a067990b"
IMAGE = "sha256:2a6d994513284cae8b5d8a07ae02f981d78fd286e096a0157a2fd38e482191f4"


def exact(plan):
    key = plan.get("plan_id")
    need(plan.get("reason_code") == "STABLE_PATCH" and plan.get("installed") == "4.7.11"
         and plan.get("target") == "4.7.13" and plan.get("commit") == COMMIT
         and plan.get("digest") == IMAGE and type(plan.get("migrations")) is int
         and plan["migrations"] == 0 and isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key),
         "Expected the checked 4.7.11 to 4.7.13 pair")
    return key


def check_replacement(guest, sha):
    where = guest.work
    need((where / "commit").read_text() == sha and lab.ID.fullmatch(guest.token)
         and (where / "stable-verified").read_text().strip() == "4.7.11", "Expected a 4.7.11 replacement")
    folder = lab.private(lab.private(guest.root / "results") / guest.token)
    journal = (folder / "lab.jsonl").read_bytes()
    rows = [json.loads(s) for s in journal.splitlines()]
    need([r["step"] for r in rows] == ["boot", "restore-stable", "test-replay", "test-reboot", "test-postcheck"]
         and all(lab.matches_system(r, guest.version) and r["guided_commit"] == sha for r in rows[1:]),
         "Require a complete recovered guest before the follow-up")
    return dict(archive_sha256=verified_archive(guest, sha, rows[-1]),
                history_sha256=hashlib.sha256(journal).hexdigest())


def advance_feed(guest):
    guest.stamp()
    original = (ROOT / "tests/lab_guided.py").read_text()
    need(original.count(MARK) == 1 and FEED.count("4.7.11") == 1, "Historical wrapper changed")
    old = original.replace(MARK, MARK + FEED).encode()
    updated = original.replace(MARK, MARK + FEED.replace("4.7.11", "4.7.13")).encode()
    compile(updated, TOOL, "exec")
    current = guest.ssh(f"sudo -n test ! -L {TOOL} && sudo -n sha256sum {TOOL}").split()[0]
    before, after = (hashlib.sha256(v).hexdigest() for v in (old, updated))
    need(current in (before, after), "Unexpected lab wrapper")
    if current == before:
        guest.transfer(f"""set -eu
sudo -n test ! -L {TOOL}
sudo -n test ! -e {TOOL}.next
sudo -n test ! -L {TOOL}.next
echo '{before}  {TOOL}' | sudo -n sha256sum -c - >/dev/null
sudo -n install -m600 /dev/stdin {TOOL}.next
echo '{after}  {TOOL}.next' | sudo -n sha256sum -c - >/dev/null
sudo -n mv -T {TOOL}.next {TOOL}""", updated)
    need(guest.ssh("sudo -n sha256sum " + TOOL).split()[0] == after, "Lab feed mismatch")


def save(path, data):
    with path.open("x") as out:
        json.dump(data, out, sort_keys=True, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def exercise(guest):
    sha = revision()
    mark = guest.work / "followup-attempt"
    need(not os.path.lexists(mark), "Inspect the recorded attempt before disposal")
    witness = check_replacement(guest, sha)
    folder = lab.private(lab.private(guest.root / "results") / guest.token)
    receipt = folder / "followup.json"
    need(not os.path.lexists(receipt), "Existing result")
    guest.stamp()
    guest.check_app()
    advance_feed(guest)
    key = exact(json.loads(guest.stable_cli("--plan", "--json")))
    print("PASS 4.7.13 commit, image, zero added migration files and decrypted replacement copy", flush=True)
    need(check_replacement(guest, sha) == witness, "Different postcheck or backup")
    intent = dict(witness, **lab.system_field(guest.version), guided_commit=sha, plan_id=key, installed="4.7.11",
                  target="4.7.13", commit=COMMIT, digest=IMAGE, added_migration_files=0)
    save(mark, intent)
    need(guest.stable_cli("--approve-plan", key).startswith("Coolify 4.7.13 verified."), "Patch incomplete")
    for reboot in (False, True):
        if reboot:
            guest.reboot()
            guest.stable_replay()
        live = json.loads(guest.stable_cli("--plan", "--json"))
        need(live.get("reason_code") == "CURRENT" and live.get("installed") == "4.7.13",
             "Recovered server patch drift")
        guest.check_app()
        print("PASS recovered 4.7.13 CURRENT, reboot", reboot, flush=True)
    guest.ssh("cd /home/ops/solo-vps && make verify-coolify verify audit", timeout=1200)
    need(check_replacement(guest, sha) == witness, "Different evidence after patch")
    save(receipt, dict(intent, before_reboot="CURRENT", after_reboot="CURRENT", audit="PASS"))
    (guest.work / "stable-verified").write_text("4.7.13\n")
    lab.evidence(guest.root, "recovered-stable-4.7.13")
    print("PASS verified recovered 4.7.13, reboot and audit", flush=True)


if __name__ == "__main__":
    need(not sys.flags.optimize and os.getuid() == os.geteuid() != 0 and os.environ.get("LAB"), "Lab only")
    os.environ["SOLO_VPS_LAB_ROOT"] = os.environ["LAB"]
    with lab.lab() as root:
        need((root / ".own-lab").is_file() and root.name.startswith("solo-p2."), "Missing lab marker")
        exercise(Guest(root))
