"""One disposable Ubuntu guest. Keep the setup tree separate from later controllers."""
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import time

import copy_data
import pair as p
import v11_history as history

BASELINE = "107e740b77fb39691bded23c5b8ce55f9be7f3a6"
need = p.lab.require
PIN = "/etc/apt/preferences.d/solo-lab-engine"
PREFERENCE = """Package: docker-ce docker-ce-cli docker-ce-rootless-extras
Pin: version 5:29.10.1-1~ubuntu.24.04~noble
Pin-Priority: 990
"""
PROBE = "/opt/solo-lab/tests/v15_probe.py"


def invoke(command, data=b"", root=False, check=True):
    return p.invoke("prod", "set -eu; umask 077\n" + command, data, root=root, check=check)


def prepare():
    p.BASE = BASELINE
    p.pin("prod")
    result = invoke("df -h /; free -h; test ! -e " + PIN + "; test ! -e /var/lib/docker", root=True)
    print(result.stdout.decode())
    p.source(p.HOME / "controller.bundle")
    invoke("set -C; cat > " + PIN, PREFERENCE.encode(), root=True)
    print("PASS isolated Docker version preference")
    p.setup("prepare", "APPLIED")
    invoke("sudo -n true")
    p.setup("secure", "SECURED")
    p.login("prod")
    p.setup("platform", "PLATFORM_READY")
    p.fixture("owner", "proxy", "route", "sentinel")
    p.setup("verify", "DASHBOARD_READY")
    p.fixture("application", "probe")


def baseline():
    p.login("prod")
    p.fixture("probe")
    copy_data.backup()
    need(invoke("sudo -n cat " + PIN).stdout == PREFERENCE.encode(), "unknown preference")
    before = invoke("sudo -n docker version --format '{{.Server.Version}}'").stdout.strip()
    need(before == b"29.10.1", "unexpected initial version")
    invoke("sudo -n unlink " + PIN)
    print("PASS isolated copy and Docker baseline 29.10.1")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"prepare": prepare, "baseline": baseline}[step]()
