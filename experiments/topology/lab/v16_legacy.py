"""Run the older checkpoint restore separately on a disposable, empty VM."""
import hashlib
import shlex
import subprocess

import v16_pair as q
import v16_target as target
import copy_data as copy


def run(body):
    program = """import os
import sys
from pathlib import Path
os.umask(0o077)
sys.path.insert(0, "/opt/solo-lab/tests")
import lab_guest as test
test.check_guest(sys.argv[1])
sys.path.insert(0, "/root/solo-rebuild")
from scripts import rebuild_fence as fence, coolify_instance_restore as recovery
test.need(Path(recovery.__file__).resolve() == Path("/root/solo-rebuild/scripts/coolify_instance_restore.py"),
          "wrong recovery helper")
""" + body
    q.guest(shlex.join(["python3", "-IB", "-", q.p.token("prod")]), program.encode())


def replay():
    q.owned()
    q.p.login("prod")
    q.p.fixture("empty")
    q.guest("test ! -e /opt/solo-lab/restore && test ! -e /var/lib/solo-vps-rebuild && "
            "test ! -e /var/lib/solo-vps/operation-guard/reservation.json || exit 1")
    candidate = "scripts/coolify_instance_restore.py"
    q.need(hashlib.sha256((q.p.ROOT / candidate).read_bytes()).hexdigest() ==
           q.guest("sha256sum /root/solo-rebuild/" + candidate).stdout.decode().split()[0], "wrong candidate")
    data = subprocess.run(["age", "-d", "-i", copy.PRIVATE, copy.ARCHIVE],
                          capture_output=True, timeout=90, check=True).stdout
    checksum = copy.check_export(data, "4.7.10")
    target.ready()
    target.inbound(True)
    target.outbound(True)
    # Test isolation for this separate exercise. No rebuild operation or
    # registration on this overlay, no reused production or cloud accounts.
    run("""fence.clear()
fence.HOME.mkdir(mode=0o700)
fence.install()""")
    target.closed()
    q.guest("umask 077; mkdir -m700 /opt/solo-lab/restore; "
            "tar --no-same-owner -xf - -C /opt/solo-lab/restore", data)
    run("""fence.verify()
test.restore()
fence.verify()""")
    q.p.login("prod")
    q.guest("docker start coolify-proxy >/dev/null")
    q.p.fixture("proxy", "route", "rebind", "application", "probe")
    q.need(q.guest("sha256sum /opt/solo-lab/uploads/canary").stdout.decode().split()[0] == checksum,
           "restored canary")
    run("fence.verify()")
    target.closed()
    print("PASS separate matching-version recovery, local SSH, owner, 42 rows and upload")
    print("Discard this disposable VM or its test overlay. Never reuse its restored authorization.")


if __name__ == "__main__":
    replay()
