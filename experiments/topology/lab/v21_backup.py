"""Fresh disposable RustFS fixture. No live provider, production state or credentials."""
import json
import os
import re
import shlex
import subprocess
import sys

import pair as p
import v21_charts as charts

check = p.lab.require
S3 = p.HOME / "chart-s3"
CA = S3 / "tls/rustfs_cert.pem"
URL = "https://vault.solo.test:19900"
CHECKOUT = "/home/ops/solo-vps"
RUNTIME = "/usr/local/libexec/solo-vps"


def secret(field, digits):
    p.lab.private(S3)
    path = S3 / field
    st = path.lstat()
    check(path.resolve() == path and st.st_uid == os.getuid() and not st.st_mode & 0o077
          and st.st_nlink == 1 and st.st_size == digits + 1 and path.is_file(), "lab setup")
    value = path.read_text().strip()
    check(re.fullmatch(f"[0-9a-f]{{{digits}}}", value), "lab profile")
    return value


def vault():
    bucket = "solo-vps-charts-" + p.token("prod")
    check(re.fullmatch("solo-vps-charts-svlab-[0-9a-f]{16}", bucket), "guest name")
    # The controller's loopback is shared only with the disposable S3 fixture.
    user = f'user = "{secret("access", 18)}:{secret("secret", 48)}"\n'
    client = ["curl", "-qsS", "--noproxy", "*", "--config", "-", "--max-time", "15",
              "--aws-sigv4", "aws:amz:us-east-1:s3", "--cacert", str(CA),
              "--resolve", "vault.solo.test:19900:127.0.0.1", "-o", "/dev/null", "-w", "%{http_code}"]
    for method, wanted in (("--head", b"404"), ("-XPUT", b"200"), ("--head", b"200")):
        status = subprocess.run([*client, method, URL + "/" + bucket], input=user.encode(),
                                capture_output=True, check=True).stdout
        check(status == wanted, "bucket " + method + " " + str(status[:3]))
    print("PASS empty per-guest RustFS bucket over verified loopback HTTPS")


def provision():
    charts.command("prod", """set -C
test ! -e /etc/solo-vps/backup/credentials.json
if getent hosts vault.solo.test; then exit 3; fi
cat > /usr/local/share/ca-certificates/solo-rustfs.crt
chmod 0644 /usr/local/share/ca-certificates/solo-rustfs.crt
update-ca-certificates
echo '10.0.2.2 vault.solo.test' >>/etc/hosts
code=$(curl -qsS --noproxy '*' --max-time 15 -o /dev/null -w '%{http_code}' https://vault.solo.test:19900/)
test "$code" = 403""", CA.read_bytes())
    bucket = "solo-vps-charts-" + p.token("prod")
    check(re.fullmatch("solo-vps-charts-svlab-[0-9a-f]{16}", bucket), "bucket")
    config = f"""from pathlib import Path
from scripts.configure_human_admin_key import load_config, write_config_atomic
path = Path.home() / ".local/share/solo-vps/config/config.yml"
data = load_config(path)
assert data["backup"]["repository"]["endpoint"] == "https://s3.example.com"
data["backup"]["repository"] = dict(endpoint="{URL}", bucket="{bucket}", region="us-east-1", prefix="solo-vps")
write_config_atomic(path, data)
assert load_config(path) == data
"""
    p.invoke("prod", f"cd {CHECKOUT} && /usr/bin/python3 -B -", config.encode())
    credentials = dict(AWS_ACCESS_KEY_ID=secret("access", 18), AWS_SECRET_ACCESS_KEY=secret("secret", 48),
                       RESTIC_PASSWORD=secret("password", 48))
    script = f"import sys, runpy; sys.path.insert(0,'{charts.PROGRAM}'); " \
             "runpy.run_module('scripts.install_backup_credentials',run_name='__main__')"
    result = charts.command("prod", "/usr/bin/python3 -IB -c " + shlex.quote(script) + " apply",
                            json.dumps(credentials).encode(), success=False)
    check(result.returncode == 0 and b"changed: yes" in result.stdout, "install test credentials")
    print("PASS guest S3 endpoint, TLS and disposable root-only credentials")


def wizard():
    from scripts import operator_backup
    desired = operator_backup.plan("new", "daily", False, False)["steps"]
    cmd = "bin/solo-vps backup --repository new --schedule daily --run"
    result = p.invoke("prod", f"cd {CHECKOUT} && printf 'new daily\\n' | script -qec '{cmd}' /dev/null",
                      check=False, timeout=2400)
    # An answer already buffered by script(1) can leave the confirmation
    # prompt and the first step on the same output line.
    steps = re.findall(r"(?:^|: )Running ([a-z-]+)\r?$", result.stdout.decode(), re.M)
    if result.returncode or steps != list(desired) or b"Filesystem restore test passed" not in result.stdout:
        (p.lab.owned(p.work("prod")) / "backup-error").write_bytes(result.stdout[-8192:] + result.stderr[-1024:])
        raise RuntimeError(f"wizard returned {result.returncode} after {len(steps)} steps, inspect before any retry")
    print("PASS wizard", len(steps), "steps with repository initialization, restore and daily timer")


