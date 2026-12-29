"""Replay two historical feed answers in the disposable pair, with real Stable workers."""
import json
import re
import shlex
import subprocess as sp
import sys
import time

import copy_data
import pair as p
import archive_source as history

need = p.lab.require
LEGACY = "dce771cf9cb6c706d14c91189b59390ad33959da"
TOOL = "/opt/solo-lab/tests/lab_guided.py"


def guest(command, data=b""):
    return p.invoke("prod", "set -eu; umask 077\n" + command, data).stdout


def register(recovered):
    pins = {"v0.5.0": LEGACY}
    history.checked(pins)
    state = "state-recovered" if recovered else "state"
    pin = p.lab.output("ssh-keygen", "-lf", str(p.lab.owned(p.work("prod")) / "pins")).split()[1]
    need(re.fullmatch("SHA256:[a-zA-Z0-9+/]{43}", pin), "pin")
    guest(f"""
src="$HOME/reader-old"
if ! test -e "$src"; then
    git -c http.followRedirects=false clone --depth 1 --branch v0.5.0 {history.UPSTREAM} "$src"
    test "$(git -C "$src" rev-parse HEAD)" = {LEGACY}
    {history.local_origin("$src")}
fi
test "$(git -C "$src" rev-parse HEAD)" = {LEGACY}
test -f "$HOME/.ssh/id_ed25519"
export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/{state}"
{history.guest_cli("$src", pins)} register --source "$src" --tag v0.5.0 --commit {LEGACY} \
    --host-public-key /etc/ssh/ssh_host_ed25519_key.pub --confirm-host-key {pin} \
    --connect-host 127.0.0.1 --connect-port 22
""")
    print("PASS registered", state)


def adapter(version):
    need(version in ("4.7.11", "4.7.13"), "historical fixtures only")
    raw = sp.check_output(["git", "show", LEGACY + ":tests/lab_guided.py"], cwd=p.ROOT).decode()
    marker = '    with patch.object(setup_host, "usable_addresses", lab_addresses):'
    need(raw.count(marker) == 1, "unexpected fixture")
    payload = raw.replace(marker, marker + '''
        from scripts import stable_release
        fetch = stable_release.fetch

        def feed(domain, path, *a, **kw):
            if (domain, path) == ("cdn.coollabs.io", "/coolify/versions.json"):
                return {"stable": {"coolify": {"version": "''' + version + '''"}}}
            return fetch(domain, path, *a, **kw)
        stable_release.fetch = feed
        if action == "recover":
            from scripts.solo_vps_cli import main as cli
            return cli(["recover-management", *args])''')
    guest("sudo -n tee " + TOOL + " >/dev/null", payload.encode())


def cli(*args):
    cmd = shlex.join(["sudo", "-n", "/usr/bin/python3", "-IB", TOOL, p.token("prod"), *args])
    result = p.invoke("prod", cmd, check=False)
    if result.returncode:
        (p.lab.owned(p.work("prod")) / "diagnostic").write_bytes(result.stdout + result.stderr)
        code = result.stdout.split(b" ", 1)[0]
        if result.stdout.startswith(b"{"):
            code = json.loads(result.stdout)["reason_code"].encode()
        raise ValueError(code.decode() if re.fullmatch(b"[A-Z_]{2,50}", code) else "private diagnostic")
    return result.stdout


def checkpoint(version):
    if version == "4.7.10":
        copy_data.backup()
        return
    need(version == "4.7.11", "unexpected origin")
    target = p.HOME / "migrated.age"
    if not target.exists():
        if p.invoke("prod", "sudo -n test -d /opt/solo-lab/export-4.7.11", check=False).returncode:
            p.fixture("backup")
        data = guest("sudo -n tar -cf - -C /opt/solo-lab/export-4.7.11 " + " ".join(copy_data.EXPORTS))
        copy_data.check_export(data, version)
        public = p.lab.output("age-keygen", "-y", copy_data.PRIVATE)
        with target.open("xb") as stream:
            sp.run(["age", "-r", public], input=data, stdout=stream, check=True)
    data = sp.check_output(["age", "-d", "-i", copy_data.PRIVATE, target])
    copy_data.check_export(data, version)
    if p.invoke("prod", "sudo -n test -d /opt/solo-lab/postcheck", check=False).returncode:
        guest("sudo -n mkdir -m700 /opt/solo-lab/postcheck && "
              "sudo -n tar -xf - -C /opt/solo-lab/postcheck", data)
    p.fixture("database-check")
    print("PASS external archive plus migrated database check")


