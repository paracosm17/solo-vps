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
from unittest.mock import patch

import pair as p

check = p.lab.require
SITE = "edge.solo.test"
OWNER = p.HOME / "solo-charts"
KIT = "/root/solo-charts"
ROLES = {"prod": "viewer", "edge": "sensor"}
PROGRAM = "/root/charts-source"
IP = "192.168.247.2"


def guided(version, bundle=None, *, released=None):
    """Use a historical Ubuntu bundle or the clean checkout on a signed native base."""
    import v13_single
    profiles = {"24.04": "ubuntu", "26.04": "ubuntu", "13": "debian"}
    check(version in profiles and not sys.flags.optimize, "unsupported OS or disabled assertions")
    check(not any(os.path.lexists(p.HOME / name)
                  for name in ("prod", "edge", "current", ".guest", "pair.sock", "solo-charts")), "occupied lab")
    archive = None
    if bundle is None:
        from v22_agent import revision
        check(released is None, "published source requires a bundle")
        sha = revision()
    else:
        check(re.fullmatch("[a-z]+", bundle), "bundle")
        archive = p.HOME / (bundle + ".bundle")
        if released is not None:
            import archive_source
            check(version in ("24.04", "26.04"), "historical chart profile")
            archive_source.released("v2.1.0", released)
            sha = released
        else:
            sha = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
        check(p.lab.output("git", "bundle", "list-heads", archive, cwd=p.ROOT) == sha + " HEAD", "source")
    p.BASE = sha
    p.start("prod", p.lab.image(p.HOME, version)[0], expansion=os.environ.get("SOLO_LAB_SMALL_PAIR") != "1")
    p.pin("prod")
    p.invoke("prod", 'set -eu; test ! -e /usr/bin/docker; test ! -e /data/coolify; . /etc/os-release; '
             'test "$ID:$VERSION_ID" = ' + profiles[version] + ":" + version, root=True)
    p.source(archive, local_pack=archive is None)
    for name in ("prepare", "secure", "platform"):
        v13_single.wizard(name)
    command("prod", """test "$(cat /etc/solo-vps-chart-default)" = cpu-ram-v1
row=$(docker exec -i coolify-db sh -c 'psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT (SELECT count(*) FROM users), is_metrics_enabled::int,
       sentinel_metrics_refresh_rate_seconds, sentinel_metrics_history_days
FROM server_settings WHERE server_id=0;
SQL
)
test "$row" = '0|1|10|7'""")
    print("PASS default before first owner", version, sha)
    p.fixture("owner", "proxy", "route", "sentinel", "application")
    v13_single.wizard("verify")
    v13_single.replay()
    v13_single.replay(("bootstrap", "verify", "audit"))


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
    check(command("edge", '. /etc/os-release; echo "$ID:$VERSION_ID:$VERSION_CODENAME"').stdout.strip() in
          (b"ubuntu:24.04:noble", b"ubuntu:26.04:resolute", b"debian:13:trixie"), "Unexpected sensor OS")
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


def cards(php=None):
    php = php or Path(__file__).with_name("v21_cards.php").read_bytes()
    result = command("prod", "docker exec -i coolify php -d display_errors=0 -d log_errors=0",
                     php, success=False)
    check(result.returncode == 0 and result.stdout == b"PASS Dashboard, star and Links\n"
          and not result.stderr, "panel card")
    receipt = json.loads(command("prod", "cat /opt/solo-vps-charts/edge/receipt/created").stdout)
    check(re.fullmatch("[a-z0-9]{12,64}", receipt["uuid"]), "invalid service identifier")
    log = command("prod", "docker logs --tail 3 solo-charts-edge-" + receipt["uuid"])
    rows = log.stdout.decode().splitlines()
    check(not log.stderr and len(rows) == 3 and re.fullmatch(
        r"edge · \d{4}-\d\d-\d\d \d\d:\d\d:\d\dZ · proc", rows[0]), "live Logs")
    for label, line in zip(("CPU", "RAM"), rows[1:]):
        check(re.fullmatch(label + r" +\d{1,3}\.\d{2}% [·▁▂▃▄▅▆▇█]{19}[▁▂▃▄▅▆▇█] 1h", line), "trend")
    print("PASS team dashboard card, star, Links href and two hourly sparklines")


