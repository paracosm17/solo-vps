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


def timer():
    """Shorten only the schedule on a disposable guest. The actual oneshot must run unmodified."""
    before = proof()
    charts.command("prod", """u=solo-vps-backup
p=/run/systemd/system/$u.timer.d
t=/etc/systemd/system/$u.timer
s=/etc/systemd/system/$u.service
systemctl is-enabled --quiet "$u.timer"
systemctl is-active --quiet "$u.timer"
base=$(sha256sum "$t" "$s")
prior=$(systemctl show "$u" -p ExecMainStartTimestampMonotonic --value)
armed=$(systemctl show "$u.timer" -p LastTriggerUSecMonotonic --value)
drop=$(systemctl show "$u.timer" -p DropInPaths --value)
test -z "$drop"
test ! -e "$p"
mkdir -m 700 "$p"
finish() {
    rm -f "$p/99-solo-lab.conf"
    rmdir "$p"
    systemctl daemon-reload
    systemctl restart "$u.timer"
}
trap finish EXIT
set -C
printf '%s\\n' '[Timer]' 'OnCalendar=' 'OnActiveSec=15s' 'RandomizedDelaySec=0' 'AccuracySec=1s' 'Persistent=no' > "$p/99-solo-lab.conf"
systemctl daemon-reload
systemctl restart "$u.timer"
for _ in {1..150}; do
    start=$(systemctl show "$u" -p ExecMainStartTimestampMonotonic --value)
    state=$(systemctl show "$u" -p ActiveState --value)
    if test "$start" -gt "$prior" && test "$state" = inactive; then break; fi
    if test "$state" = failed; then exit 2; fi
    sleep 2
done
test "$start" -gt "$prior" && test "$state" = inactive
trigger=$(systemctl show "$u.timer" -p LastTriggerUSecMonotonic --value)
test "$trigger" -gt "$armed" && test "$trigger" -le "$start"
result=$(systemctl show "$u" -p Result --value)
test "$result" = success
finish
trap - EXIT
again=$(sha256sum "$t" "$s")
test "$base" = "$again"
systemctl is-active --quiet "$u.timer"
systemctl is-enabled --quiet "$u.timer"
drop=$(systemctl show "$u.timer" -p DropInPaths --value)
test -z "$drop" """)
    check(proof() != before, "no new point from timer")
    print("PASS timed execution, original backup unit, restored daily schedule and both chart files")


def partial():
    """Inject a failed export in one process, leave every live file untouched."""
    result = installed("""
rt_bin = '/usr/local/libexec/solo-vps/restic-runtime'
retained = rt['require_fresh_snapshot'](config, keys)
assert retained.archive and len(retained.sensors) == 1
before = rt['readback'](config, keys, subprocess.run, retained)
original = rt['edges'].collect
rt['edges'].collect = lambda *_: b'invalid'
try:
    rt['backup_now'](config, keys)
    raise RuntimeError('accepted incomplete export')
except rt['ResticRuntimeError'] as exc:
    assert str(exc) == 'CORE_SAVED_CHARTS_MISSING SENSOR_SET'
finally:
    rt['edges'].collect = original
latest = rt['require_fresh_snapshot'](config, keys, recovery=True)
assert latest.snapshot_id != retained.snapshot_id and latest.has_charts and latest.missing_prior_sensor
def safe(cmd, **kw):
    assert cmd[1] == 'snapshots'
    return subprocess.run(cmd, **kw)
try:
    rt['prune'](config, keys, runner=safe)
    raise RuntimeError('no prune refusal')
except rt['ResticRuntimeError'] as exc:
    assert str(exc) == 'CHARTS_MISSING'
listing = subprocess.run([rt_bin, 'chart-list'], check=True, capture_output=True).stdout
assert any(retained.snapshot_id.encode() in line and b'sensors=edge' in line for line in listing.splitlines())
parent = rt['RECOVERY_STAGING_PARENT']
parent.mkdir(mode=0o700, exist_ok=True)
with tempfile.TemporaryDirectory(dir=parent) as name:
    target = Path(name)
    cli = [rt_bin, 'restore-charts', '--target', name, '--snapshot']
    assert subprocess.run(cli + [retained.snapshot_id[:12]], capture_output=True).returncode == 2
    assert not list(target.iterdir())
    out = subprocess.run(cli + [retained.snapshot_id], check=True, capture_output=True).stdout
    assert b'production_paths_modified: false' in out
    assert rt['verify_charts'](target, retained) == before
    assert {p for p in target.rglob('*') if p.is_file()} == {target / path.relative_to('/') for path in before}
    assert subprocess.run(cli + [retained.snapshot_id], capture_output=True).returncode == 2
new = rt['backup_now'](config, keys)
assert new.snapshot_id not in (latest.snapshot_id, retained.snapshot_id)
assert new.snapshot_id == rt['require_fresh_snapshot'](config, keys).snapshot_id
print('verified')
""")
    check(result == b"verified\n", "partial restore")
    print("PASS incomplete snapshot, no forget, exact older ID, isolated chart recovery and fresh complete point")


