"""Check 1.2 role templates with an isolated, unprivileged 2.0 reader on a lab VM."""
import json
import shlex
import subprocess as sp
import sys

import pair as p
from v20_journey import need, orientation

ORIGINAL = "a9beb0f2e3b93c93a0e863eb6047ae3a32d6832d"
# Only public, pinned inputs reach this disposable guest. The historical
# generator and the current reader both run as nobody, without site packages.
GENERATE = r"""
from pathlib import Path
import json, sys
sys.path.insert(0, sys.argv[1])
from scripts import agent_guide, operator_notes
role = sys.argv[2]
files = (operator_notes.files(role.removeprefix("external-"))
         if role.startswith("external-") else agent_guide.notes(role))
print(json.dumps({name: content.decode() for name, content in files.items()}))
"""

BUILD = r"""
from pathlib import Path
import json, sys
folder = Path(sys.argv[1])
files = json.load(sys.stdin)
names = {"AGENTS.md", "INFRA.md"}
if set(files) not in (names, names | {".fleet-guide-v1"}):
    raise SystemExit(1)
for name, value in files.items():
    if not 0 < len(value.encode()) <= 8192:
        raise SystemExit(1)
    with (folder / name).open("x") as target:
        target.write(value)
"""

READ = r"""
set -euo pipefail
test "$(readlink /proc/self/ns/mnt)" != "$3"
test "$(readlink /proc/self/ns/net)" != "$4"
mount --bind "$2" /etc/solo-vps
mount -o remount,bind,ro,nosuid,nodev,noexec /etc/solo-vps
exec setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs \
    env -i PATH=/usr/bin:/bin HOME=/nonexistent LANG=C.UTF-8 \
    /usr/bin/python3 -ISB "$1/bin/solo-vps" agent --here
"""
CHECK = r"""
set -euo pipefail
umask 022
cd /
test "$(id -u)" = 0
test "$(id -u nobody)" = 65534
test -d /etc/solo-vps && test ! -L /etc/solo-vps
mnt=$(readlink /proc/self/ns/mnt)
net=$(readlink /proc/self/ns/net)
before=$(sha256sum /etc/solo-vps/{AGENTS,INFRA}.md)
stage=$(mktemp -d /opt/solo-legacy.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
tar --ignore-zeros --no-same-owner --no-same-permissions -xf - -C "$stage"
chmod 0755 "$stage"
check_one() {
    local status=0
    unshare --mount --propagation private --net -- /bin/bash -c "$1" \
        lab "$stage/current" "$stage/sample" "$mnt" "$net" || status=$?
    test "$status" = "$2"
    test "$(sha256sum /etc/solo-vps/{AGENTS,INFRA}.md)" = "$before"
}
for role in external-edge external-origin ingress prod standby; do
    mkdir "$stage/sample"
    setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs \
        env -i PATH=/usr/bin:/bin HOME=/nonexistent LANG=C.UTF-8 \
        /usr/bin/python3 -ISB -c "$2" "$stage/previous" "$role" |
        /usr/bin/python3 -ISB -c "$3" "$stage/sample"
    check_one "$1" 0
    cp "$stage/sample/INFRA.md" "$stage/original-$role"
    printf 'altered\n' >> "$stage/sample/INFRA.md"
    check_one "$1" 2
    mv "$stage/sample/INFRA.md" "$stage/changed-$role"
    ln -s "$stage/original-$role" "$stage/sample/INFRA.md"
    check_one "$1" 2
    mv "$stage/sample" "$stage/checked-$role"
done
for role in ingress prod standby; do
    mkdir "$stage/sample"
    cp "$stage/checked-$role/AGENTS.md" "$stage/sample/"
    cp "$stage/original-$role" "$stage/sample/INFRA.md"
    check_one "$1" 0
    cp "$stage/checked-external-edge/.fleet-guide-v1" "$stage/sample/"
    check_one "$1" 2
    mv "$stage/sample" "$stage/mixed-$role"
done
"""


def run():
    current = sp.check_output(["git", "archive", "--prefix=current/", "HEAD", "scripts", "bin/solo-vps",
                               "config", "templates", "ansible"], cwd=p.ROOT, timeout=30)
    previous = sp.check_output(["git", "archive", "--prefix=previous/", ORIGINAL, "scripts"],
                               cwd=p.ROOT, timeout=30)
    command = shlex.join(["sudo", "-n", "/bin/bash", "-c", CHECK, "legacy", READ, GENERATE, BUILD])
    out = p.invoke("prod", command, current + previous, timeout=75)
    lines = out.stdout.splitlines()
    need(len(lines) == 21, "unexpected guide output")
    for offset, role in enumerate(("external-edge", "external-origin", "ingress", "prod", "standby")):
        good, changed, linked = lines[3*offset:3*offset+3]
        doc = orientation(good, "LOCAL_GUIDE")
        external = role.startswith("external-")
        need(doc["role"] == role and doc["task"] == ("existing" if external else "mini")
             and doc["owner"] == ("EXTERNAL_OPERATOR" if external else "MINI_OWNER")
             and doc["guide_release"] == ("v1.1.0" if external else "v1.0.0"), "wrong legacy role")
        for line in (changed, linked):
            stop = json.loads(line)
            need(stop["reason_code"] == "GUIDE_CONFLICT" and stop["request_ok"] is False and stop["exit_code"] == 2
                 and stop["authority"] == "NONE" and "role" not in stop and "altered" not in line.decode(),
                 "invalid guide accepted")
        print("PASS historical role template", role, "and two refusals")
    for offset, role in enumerate(("ingress", "prod", "standby")):
        good, mixed = lines[15+offset*2:17+offset*2]
        need(orientation(good, "LOCAL_GUIDE")["role"] == role, "missing positive control")
        stop = json.loads(mixed)
        need(stop["reason_code"] == "GUIDE_CONFLICT" and stop["request_ok"] is False and stop["exit_code"] == 2
             and stop["authority"] == "NONE" and "role" not in stop, "mixed ownership")
        print("PASS external marker conflicts with", role)


if __name__ == "__main__":
    need(len(sys.argv) == 1 and not sys.flags.optimize, "unexpected arguments")
    run()
