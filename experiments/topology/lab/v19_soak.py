"""Four-hour check of two disposable guests. No external addresses or production credentials."""
from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import socket
import ssl
import subprocess
import sys
import time

import pair as p
import v13_worker as worker
import v18_advisor as advisor
import v13_network as network
import v19_report as gate
import v19_wire as wire

need = gate.need
GUARD = "/var/lib/solo-vps/operation-guard"
REGISTRY = "/root/.local/share/solo-nodes"
READER = "/opt/solo-lab/soak-reader"
WITNESS = f"""set -euo pipefail
test ! -e {GUARD}/reservation.json
test ! -e {GUARD}/stable-job.json
test ! -e {GUARD}/ansible-writer.json
cd {GUARD}
sha256sum setup.json stable.json
cd {REGISTRY}
sha256sum registry.json registrations.json dispatch-*.json
ids=$(docker ps -q --no-trunc)
test -n "$ids"
docker inspect -f '{{{{.Id}}}} {{{{.Image}}}} {{{{.State.Running}}}} {{{{.State.StartedAt}}}} {{{{.RestartCount}}}}' $ids | sort
cat /proc/sys/kernel/random/boot_id
"""
HEARTBEAT = """docker exec coolify-db sh -c 'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" \\
-d "$POSTGRES_DB" -c "$1"' test "SELECT floor(extract(epoch from (now()-sentinel_updated_at)))::int \\
FROM servers WHERE id=0 AND sentinel_updated_at<=now()" """
WORKER = f"""set -euo pipefail
docker info --format '{{{{.ServerVersion}}}}' >/dev/null || exit 70
row=$(docker ps -q --no-trunc --filter ancestor=nginx:alpine) || exit 70
test -n "$row" || exit 71
test "$(wc -l <<< "$row")" = 1 || exit 72
test -n "$row"
ports=$(docker port "$row") || exit 70
test -z "$ports" || exit 73
id=$(docker inspect -f '{{{{.Id}}}} {{{{.Image}}}} {{{{.State.StartedAt}}}} {{{{.RestartCount}}}}' "$row") || exit 70
echo "$id"
cat /proc/sys/kernel/random/boot_id
sha256sum {GUARD}/reservation.json
docker exec "$row" wget -T 4 -qO- http://127.0.0.1/ || exit 74
"""


def run(node, command, timeout=10):
    return p.invoke(node, "sudo -n /bin/bash -seu", command.encode(), check=False, timeout=timeout)


def controller_witness():
    result = run("prod", WITNESS + HEARTBEAT, 75)
    need(result.returncode == 0, "panel audit")
    lines = result.stdout.decode().strip().splitlines()
    need(len(lines) >= 13 and lines[-1].isdigit(), "missing panel evidence")
    need(re.fullmatch("[0-9a-f-]{36}", lines[-2]), "missing boot")
    files = [line[66:] for line in lines[:-2] if re.fullmatch("[0-9a-f]{64}  [^ ]+", line)]
    need(files[:4] == ["setup.json", "stable.json", "registry.json", "registrations.json"]
         and len(files) == 5 and all(f.startswith("dispatch-") for f in files[4:]), "missing receipt")
    containers = lines[len(files):-2]
    need(len(containers) >= 6 and all(re.fullmatch(r"[0-9a-f]{64} sha256:[0-9a-f]{64} true [0-9.TZ:-]+ [0-9]+",
                                                   line) for line in containers), "panel workloads")
    return lines[:-1], int(lines[-1])


def worker_read():
    work = p.lab.owned(p.work("edge"))
    if p.lab.stopped(work):
        # Only an actual refusal on the forwarded port qualifies as the down control.
        with socket.socket() as stream:
            stream.settimeout(2)
            code = stream.connect_ex(("127.0.0.1", p.port("edge")))
        return ("REFUSED" if code == errno.ECONNREFUSED else "PORT"), None
    result = run("edge", WORKER, 9)
    if result.returncode:
        return wire.ssh_failure(result.returncode, result.stderr), None
    instance, boot, claim, content = result.stdout.split(b"\n", 3)
    need(re.fullmatch(rb"[0-9a-f]{64} sha256:[0-9a-f]{64} [0-9.TZ:-]+ [0-9]+", instance)
         and re.fullmatch(rb"[0-9a-f-]{36}", boot)
         and re.fullmatch(rb"[0-9a-f]{64}  /var/lib/solo-vps/operation-guard/reservation.json", claim),
         "missing worker identity")
    if not 0 < len(content) <= 65536 or b"Welcome to nginx" not in content:
        return "BODY", None
    return "OK", (instance.split(), boot, claim, hashlib.sha256(content).digest())


