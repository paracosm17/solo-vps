"""Exercise charts on two disposable, serial-pinned guests. No operator SSH profiles."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

import pair as p

check = p.lab.require
SITE = "edge.solo.test"
OWNER = p.HOME / "solo-charts"
KIT = "/root/solo-charts"
ROLES = {"prod": "viewer", "edge": "sensor"}
PROGRAM = "/root/charts-source"
IP = "192.168.247.2"


def command(node, cmd, data=b"", *, success=True):
    check(node in ROLES, "unknown guest")
    args = "/bin/bash --noprofile --norc -eu -o pipefail -c " + shlex.quote("umask 077\n" + cmd)
    return p.invoke(node, ("" if node == "edge" else "sudo -n ") + args, data,
                    root=node == "edge", check=success, timeout=600)


def cli(node, action, *args, expected):
    argv = [PROGRAM + "/bin/solo-vps", "charts", action]
    if action != "local":
        argv.extend(("--state", KIT))
    if action in ("plan", "apply", "status"):
        argv.extend(("--role", ROLES[node]))
    result = command(node, shlex.join([*argv, *args]), success=False)
    check(result.returncode in (0, 2) and not result.stderr and result.stdout, "missing guest reply")
    data = json.loads(result.stdout)
    reason = data["reason_code"]
    check(re.fullmatch("[A-Z0-9_]+", reason), "reason")
    print(node, action, reason, *(f"{k}={data[k]}" for k in ("changes", "recent", "matched") if k in data))
    check(data["exit_code"] == result.returncode and data["request_ok"] is (result.returncode == 0)
          and reason == expected, "unexpected reply")
    return data


def prepare():
    """The existing single-host lab has already verified the guided panel."""
    p.fixture("probe", "heartbeat")
    p.login("prod")
    p.pin("edge")
    check(command("edge", ". /etc/os-release; echo $VERSION_ID").stdout.strip() in (b"24.04", b"26.04"), "Ubuntu")
    for guest in ROLES:
        check(command(guest, "test ! -e /usr/local/share/ca-certificates/solo-charts.crt; "
                     "if getent hosts edge.solo.test; then exit 3; fi; python3 -IB -c 'import yaml'").returncode == 0,
              "guest prerequisite")
    folder = "/data/coolify/proxy/dynamic"
    with tempfile.TemporaryDirectory(dir=p.HOME) as tmp:
        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=tmp, check=True, capture_output=True)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-subj", "/CN=Temporary Chart Lab CA",
                "-keyout", "ca.key", "-out", "ca.crt")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=" + SITE,
                "-keyout", "leaf.key", "-out", "leaf.csr")
        (Path(tmp) / "names").write_text(f"subjectAltName=DNS:{SITE}\nextendedKeyUsage=serverAuth\n")
        openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-extfile", "names", "-out", "leaf.crt")
        openssl("verify", "-x509_strict", "-CAfile", "ca.crt", "-verify_hostname", SITE, "leaf.crt")
        ca = (Path(tmp) / "ca.crt").read_bytes()
        for guest in ROLES:
            command(guest, f"""set -C
cat > /usr/local/share/ca-certificates/solo-charts.crt
chmod 0644 /usr/local/share/ca-certificates/solo-charts.crt
update-ca-certificates
echo '{IP} {SITE}' >> /etc/hosts""", ca)
        for suffix in ("key", "crt"):
            path = f"{folder}/certs/charts.{suffix}"
            command("prod", f"set -C; cat > {path}; chown 9999:ops {path}; chmod 0640 {path}",
                    (Path(tmp) / ("leaf." + suffix)).read_bytes())
        prefix = "/traefik/dynamic/certs/charts."
        tls = {"tls": {"certificates": [{"certFile": prefix+"crt", "keyFile": prefix+"key"}]}}
        command("prod", f"set -C; cat > {folder}/solo-charts.yml; chmod 0644 {folder}/solo-charts.yml",
                json.dumps(tls).encode())
    time.sleep(5)
    empty()


def empty():
    for guest in ROLES:
        result = command(guest, "curl -qsS --noproxy '*' --max-time 10 -w '%{http_code}' https://" + SITE)
        check(result.stdout[-3:] == b"503" and hashlib.sha256(result.stdout[:-3]).hexdigest() ==
              "35bf2799fd53615243f16fb68823f3167355b6fccce61beecff4a973e793d8a5",
              "not the expected Coolify fallback or untrusted TLS")
    print("PASS reserved .test name over the private link, TLS and empty route")


def source():
    sha = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    check(re.fullmatch("[0-9a-f]{40}", sha), "revision")
    payload = subprocess.check_output(["git", "archive", "--format=tar.gz", sha,
                                      "bin", "scripts", "ansible", "config", "metrics"], cwd=p.ROOT)
    checksum = hashlib.sha256(payload).hexdigest()
    for guest in ROLES:
        command(guest, f"""set -C
