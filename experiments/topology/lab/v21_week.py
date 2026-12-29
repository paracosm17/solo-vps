"""Exercise the real receiver at one simulated week in an isolated guest container."""
import re
import shlex
import sys

import pair as p
import v17_agent
import v21_charts as charts
from scripts import chart_service


# Client and receiver share a memory ceiling. HTTP stays inside a container with network=none.
PROGRAM = r"""
import base64, http.client, os, secrets, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, '/app')
import series as s

assert not sys.flags.optimize and os.geteuid() == 60001
os.umask(0o077)
key = os.urandom(32)
password = secrets.token_hex(32).encode('ascii')
for name, value in [('ingest', key), ('reader.sha256', s.digest(password).encode('ascii'))]:
    with (Path('/run/charts') / name).open('xb') as stream:
        stream.write(value)
alias, site = 'week', 'week.solo.test'
db = Path('/state/history.sqlite')
base = s.now() - s.WEEK
n = 60480

def sample(i):
    return [base + 10000*i, (163*i) % 10001, (137*i) % 10001, 'proc']

s.create(db, alias, [sample(i) for i in range(1, n+1)], base + s.WEEK)
read = {'Authorization': 'Basic ' + base64.b64encode(b'owner:' + password).decode('ascii')}

def request(path, headers, data=None, status=200):
    client = http.client.HTTPConnection('127.0.0.1', 8076, timeout=10)
    try:
        client.request('GET' if data is None else 'POST', path, data,
                       {'Host':site, 'X-Forwarded-Proto':'https', **headers})
        with client.getresponse() as reply:
            assert reply.status == status
            raw = reply.read((4 << 20) + 1)
            assert len(raw) <= 4 << 20
            return raw
    finally:
        client.close()

def snapshot():
    return request('/history.json', read)

daemon = subprocess.Popen([sys.executable, '-IBu', '/app/receiver.py', alias, site],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    deadline = time.monotonic() + 20
    while True:
        try:
            assert request('/health', {}, status=204) == b''
            break
        except ConnectionRefusedError:
            assert daemon.poll() is None and time.monotonic() < deadline
            time.sleep(0.1)
    assert request('/history.json', {}, status=401) == b''
    with ThreadPoolExecutor(max_workers=2) as readers:
        results = [readers.submit(snapshot) for _ in range(2)]
        stamp = max(s.now(), base + s.WEEK + 1)
        fresh = [stamp, 777, 3333, 'proc']
        raw = s.packet(alias, [fresh], stamp)
        signed = {'X-Edge-Signature':s.sign(key, raw), 'Content-Type':'application/json'}
        assert request(s.POST, signed, raw, 204) == b''
        assert request(s.POST, signed, raw, 204) == b''
        for result in results:
            assert len(result.result()) > 1 << 20
    final = snapshot()
    record = s.validate_archive(final, alias)
    points = record['points']
    start = max(1, (record['now_ms'] - s.WEEK - base + 9999) // 10000)
    assert len(points) == n-start+2 and points[-1] == fresh
    assert all(points[i-start] == sample(i) for i in range(start, n+1))
    assert request('/health', {}, status=204) == b''
    peak = int(Path('/sys/fs/cgroup/memory.peak').read_text())
    assert 0 < peak <= 128 * 1024**2
    print('PASS', n, len(points), len(final), peak)
finally:
    daemon.terminate()
    daemon.wait(5)
"""


def exercise():
    v17_agent.real_guest()
    name = "solo-week-" + p.token("prod")
    p.lab.require(re.fullmatch(r"solo-week-svlab-[0-9a-f]{16}", name), "workload name")
    args = ["docker", "--host", "unix:///var/run/docker.sock", "run", "--rm", "--pull=never", "-i",
            "--name", name, "--network=none", "--read-only", "--user", "60001:60001",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cpus=0.35",
            "--pids-limit=18", "--memory=128m", "--memory-swap=128m",
            "--mount", "type=bind,source=" + charts.PROGRAM + "/metrics,target=/app,readonly"]
    for folder in ("/state", "/run/charts"):
        args += ["--tmpfs", folder + ":rw,nosuid,nodev,noexec,uid=60001,gid=60001,mode=0700,size=12m"]
    result = charts.command("prod", shlex.join(args + [chart_service.BINARY, "python3", "-IBu", "-"]),
                            PROGRAM.encode(), success=False)
    p.lab.require(result.returncode == 0 and re.fullmatch(rb"PASS 60480 [0-9]+ [0-9]+ [0-9]+\n", result.stdout),
                  "check isolated week receiver")
    listed = charts.command("prod", "docker ps -aq --filter name=^/" + name + "$")
    p.lab.require(not listed.stdout, "inspect disposable reader")
    print("PASS seeded samples, retained samples, response bytes, peak bytes", *result.stdout.decode().split()[1:])


if __name__ == "__main__":
    p.lab.require(len(sys.argv) == 1 and not sys.flags.optimize, "no arguments")
    exercise()