class Worker:
    def __init__(self):
        code, self.before = worker_read()
        need(code == "OK", "worker not ready")
        self.after = None

    def probe(self, slot):
        code, row = worker_read()
        if code != "OK":
            return code
        if row[3] != self.before[3]:
            return "BODY"
        if row[0][:2] != self.before[0][:2] or row[2] != self.before[2]:
            return "IDENTITY"
        if slot <= gate.POWER:
            return "OK" if row == self.before else "BOOT_ID"
        if row[1] == self.before[1] or row[0][2] == self.before[0][2]:
            return "BOOT_ID"
        if self.after is None:
            self.after = row
        return "OK" if row == self.after else "IDENTITY"


class Application:
    def __init__(self):
        ca = run("prod", "cat /opt/solo-lab/ca.crt")
        value = run("prod", "cat /opt/solo-lab/uploads/canary")
        need(not ca.returncode and not value.returncode and re.fullmatch(rb"[0-9a-f]{32}", value.stdout),
             "missing application")
        self.expected = value.stdout
        self.context = ssl.create_default_context(cadata=ca.stdout.decode("ascii"))
        self.context.set_alpn_protocols(["http/1.1"])

    def probe(self, _slot):
        # New strictly verified TLS session on the synthetic guest for each observation.
        return wire.canary(self.context, p.port("prod", True), self.expected)



def health():
    """Sample host and controller separately. Windows free space is checked over SSH by the operator."""
    available = next(int(row.split()[1]) for row in Path("/proc/meminfo").read_text().splitlines()
                     if row.startswith("MemAvailable:")) // 1024
    cgroup = Path("/sys/fs/cgroup")
    need(Path("/proc/self/cgroup").read_text().strip() == "0::/"
         and (cgroup / "memory.max").read_text().strip() == str(10500 * gate.MIB),
         "expected isolated 10500 MiB controller")
    charged = int((cgroup / "memory.current").read_text())
    counters = dict(line.split() for line in (cgroup / "memory.stat").read_text().splitlines())
    usage = charged - int(counters["inactive_file"])
    events = dict(entry.split() for entry in (cgroup / "memory.events").read_text().splitlines())
    size = int(subprocess.check_output(["du", "-sm", p.HOME.parent], timeout=20).split()[0])
    return dict(available=available, usage=usage // gate.MIB, charged=charged // gate.MIB,
                disk=size, free=shutil.disk_usage(p.HOME).free // gate.MIB,
                oom=int(events["oom"]) + int(events["oom_kill"]))


def relative():
    return wire.milliseconds()


def snooze(target):
    while (delta := target - relative()) > 0:
        time.sleep(delta / 1000)


def single(probe, zero, slot):
    begin = relative() - zero
    try:
        code = probe.probe(slot) if begin <= slot * gate.INTERVAL + gate.START_SLACK else "SKIPPED"
    except (TimeoutError, subprocess.TimeoutExpired):
        code = "TIMEOUT"
    except ssl.SSLError:
        code = "TLS"
    except (OSError, http.client.HTTPException):
        code = "NETWORK"
    except Exception:
        code = "PROBE"
    end = relative() - zero
    return dict(result=code, start=begin, end=end)


def inspect(zero, n, before):
    start = relative() - zero
    now, age = controller_witness()
    gauges = health()
    return dict(type="audit", slot=n, start=start, end=relative()-zero, heartbeat_age=age,
                leases=now[:5] == before[:5], runtime=now[5:] == before[5:], **gauges)


def capability(mode):
    need(mode in ("prepare", "preflight", "finish", "revoke"), "mode")
    command = "sudo -n /usr/bin/python3 -IB - " + p.token("prod") + " " + mode
    script = (p.HERE / "v19_token.py").read_bytes()
    result = p.invoke("prod", command, script, timeout=45)
    need(result.stdout == ("PASS " + mode + " private read fixture\n").encode(), "scope")


def live():
    p.login("prod")
    p.login("edge")
    worker.human()
    network.login(True)
    p.fixture("probe", "heartbeat")
    need(worker.call("status")["phase"] == "READY", "worker phase")
    need(worker.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "drain required")
    advisor.trusted(secrets.token_hex(32), READER + "/bin/solo-vps")


def exclusive():
    need(p.HOME.is_absolute() and p.HOME == p.HOME.resolve() and not (p.HOME / ".own-lab").is_symlink(),
         "untrusted lab")
    for node in p.NODES:
        work = p.lab.owned(p.work(node))
        need(p.lab.monitor(work, "query-status")["running"], "missing guest")
    return identities()