def reboot():
    """Issue a single controlled reboot of the sensor, never of the panel."""
    identity = """cat /proc/sys/kernel/random/boot_id
systemctl is-active --quiet solo-vps-sensor
systemctl show solo-vps-sensor -p InvocationID --value"""
    before = command("edge", identity).stdout.splitlines()
    check(len(before) == 2 and re.fullmatch(b"[a-f0-9-]{36}", before[0])
          and re.fullmatch(b"[a-f0-9]{32}", before[1]), "sensor before reboot")
    previous = cli("edge", "status", expected="SENDING")
    data = """import json, sqlite3
with sqlite3.connect("file:/var/lib/solo-vps-sensor/history.sqlite?mode=ro", uri=True) as db:
    print(json.dumps(db.execute("SELECT * FROM history ORDER BY timestamp").fetchall()))"""

    def saved():
        rows = json.loads(command("edge", "/usr/bin/python3 -IBc " + shlex.quote(data)).stdout)
        check(len(rows) >= 3, "sensor rows")
        return rows

    baseline = saved()
    attempt = p.invoke("edge", "systemctl reboot", root=True, check=False, timeout=30)
    check(attempt.returncode in (0, 255), "reboot refused")
    until = time.monotonic() + 180
    while True:
        time.sleep(4)
        check(time.monotonic() < until, "sensor restart timeout")
        result = command("edge", identity, success=False)
        check(result.returncode != 91, "guest marker")
        after = result.stdout.splitlines()
        if not result.returncode and len(after) == 2 and before[0] != after[0]:
            break
    check(re.fullmatch(b"[a-f0-9-]{36}", after[0]) and re.fullmatch(b"[a-f0-9]{32}", after[1])
          and before[1] != after[1], "sensor restart")
    p.pin("edge")
    current = cli("edge", "status", expected="SENDING")
    rows = saved()
    check(len(rows) > len(baseline) and rows[:len(baseline)] == baseline
          and current["latest_ms"] > previous["latest_ms"], "sensor recovery")
    cli("prod", "status", expected="RECEIVING")
    print("PASS sensor reboot, retained rows and resumed authenticated delivery", len(baseline), len(rows))


def owner():
    # Only change the lab's resolver and trust anchor. The controller keeps
    # the password and uses the published viewer name and SNI throughout.
    import socket
    from scripts import operator_charts
    original = socket.getaddrinfo

    def forward(host, port, *args, **kwargs):
        check((host, port) == (SITE, 443), "unexpected HTTPS target")
        return original("127.0.0.1", p.port("prod", True), *args, **kwargs)

    ca = command("prod", "cat /usr/local/share/ca-certificates/solo-charts.crt").stdout
    with tempfile.TemporaryDirectory(dir=p.HOME) as tmp:
        path = Path(tmp) / "ca.crt"
        path.write_bytes(ca)
        with patch.dict(os.environ, SSL_CERT_FILE=str(path)), patch.object(socket, "getaddrinfo", forward):
            data = operator_charts.execute(type("Owner", (), {"action": "check", "state": OWNER})())
    check(data["reason_code"] == "CHARTS_VERIFIED", "owner read")
    print("PASS owner check", data["first"], data["second"])


if __name__ == "__main__":
    for stage in sys.argv[1:]:
        if stage == "viewer":
            apply("prod", "VIEWER_READY")
        elif stage == "sensor":
            apply("edge", "SENSOR_READY")
        elif stage == "boot":
            p.start("edge", p.lab.image(p.HOME, "24.04")[0])
        elif stage == "boot26":
            p.start("edge", p.lab.image(p.HOME, "26.04")[0])
        elif stage == "boot13":
            p.start("edge", p.lab.image(p.HOME, "13")[0])
        elif stage in ("cards", "reboot"):
            {"cards": cards, "reboot": reboot}[stage]()
        elif stage == "owner":
            owner()
        else:
            {"prepare": prepare, "source": source, "pair": pair, "verify": verify}[stage]()