mkdir -m 0700 {PROGRAM}
cd {PROGRAM}
cat > proof.tar.gz
echo '{checksum}  proof.tar.gz' | sha256sum -c --quiet -
tar xzf proof.tar.gz
rm proof.tar.gz
test -x bin/solo-vps""", payload)
    print("PASS two isolated source archives", sha)


def pair():
    OWNER.mkdir(mode=0o700)
    args = [str(p.ROOT / "bin/solo-vps"), "charts", "init", "--node", "edge",
            "--site", SITE, "--state", str(OWNER)]
    result = subprocess.run(args, capture_output=True, check=True)
    check(json.loads(result.stdout)["reason_code"] == "PAIR_CREATED", "pair")
    for guest, role in ROLES.items():
        name = role + ".json"
        command(guest, f"mkdir -m 0700 {KIT}; set -C; cat > {KIT}/{name}", (OWNER / name).read_bytes())
    print("PASS private pairing, only the corresponding role file crosses the link")


def apply(guest, label):
    plan = cli(guest, "plan", expected="CREATE_VIEWER" if guest == "prod" else "INSTALL_SENSOR")
    check(plan["changes"] == 1, "expected change")
    wrong = "a" * 64 if plan["plan_id"] != "a"*64 else "b"*64
    cli(guest, "apply", "--exclusive", "--approve-plan", wrong, expected="PLAN_CHANGED")
    result = cli(guest, "apply", "--exclusive", "--approve-plan", plan["plan_id"], expected=label)
    check(result["changes"] == 1, "missing change")
    repeat = cli(guest, "apply", "--exclusive", "--approve-plan", plan["plan_id"], expected="NO_OP")
    check(repeat["changes"] == 0, "repeat")


def verify():
    cli("edge", "status", expected="SENDING")
    cli("prod", "status", expected="RECEIVING")
    cli("prod", "local", expected="LOCAL_CHARTS")
    for guest in ROLES:
        check(cli(guest, "plan", expected="NO_OP")["changes"] == 0, "no drift")
    p.fixture("probe", "heartbeat")
    p.login("prod")
    command("edge", """if command -v docker; then exit 2; fi
test ! -e /run/docker.sock
test ! -e /etc/solo-vps/backup
pid=$(systemctl show solo-vps-sensor -p MainPID --value)
test "$pid" -gt 1
test "$(awk '/^Uid:/ {print $2}' /proc/$pid/status)" -ne 0
ss -H -lntup > /run/chart-lab-sockets
if grep -q "pid=$pid," /run/chart-lab-sockets; then exit 2; fi
rm /run/chart-lab-sockets""")
    print("PASS no Docker, backup profile or listening socket on sensor, unprivileged process")


if __name__ == "__main__":
    for stage in sys.argv[1:]:
        if stage == "viewer":
            apply("prod", "VIEWER_READY")
        elif stage == "sensor":
            apply("edge", "SENSOR_READY")
        elif stage == "boot":
            p.start("edge", p.lab.image(p.HOME, "24.04")[0])
        else:
            {"prepare": prepare, "source": source, "pair": pair, "verify": verify}[stage]()