def identities():
    rows = []
    for node in p.NODES:
        work = p.lab.owned(p.work(node))
        files = []
        for name in ("os.qcow2", "seed.iso", "pins"):
            path = work / name
            need(path.is_file() and not path.is_symlink(), "untrusted guest file")
            info = path.stat()
            need(info.st_nlink == 1 and info.st_uid == os.getuid(), "guest file outside lifetime")
            files.append((info.st_dev, info.st_ino))
        rows.append((p.token(node), files, (work / "pins").read_bytes()))
    return rows


def checkout_revision():
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=p.ROOT, timeout=25)

    need(not git("status", "--porcelain", "--untracked-files=all", "--", "experiments/topology/lab",
                 "scripts", "bin/solo-vps", "tests/lab_guest.py"), "modified test or product checkout")
    need(not git("ls-files", "--others", "--ignored", "--exclude-standard", "--", "scripts", "bin",
                 "experiments/topology/lab"), "unexpected local files")
    value = git("rev-parse", "--verify", "HEAD").decode().strip()
    need(re.fullmatch("[0-9a-f]{40}", value), "missing test revision")
    return value


def reader_paths(revision):
    return subprocess.check_output(["git", "ls-tree", "-r", "--name-only", revision, "--",
                                    "scripts", "bin/solo-vps"], cwd=p.ROOT, timeout=20).splitlines()


def stage_reader():
    """Use a new directory in the disposable guest. Preserve the prior CLI, key and registration."""
    exclusive()
    revision = checkout_revision()
    archive = subprocess.check_output(["git", "archive", "--format=tar", revision, "scripts", "bin/solo-vps"],
                                      cwd=p.ROOT, timeout=20)
    p.invoke("prod", f"""sudo -n sh -ec '
        test "$(realpath -e /opt/solo-lab)" = /opt/solo-lab
        mkdir -m700 {READER}
        tar --no-same-owner -xf - -C {READER}
    '""", archive, timeout=35)
    need(provenance()["revision"] == revision, "changed reader")
    print("PASS isolated reader from", revision)


def provenance():
    revision = checkout_revision()
    paths = sorted(reader_paths(revision))
    listed = run("prod", f"""set -euo pipefail
cd {READER}
test "$(realpath -e .)" = {READER}
test "$(stat -c %u:%g:%a .)" = 0:0:700
find . -mindepth 1 ! -type d -printf '%y %n %P\\000'
""", timeout=20)
    need(listed.returncode == 0 and sorted(listed.stdout.split(b"\0")) ==
         [b""] + [b"f 1 " + path for path in paths], "unexpected guest reader files")
    observed, count = advisor.code_proof(READER)
    need(revision == observed == checkout_revision(), "changed checkout")
    return dict(revision=revision, reader_files=count)


def preflight():
    owners = exclusive()
    source = provenance()
    capability("preflight")
    live()
    fleet, seconds = controller_witness()
    need(seconds < 300, "heartbeat")
    routes = {"worker": Worker(), "controller": Application()}
    check = relative()
    with ThreadPoolExecutor(3) as pool:
        result = {key: pool.submit(single, probe, check, 0) for key, probe in routes.items()}
        audit = pool.submit(inspect, check, 0, fleet)
        sample = dict(type="sample", slot=0, **{key: task.result() for key, task in result.items()})
        print("preflight", json.dumps(sample), flush=True)
        gate.sample(sample, 0)
        result = audit.result()
        print("preflight", json.dumps(result), flush=True)
        gate.audit(result, 0)
    need(exclusive() == owners, "ownership changed")
    return owners, routes, fleet, worker.witness(), source


def action(slot, owners, zero, last):
    need(identities() == owners, "changed guest")
    work = p.lab.owned(p.work("edge"))
    if slot == gate.STOP:
        need(p.lab.monitor(work, "query-status")["running"], "worker offline")
        what = "stop"
    else:
        need(slot == gate.POWER and p.lab.stopped(work), "worker still running")
        what = "power"
    begin = relative() - zero
    gate.effect(slot, begin, begin, last)
    def before_effect():
        need(identities() == owners, "changed guest before effect")
        gate.effect(slot, begin, relative() - zero, last)

    if what == "stop":
        p.lab.monitor(work, "system_powerdown", before_command=before_effect)
    else:
        p.launch("edge", before_start=before_effect)
    return dict(type=what, at=begin, end=relative()-zero)