def installed(source):
    prefix = f"""import sys, subprocess, runpy, json, tempfile, shutil, sqlite3
from contextlib import closing
from pathlib import Path
sys.path.insert(0, '{RUNTIME}')
rt = runpy.run_path('{RUNTIME}/restic-runtime')
config, keys = rt['load_runtime_config'](), rt['load_credentials']()
assert config.history is True and config.repository.startswith("s3:{URL}/solo-vps-charts-")
"""
    return charts.command("prod", "/usr/bin/python3 -IB -", (prefix + source).encode()).stdout


def proof():
    out = installed("""
record = rt['require_fresh_snapshot'](config, keys)
assert record.archive and len(record.sensors) == 1
node = Path(record.sensors[0])
assert node.name == 'edge.json' and node.parent == Path(record.archive).parent
proofs = rt['readback'](config, keys, subprocess.run, record)
assert set(proofs) == {node, Path(record.archive)}
print(record.snapshot_id)
""")
    check(re.fullmatch(b"[0-9a-f]{64}\n", out), "snapshot ID")
    return out


def rerun():
    before = proof()
    charts.command("prod", """systemctl is-enabled solo-vps-backup.timer
systemctl is-active solo-vps-backup.timer
systemctl start solo-vps-backup.service
test "$(systemctl show -p Result --value solo-vps-backup.service)" = success""")
    check(before != proof(), "no new snapshot")
    print("PASS distinct snapshots, timer active, real service and exact readback twice")


def recover():
    result = installed("""
parent = rt['RECOVERY_STAGING_PARENT']
parent.mkdir(mode=0o700, exist_ok=True)
with tempfile.TemporaryDirectory(dir=parent) as folder:
    target = Path(folder)
    record = rt['restore_staging'](config, keys, target=target, confirmation=rt['RECOVERY_STAGING_CONFIRMATION'])
    assert len(record.sensors) == 1 and record.archive
    db = target / record.archive.lstrip('/')
    sensor = target / record.sensors[0].lstrip('/')
    assert sensor.name == 'edge.json' and db.parent == sensor.parent
    assert len(rt['verify_charts'](target, record)) == 2
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1', uri=True)) as cn:
        assert cn.execute("PRAGMA integrity_check").fetchall() == [('ok',)]
        tables = set(row[0] for row in cn.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        assert tables == {'cpu_usage', 'memory_usage'}
        count = cn.execute("SELECT count(*) FROM cpu_usage JOIN memory_usage USING(time)").fetchone()[0]
        assert count >= 3
        with rt['charts'].sensor_uid(9999), closing(sqlite3.connect(
                'file:/data/coolify/sentinel/metrics.sqlite?mode=ro', uri=True)) as src:
            for name in sorted(tables):
                rows = cn.execute(f'SELECT * FROM {name} ORDER BY time').fetchall()
                assert src.execute(f'SELECT * FROM {name} WHERE time BETWEEN ? AND ? ORDER BY time',
                                   (rows[0][0], rows[-1][0])).fetchall() == rows
    private = target / 'solo-charts'
    private.mkdir(mode=0o700)
    shutil.copy(sensor, private)
    cli = ['/root/charts-source/bin/solo-vps', 'charts', 'restore', '--state', str(private)]
    data = json.loads(subprocess.run(cli, capture_output=True, check=True).stdout)
    assert data['reason_code'] == 'HISTORY_RESTORED' and data['live_replaced'] is False
    blocked = subprocess.run(cli, capture_output=True)
    assert blocked.returncode == 2 and json.loads(blocked.stdout)['reason_code'] == 'ISOLATED_ARCHIVE_REQUIRED'
    archive = json.loads(sensor.read_bytes())
    with closing(sqlite3.connect((private / 'history.sqlite').as_uri()+'?mode=ro&immutable=1', uri=True)) as cn:
        rows = cn.execute("SELECT * FROM history ORDER BY timestamp").fetchall()
        assert rows == list(map(tuple, archive['points'])) and len(rows) == data['pairs'] >= 3
        actual = rt['edges'].inventory()['edge']
        rt['edges'].export(target / 'edge.json', actual)
        live = json.loads((target / 'edge.json').read_bytes())
        assert [row for row in live['points'] if rows[0][0] <= row[0] <= rows[-1][0]] == archive['points']
    print(count, len(rows))
""")
    check(re.fullmatch(b"[0-9]+ [0-9]+\n", result), "isolated restore")
    print("PASS independent staged filesystem and chart recovery, no overwrite, local and sensor rows",
          result.decode().strip())
    charts.verify()


if __name__ == "__main__":
    for action in sys.argv[1:]:
        {"vault": vault, "provision": provision, "wizard": wizard, "rerun": rerun, "recover": recover}[action]()
