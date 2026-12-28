"""Disposable guest only. The lab owner configures SSH checking before attaching any worker."""
import sys

import pair as p

PAYLOAD = rb'''import os
from pathlib import Path
import re
import sys
sys.path.insert(0, "/opt/solo-lab/tests")
import lab_guest
lab_guest.check_guest(sys.argv[1])
sys.path.insert(0, "/opt/solo-lab/nodes")
from scripts import stable_host as host
import json
import subprocess

need = lab_guest.need
os.umask(0o077)
need(not any(Path(path).exists() for path in (
    "/var/lib/solo-vps/operation-guard/reservation.json", "/data/coolify/.solo-vps-upgrading",
    "/var/lib/solo-vps/operation-guard/ansible-writer.json", "/opt/solo-lab/nodes/strict.yml")),
    "busy or custom override")
lab_guest.probe()
before = host.panel()
need(before["Config"]["Image"].split("@")[0] == "docker.io/coollabsio/coolify:4.7.13", "unqualified release")
mode = sys.argv[2]
setting = b"SSH_HOST_KEY_CHECKING"
original = host.private(host.ENV, 9999)
need(original.endswith(b"\n") and host.ENV.lstat().st_gid == 0, "environment")
if mode == "configure":
    need(not Path("/root/.local/share/solo-nodes/registrations.json").exists()
         and not re.search(rb"(?m)^\s*(?:export\s+)?SSH_HOST_KEY_CHECKING\s*=", original),
         "unexpected owner setup")
    updated = original + setting + b"=enforce\n"
else:
    need(mode == "recreate" and host.exact_env(original, setting) == "enforce", "missing check")
    updated = original


def apply(value):
    need(host.private(host.ENV, 9999) == value, "concurrent change")
    configured = json.loads(host.compose("config", "--format", "json"))["services"]["coolify"]
    expected = "enforce" if value == updated else None
    need(configured["environment"].get(setting.decode()) == expected and
         configured["image"] == before["Config"]["Image"], "unexpected compose")
    host.compose("up", "-d", "--no-deps", "--pull", "never", "--force-recreate",
                 "--wait", "--wait-timeout", "300", "coolify")
    now = host.panel()
    need(now["Id"] != before["Id"] and now["Image"] == before["Image"] and
         host.private(host.ENV, 9999) == value, "unexpected panel")
    files = now["Config"]["Labels"]["com.docker.compose.project.config_files"].split(",")
    need(files == [str(host.SOURCE / key) for key in ("docker-compose.yml", "docker-compose.prod.yml", host.OVERRIDE)],
         "wrong compose selection")
    if expected:
        need([s for s in now["Config"]["Env"] if s.startswith(setting.decode()+"=")]
             == ["SSH_HOST_KEY_CHECKING=enforce"], "missing flag in container")
        php = r"""<?php
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
if (config('constants.coolify.version') !== '4.7.13'
    || config('constants.ssh.host_key_checking') !== 'enforce') exit(2);
echo 'PASS';
"""
        result = subprocess.run([host.DOCKER, "--host", "unix:///var/run/docker.sock", "exec", "-i",
                                 now["Id"], "php"], env=host.CLEAN, input=php.encode(), capture_output=True,
                                timeout=90)
        need(not result.returncode and result.stdout == b"PASS", "runtime mode")
    lab_guest.probe()


if mode == "configure":
    host.atomic(host.ENV, updated, 9999)
try:
    apply(updated)
except Exception:
    if mode == "configure" and host.private(host.ENV, 9999) == updated:
        host.atomic(host.ENV, original, 9999)
        apply(original)
    raise
'''


if __name__ == "__main__":
    action, = sys.argv[1:]
    p.lab.require(action in ("configure", "recreate"), "invalid action")
    p.fixture("probe")
    p.invoke("prod", f"sudo -n /usr/bin/python3 -IB - {p.token('prod')} {action}", PAYLOAD)
    p.fixture("probe", "heartbeat")
    print("PASS lab owner", action, "three Compose files, effective enforcement, application and heartbeat")