def record(stream, result):
    stream.write(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n")
    stream.flush()
    os.fsync(stream.fileno())
    if result["type"] != "sample" or any(result[k]["result"] != "OK" for k in gate.ROUTES):
        print(json.dumps(result), flush=True)




def guest_reboot():
    """Exercise an in-guest reboot separately, before the timed QMP run."""
    owners = exclusive()
    need(worker.call("status")["phase"] == "READY", "worker phase")
    need(worker.call("retire-plan", code=2)["reason_code"] == "WORKER_BUSY", "expected a busy worker")
    network.login(True)
    p.fixture("probe", "heartbeat")
    fleet, age = controller_witness()
    need(age < 300, "heartbeat")
    server, task, lease = Application(), Worker(), worker.witness()
    need(task.probe(0) == server.probe(0) == "OK", "baseline probe")
    need(exclusive() == owners, "ownership changed")
    started = relative()
    worker.reboot()
    network.login(True)
    need(exclusive() == owners and worker.witness() == lease, "worker identity changed")
    # An active Docker daemon alone does not prove the workload came back.
    checked = 0
    while relative() - started < gate.WINDOW:
        result = task.probe(gate.POWER + 1)
        checked += 1
        if result == "OK":
            break
        need(result in ("DOCKER", "SSH", "BOOT", "TIMEOUT"), "unexpected worker response")
        time.sleep(2)
    elapsed = relative() - started
    need(checked and result == "OK" and elapsed <= gate.WINDOW, "boot time")
    need(server.probe(0) == task.probe(gate.POWER + 1) == "OK", "follow-up probe")
    p.fixture("probe", "heartbeat")
    need(controller_witness()[0] == fleet and worker.witness() == lease, "changed workloads or registration")
    print("PASS separate guest reboot, checks after access restored", checked, "elapsed ms", elapsed)


def run_series(stream):
    owners, probes, before, lease, source = preflight()
    record(stream, dict(type="start", schema=gate.SCHEMA, interval_ms=gate.INTERVAL, slots=gate.SLOTS,
                        stop=gate.STOP, power=gate.POWER, **source))
    with ThreadPoolExecutor(3) as pool:
        zero = relative() + 200
        actions = []
        recovery = waiting = None
        refused = False
        for slot in range(gate.SLOTS + 1):
            snooze(zero + gate.INTERVAL * slot)
            requests = {name: pool.submit(single, probes[name], zero, slot) for name in gate.ROUTES}
            if waiting is not None and (waiting.done() or slot % gate.AUDIT == 0):
                row = waiting.result()
                record(stream, row)
                gate.audit(row, row["slot"])
                waiting = None
            if slot % gate.AUDIT == 0:
                waiting = pool.submit(inspect, zero, slot, before)
            row = dict(type="sample", slot=slot, **{key: req.result() for key, req in requests.items()})
            record(stream, row)
            gate.sample(row, slot)
            recovery, refused = gate.recovery(row, actions, recovery, refused)
            if slot in (gate.STOP, gate.POWER):
                last = max(row[key]["end"] for key in gate.ROUTES)
                effect = action(slot, owners, zero, last)
                record(stream, effect)
                gate.effect(slot, effect["at"], effect["end"], last)
                actions.append(effect)
        result = waiting.result()
        record(stream, result)
        gate.audit(result, gate.SLOTS)
    need(owners == exclusive() and probes["worker"].after is not None, "guest identity")
    need(source == provenance(), "changed reader before final checks")
    capability("finish")
    live()
    need(controller_witness()[0] == before and worker.witness() == lease, "unexpected change")
    need(all(probe.probe(gate.SLOTS+1) == "OK" for probe in probes.values()), "final sample")
    after = provenance()
    need(source == after, "changed reader during final checks")
    record(stream, dict(type="complete", at=relative()-zero, verified=True, **after))


def report(source):
    with source.open("rb") as stream:
        rows = gate.read(stream)
    samples = [r for r in rows if r.get("type") == "sample"]
    for side in gate.ROUTES:
        print(side, json.dumps(gate.summary(samples, side)), flush=True)
    revision = checkout_revision()
    result = gate.qualify(rows, revision, len(reader_paths(revision)))
    print("QUALIFIED", json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    if sys.argv[1:] == ["stage-reader"]:
        stage_reader()
    elif sys.argv[1:] == ["guest-reboot"]:
        guest_reboot()
    elif sys.argv[1:] in (["prepare"], ["revoke"]):
        if sys.argv[1] == "prepare":
            exclusive()
            print("verified candidate", provenance())
        else:
            # Revocation does not need a running worker. The controller
            # still requires its marker, pinned admin and exact token.
            p.lab.owned(p.work("prod"))
            p.login("prod")
        capability(sys.argv[1])
        print("PASS", sys.argv[1], "temporary read permission")
    elif sys.argv[1:] == ["preflight"]:
        preflight()
        print("PASS preflight only")
    else:
        mode, label = sys.argv[1:]
        need(mode in ("run", "report") and re.fullmatch("[a-z][a-z0-9]{0,15}", label), "run label")
        source = p.HOME / ("soak-" + label + ".jsonl")
        need(not source.is_symlink(), "wrong log")
        if mode == "run":
            with source.open("x", encoding="ascii") as output:
                run_series(output)
        report(source)