def lease():
    """Use a real Restic child with synthetic evidence and a blocked loopback HTTP response."""
    import v17_agent
    v17_agent.real_guest()
    result = installed("""
from dataclasses import replace
from datetime import datetime, timezone
import socket
from unittest.mock import patch

def check_child(charts_only):
    fake = {name: 'lab-placeholder' for name in ('RESTIC_PASSWORD', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY')}
    evidence = rt['SnapshotEvidence']('a'*64, datetime.now(timezone.utc), 0, '/test/host.sqlite')
    child = peer = None
    def disconnect(cmd, **opts):
        nonlocal child, peer
        assert cmd[1] == 'restore' and len(opts['pass_fds']) == 1
        opts.pop('timeout')
        opts.pop('check')
        child = subprocess.Popen(cmd, **opts)
        peer, addr = block.accept()
        assert addr[0] == '127.0.0.1'
        peer.settimeout(10)
        assert peer.recv(4, socket.MSG_WAITALL) in (b'GET ', b'HEAD')
        raise InterruptedError('simulated supervisor exit')

    with socket.create_server(('127.0.0.1', 0)) as block, tempfile.TemporaryDirectory(dir=parent) as folder:
        block.settimeout(15)
        target = Path(folder)
        private = replace(config, repository='rest:http://127.0.0.1:%d/' % block.getsockname()[1])
        proof = 'latest_snapshot' if charts_only else 'require_fresh_snapshot'
        try:
            with patch.dict(rt['restore_charts'].__globals__, {proof:lambda *args, **kwargs:evidence}):
                try:
                    if charts_only:
                        rt['restore_charts'](private, fake, evidence.snapshot_id, target, runner=disconnect)
                    else:
                        rt['restore_staging'](private, fake, target=target, runner=disconnect,
                                              confirmation=rt['RECOVERY_STAGING_CONFIRMATION'])
                except InterruptedError:
                    assert child.poll() is None and not any(target.iterdir())
                else:
                    raise AssertionError('interruption missing')
            try:
                with rt['staging_lease'](target):
                    raise AssertionError('lease lost')
            except rt['ResticRuntimeError'] as busy:
                assert str(busy) == 'STAGING_BUSY' and child.poll() is None
        finally:
            if child is not None:
                if child.poll() is None:
                    child.terminate()
                try:
                    child.communicate(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate(timeout=4)
            if peer is not None:
                peer.close()
        with rt['staging_lease'](target) as recheck:
            assert recheck() >= 0

parent = rt['RECOVERY_STAGING_PARENT']
parent.mkdir(mode=0o700, exist_ok=True)
for charts_only in (False, True):
    check_child(charts_only)
print('retained')
""")
    check(result == b"retained\n", "lost restore descriptor")
    print("PASS both empty targets held by Restic after supervisor cleanup, then available after exit")


if __name__ == "__main__":
    check(not sys.flags.optimize and sys.argv[1:], "actions and assertions required")
    for action in sys.argv[1:]:
        {"vault": vault, "provision": provision, "wizard": wizard, "rerun": rerun, "recover": recover,
         "timer": timer, "partial": partial, "lease": lease}[action]()
