"""Check the executor and standby against unrelated unprivileged UIDs."""
import os
import pwd
import subprocess
import time
from unittest.mock import patch

import pair as p
from v1_autopilot import AUTH, KEY, PERMIT, PROFILE, command
from v1_pair import run


def controller():
    p.lab.require(os.geteuid() == 0, "dedicated disposable controller required")
    uid = pwd.getpwnam("nobody")
    for path in (AUTH / "owner.pub", KEY, PERMIT, PROFILE, p.lab.owned(p.work("prod")) / "admin"):
        p.lab.require(path.is_file(), "missing fixture")
        out = subprocess.run(["/usr/bin/test", "-r", path], user=uid.pw_uid, group=uid.pw_gid, extra_groups=[])
        p.lab.require(out.returncode == 1, "foreign executor access")
    print("PASS unrelated controller UID cannot read grant, key, profile or trust root")


def standby():
    with patch.object(p, "NODES", (*p.NODES, "probe")):
        p.login("probe")
        before = run("probe", "cat /proc/sys/kernel/random/boot_id")
        run("probe", "systemd-run --quiet --on-active=2 /usr/bin/systemctl reboot")
        for _ in range(100):
            time.sleep(3)
            try:
                out = p.invoke("probe", "cat /proc/sys/kernel/random/boot_id", check=False, timeout=10)
                if out.returncode == 0 and out.stdout.strip() and out.stdout != before:
                    break
            except (ValueError, subprocess.TimeoutExpired):
                pass
        else:
            raise RuntimeError("spare did not return")
        run("probe", """set -eu
systemctl is-active solo-ingress
test -z "$(ss -Hln 'sport = :443')"
runuser -u nobody -- python3 -IB - <<'PY'
import socket
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
    try:
        sock.connect('/run/solo-vps-private/https.sock')
    except PermissionError:
        pass
    else:
        raise RuntimeError('foreign socket access')
PY""")
        p.login("probe")
    report = command("replacement-status")
    p.lab.require(report["reason_code"] == "REPLACEMENT_READY" and report["changes"] == 0, "private TLS")
    print("PASS new standby boot, admin-only TLS socket, foreign UID denied, no port 443")


if __name__ == "__main__":
    controller()
    standby()
