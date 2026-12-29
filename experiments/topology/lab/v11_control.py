"""Test-only controller. Existing signed-image pair, private keys and data only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import tempfile

import pair as p
from archive_source import checked, local_origin
from v11_history import LEGACY, guest, need
from scripts import operator_custody as custody
from scripts.existing_common import digest, encode, save

V1 = "c561fe1a6f9491dfa4690eead37638ac890107b1"
REPO = "https://github.com/smisla-net/solo-vps.git"
LAB = p.HOME.parent
BUNDLE = LAB / "candidate.bundle"


def head():
    sha = p.lab.output("git", "bundle", "list-heads", BUNDLE, "HEAD", cwd=p.ROOT).split()[0]
    need(re.fullmatch("[0-9a-f]{40}", sha), "pin")
    return sha


def upload():
    checked({"v1.0.0": V1})
    rev = head()
    print("Testing", rev)
    guest(f"""base="$HOME/lab-{rev}"
if test ! -d "$base"; then
    cat > "$HOME/in-{rev}.bundle"
    git init -q "$base"
    git -C "$base" fetch -q "$HOME/in-{rev}.bundle" HEAD
    git -C "$base" checkout --detach -q FETCH_HEAD
    git -C "$base" remote add origin {REPO}
    test "$(git -C "$base" rev-parse HEAD)" = {rev}
    sudo -n bash -ec 'umask 077; git init -q /root/lab-{rev}
    cd /root/lab-{rev}
    git fetch -q /home/ops/in-{rev}.bundle HEAD
    git checkout -q --detach FETCH_HEAD
    git remote add origin {REPO}
    test "$(git rev-parse HEAD)" = {rev}'
fi
if test ! -d "$HOME/reader-1"; then
    git -c http.followRedirects=false clone --depth 1 --branch v1.0.0 {REPO} "$HOME/reader-1"
    test "$(git -C "$HOME/reader-1" rev-parse HEAD)" = {V1}
    {local_origin("$HOME/reader-1")}
fi
test "$(git -C "$HOME/reader-1" rev-parse HEAD)" = {V1}
sudo -n env DEBIAN_FRONTEND=noninteractive apt-get -qq -y --no-install-recommends install age restic sqlite3
""", BUNDLE.read_bytes())
    print("PASS root, admin and v1 checkouts")


def cli(*args, root=False, expected=0):
    program = ("/root/" if root else "/home/ops/") + "lab-" + head() + "/bin/solo-vps"
    cmd = shlex.join((["sudo", "-n"] if root else []) + [program, *map(str, args)])
    proc = p.invoke("prod", cmd, check=False)
    if not proc.stdout.startswith(b"{"):
        (p.lab.owned(p.work("prod"))/"diagnostic").write_bytes(proc.stderr)
        raise ValueError("No public JSON, private diagnostic")
    result = json.loads(proc.stdout)
    code = result["reason_code"]
    need(re.fullmatch("[A-Z_]{2,50}", code), "not a public code")
    print(args[0], args[1], code)
    need(proc.returncode == expected, code)
    return result


def witnesses():
    rows = guest("""set -o pipefail\ncd ~/.local/share/solo-vps
for d in state/cli state-recovered/cli config /var/lib/solo-vps/operation-guard; do
    sudo -n find "$d" -type f -printf '%p %m %U %G %i %T@\\n' -exec sha256sum '{}' + | LC_ALL=C sort
done
ids=$(sudo -n docker ps -q)
test -n "$ids"
sudo -n docker inspect --format '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.RestartCount}}' $ids|LC_ALL=C sort""")
    need(all(value in rows for value in (b"/coolify ", b"/solo-lab-app ", b"recovered.json",
                                         b"stable.json", b"state/cli/installation.json",
                                         b"state-recovered/cli/installation.json", b"config/config.yml")), "witnesses")
    return hashlib.sha256(rows).digest()


def compare():
    before = witnesses()
    for source in ("reader-old", "reader-1", "lab-" + head()):
        status = json.loads(guest(f"""export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"
