"""Switch only the synthetic admin registration between two actual GitHub releases."""
import json
from pathlib import Path
import re
import sys

from v15_control import containers, invoke, need, p

RELEASE = {"v1.3.0": "5e9a9f9278248ae91749f9ef195baa5c59f5a33e", "v1.4.0": "107e740b77fb39691bded23c5b8ce55f9be7f3a6"}
REMOTE = "https://github.com/paracosm17/solo-vps.git"
STATE = "$HOME/.local/share/solo-vps/state/cli/installation.json"


def stage():
    original = next(iter(RELEASE))
    for tag, commit in RELEASE.items():
        need(re.fullmatch(r"v1[.][0-9][.]0", tag) and re.fullmatch("[a-f0-9]{40}", commit), "release identity")
    p.login("prod")
    for tag, expected in RELEASE.items():
        invoke(f"""
if ! test -e "$HOME/{tag}"; then
    git clone -q --depth 1 --branch {tag} -- {REMOTE} "$HOME/{tag}"
fi
test "$(git -C "$HOME/{tag}" rev-parse HEAD)" = {expected}
dirty=$(git -C "$HOME/{tag}" status --porcelain --ignored)
test -z "$dirty"
""")
    pin = p.lab.output("ssh-keygen", "-lf", p.lab.owned(p.work("prod")) / "pins").split()[1]
    need(re.fullmatch("SHA256:[A-Za-z0-9+/]{43}", pin), "pin")
    invoke(f"""
test ! -e "{STATE}"
test -f "$HOME/.ssh/id_ed25519"
"$HOME/{original}/bin/solo-vps" register --source "$HOME/{original}" --tag {original} --commit {RELEASE[original]} \
--host-public-key /etc/ssh/ssh_host_ed25519_key.pub --confirm-host-key {pin} \
--connect-host 127.0.0.1 --connect-port 22
""")
    print("PASS stock pinned administrator and both verified checkout IDs")


def candidate():
    revision = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    need(re.fullmatch("[a-f0-9]{40}", revision), "controller")
    bundle = p.HOME / "candidate.bundle"
    need(bundle.is_file() and not bundle.is_symlink() and bundle.stat().st_size < 64 << 20, "candidate")
    invoke("""
test ! -e "$HOME/admin.bundle"
set -C
trap 'rm -f "$HOME/admin.bundle"' EXIT
cat > "$HOME/admin.bundle"
if ! test -e "$HOME/admin-candidate"; then
    git init -q "$HOME/admin-candidate"
    git -C "$HOME/admin-candidate" remote add origin """ + REMOTE + """
fi
cd "$HOME/admin-candidate"
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
git fetch -q --no-tags "$HOME/admin.bundle" HEAD
test "$(git rev-parse FETCH_HEAD)" = """ + revision + """
git checkout -q --detach FETCH_HEAD
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
""", bundle.read_bytes())
    print("PASS separate administrator tool", revision)


def witness():
    return invoke('cat "' + STATE + '"').stdout


def probe(tag):
    for name in (*RELEASE, "admin-candidate"):
        result = invoke('"$HOME/' + name + '/bin/solo-vps" status --json', check=False)
        doc = json.loads(result.stdout)
        print("read registration with", name, doc["reason_code"])
        need(not result.returncode and doc["reason_code"] == "OK" and doc["freshness"] == "FRESH"
             and doc["source"] == dict(tag=tag, commit=RELEASE[tag], verified=True)
             and not doc["drift"] and doc["checks"]["skipped"] == ["audit"], "registered status")


def run(action, version=None, key=None, expected=None):
    cmd = '"$HOME/admin-candidate/bin/solo-vps" maintenance ' + action + " solo"
    if version:
        need(version in RELEASE, "unverified release")
        cmd += ' --tag ' + version + ' --checkout "$HOME/' + version + '"'
    if key:
        need(re.fullmatch("[0-9a-f]{64}", key), "bad plan")
        cmd += " --restore-tested --exclusive --approve-plan " + key
    result = invoke(cmd, check=False)
    doc = json.loads(result.stdout)
    print(action, "solo", doc["reason_code"], doc.get("changes", "-"))
    need(result.returncode == doc["exit_code"] and doc["reason_code"] == expected, "source decision")
    return doc


def exercise():
    old, new = RELEASE
    original = witness()
    workload = containers()
    run("status", expected="SOURCE_OK")
    probe(old)
    for tag in (new, old):
        previous = witness()
        planned = run("plan", tag, expected="SELECT_SOURCE")
        run("apply", tag, "0"*64, "PLAN_CHANGED")
        need(witness() == previous, "unapproved selection")
        # Ignore most of the reply. Reconstruct the outcome independently.
        run("apply", tag, planned["plan_id"], "SOURCE_SELECTED")
        expected = json.loads(original)
        expected["source"] = str(Path(expected["source"]).with_name(tag))
        expected["release"].update(tag=tag, commit=RELEASE[tag])
        current = witness()
        need(json.loads(current) == expected, "unrelated registration change")
        probe(tag)
        same = run("plan", tag, expected="NO_OP")
        run("apply", tag, same["plan_id"], "NO_OP")
        need(witness() == current, "non-idempotent selection")
    need(witness() == original and containers() == workload, "rollback witness")
    p.fixture("probe")
    print("PASS both tag readers, unchanged workloads and byte-exact registration after rollback")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"stage": stage, "candidate": candidate, "run": exercise}[step]()