def patch(version):
    adapter(version)
    plan = json.loads(cli("stable", "--plan", "--json"))
    need(plan["reason_code"] == "STABLE_PATCH" and plan["target"] == version, "plan")
    print("PLAN", plan["installed"], version, plan["migrations"])
    checkpoint(plan["installed"])
    need(json.loads(cli("stable", "--plan", "--json")) == plan, "changed plan")
    need(cli("stable", "--approve-plan", plan["plan_id"]).startswith(("Coolify " + version + " verified.").encode()),
         "patch not verified")
    need(json.loads(cli("stable", "--plan", "--json"))["reason_code"] == "CURRENT", "stale")
    p.fixture("probe")
    print("PASS", version)


def recover():
    adapter("4.7.11")
    args = ("recover", "--evidence", "/root/evidence11", "--host", p.lab.GUEST)
    plan = json.loads(cli(*args, "--plan", "--json"))
    need(plan["reason_code"] == "RECOVERY_PLAN", "recovery")
    need(cli(*args, "--approve-plan", plan["plan_id"]).startswith(b"RECOVERED"), "re-registration")
    need(cli(*args, "--approve-plan", plan["plan_id"]).startswith(b"REGISTERED"), "repeat")
    print("PASS recovered and repeated")


def cold_clone():
    """Stop the lab guests. Boot a new overlay with a fresh identity and no management guard."""
    p.fixture("probe")
    src = p.lab.owned(p.work("prod"))
    need((p.HOME / "migrated.age").is_file() and not (src/"before.qcow2").exists(), "prerequisites")
    old = guest("cat /etc/machine-id")
    stage = b"""set -eu
umask 077
cd /root
test ! -e evidence11
test ! -e old-management
test -f /var/lib/solo-vps/operation-guard/stable.json
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /var/lib/solo-vps/operation-guard/stable-job.json
install -d -m700 evidence11
for name in setup stable; do
  install -m600 /var/lib/solo-vps/operation-guard/$name.json evidence11/
done
mv /var/lib/solo-vps old-management
install -d -m700 previous-keys
mv /etc/ssh/ssh_host_* previous-keys/
ssh-keygen -A >/dev/null
sshd -t
cp /etc/machine-id previous-keys/
systemd-id128 new > /etc/machine-id
echo SVLAB-READY $(cat /root/.solo-vps-disposable-clean-target) $(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256 | cut -d' ' -f2) >/dev/ttyS0
sync
"""
    guest("test -f ~/.local/share/solo-vps/state/cli/installation.json; sudo -n /bin/bash -s", stage)
    matches = list(p.lab.FINGERPRINT.finditer((src/"serial.log").read_text(errors="replace")))
    need(len(matches) >= 2 and matches[-1][1] == p.token("prod") and matches[-1][2] != matches[0][2], "new pin")
    for node in ("edge", "prod"):
        current = p.lab.owned(p.work(node))
        p.lab.monitor(current, "system_powerdown")
        for _ in range(240):
            if p.lab.stopped(current):
                break
            time.sleep(1)
        need(p.lab.stopped(current), "preserve disks")
    (src/"os.qcow2").rename(src/"before.qcow2")
    (src/"pins").rename(src/"old-pins")
    p.lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", "before.qcow2", "os.qcow2", cwd=src)
    p.launch("prod")
    p.launch("edge")
    for _ in range(120):
        try:
            line = p.lab.output("ssh-keyscan", "-T", "5", "-t", "ed25519", "-p", str(p.port("prod")), "127.0.0.1")
            if line:
                break
        except sp.CalledProcessError:
            pass
        time.sleep(2)
    pin = p.lab.output("ssh-keygen", "-lf", "-", input=line+"\n").split()[1]
    need(pin == matches[-1][2], "console pin")
    (src/"pins").write_text(line+"\n")
    need(old != guest("cat /etc/machine-id"), "machine reuse")
    p.login("prod")
    p.fixture("probe")
    print("PASS cold overlay, new machine, console pin, preserved data")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"archive": lambda: checkpoint("4.7.11"), "clone": cold_clone,
         "register": lambda: register(False), "enrol": lambda: register(True), "recover": recover,
         "first": lambda: patch("4.7.11"), "second": lambda: patch("4.7.13")}[step]()