"$HOME/{source}/bin/solo-vps" status --json"""))
        need(status["reason_code"] == "OK" and status["channel"] == "stable" and not status["drift"]
             and status["freshness"] == "FRESH" and status["coolify"]["observed"] == "4.7.13"
             and status["reservation"] == "empty" and status["pending_phase"] is None
             and status["source"]["commit"] == LEGACY, "status")
        print("PASS status", source[:9], status["coolify"]["observed"], status["traefik"]["observed"],
              len(status["checks"]["passed"]))
    need(before == witnesses(), "read wrote state")


def capture():
    before = witnesses()
    key = p.HOME/"copy.agekey"
    recipient = p.lab.output("age-keygen", "-y", key)
    output = "/root/solo-custody/" + head() + ".age"
    with tempfile.TemporaryDirectory(dir=p.HOME) as tmp:
        checkout = Path(tmp)/"release"
        p.lab.run("git", "clone", "--quiet", "--no-hardlinks", p.ROOT, checkout, capture_output=True)
        p.lab.run("git", "checkout", "-q", "--detach", LEGACY, cwd=checkout)
        need(p.lab.output("git", "rev-parse", "--is-shallow-repository", cwd=checkout) == "false", "full bundle")
        bundle = sp.check_output(["git", "bundle", "create", "-", "HEAD"], cwd=checkout)
    guest(f"""sudo -n bash -ec 'umask 077
mkdir -p /root/solo-custody /root/material/sources
cat > /root/material/sources/{LEGACY}.bundle
echo "{{\\"root_commit\\":\\"{LEGACY}\\",\\"ansible_core\\":\\"2.21.4\\"}}" >/root/material/toolchain.json'""",
          bundle)
    args = ("custody", "collect", "--material", "/root/material", "--admin", "ops", "--recipient", recipient,
            "--archive", output, "--stable", "/root/solo-vps", "--paused")
    result = cli(*args, root=True)
    need(result["version"] == "4.7.13" and before == witnesses(), "collect")
    encrypted = guest("sudo -n cat " + output)
    need(result["sha256"] == digest(encrypted), "transfer")
    exercise = p.HOME/head()
    exercise.mkdir(mode=0o700)
    incoming = exercise/"capture.age"
    save(incoming, encrypted)
    password = exercise/"restic-password"
    save(password, os.urandom(32).hex().encode())
    repo = exercise/"independent"
    restic = ["restic", "--no-cache", "-p", password, "-r", repo]
    p.lab.run(*restic, "init", capture_output=True)
    p.lab.run(*restic, "backup", incoming, capture_output=True)
    snapshot, = json.loads(sp.check_output([*restic, "snapshots", "--json"]))
    need(re.fullmatch("[a-f0-9]{64}", snapshot["id"]), "snapshot")
    incoming.unlink()
    guest("sudo -n unlink " + output)
    isolated = exercise/"isolated"
    p.lab.run(*restic, "restore", snapshot["id"], "--target", isolated, capture_output=True)
    restored = isolated/incoming.relative_to("/")
    stage = exercise/"solo-custody"
    stage.mkdir(mode=0o700)
    save(stage/"external.age", restored.read_bytes())
    tree = stage/"restored"
    report = custody.restore(stage/"external.age", key, result["sha256"], tree)
    need(report["tree_sha256"] == result["tree_sha256"], "tree mismatch")
    offline = exercise/"offline"
    p.lab.run("git", "init", "-q", offline)
    source = tree/"sources"/(LEGACY+".bundle")
    p.lab.run("git", "bundle", "verify", source, cwd=offline, capture_output=True)
    p.lab.run("git", "fetch", "-q", source, "HEAD", cwd=offline)
    p.lab.run("git", "fsck", "--full", "--no-dangling", cwd=offline, capture_output=True)
    p.lab.run("git", "checkout", "-q", "--detach", "FETCH_HEAD", cwd=offline)
    need(p.lab.output("git", "rev-parse", "HEAD", cwd=offline) == LEGACY, "offline source")
    need(before == witnesses(), "live state drift")
    print("PASS archived off-guest and restored exact restic snapshot, age, verified offline Git and state")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"upload": upload, "compare": compare, "capture": capture}[step]()
