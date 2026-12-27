"""Controlled installer interruptions. This adapter is never part of the delegated commands."""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from v15_packages import power_down, private_copy
from v17_agent import (ACCOUNT, apply, authorize, command, containers, invoke, need, p, package_inventory, real_guest,
                       request, root)

ZONE = "/opt/solo-lab/agent-fault"
BOUNDARY = '''            # Test-only pause after the real archive checks on a cold disposable overlay.
            zone = Path("/opt/solo-lab/agent-fault")
            flag = (zone / "mode").read_text().strip()
            if flag == "pause":
                import time
                (zone / "downloaded").touch(exist_ok=False)
                for _ in range(300):
                    if (zone / "continue").exists():
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError("lab control timeout")

            def cut():
                if flag == "before":
                    (zone / "armed").touch(exist_ok=False)
                    os._exit(77)
                if flag == "disconnect":
                    import time
                    (zone / "waiting").touch(exist_ok=False)
                    for _ in range(300):
                        if (zone / "continue").exists():
                            break
                        time.sleep(1)
                    else:
                        raise RuntimeError("connection loss control timeout")
                (zone / "entry").touch(exist_ok=False)
                invoke()
                if flag == "disconnect":
                    (zone / "completed").touch(exist_ok=False)
                if flag in ("after", "manual"):
                    (zone / "completed").touch(exist_ok=False)
                    os._exit(77)

            install(cut)
'''


def ready():
    real_guest()
    p.login("prod")
    p.fixture("probe", "heartbeat")
    command("plan", expect="PACKAGE_PLAN")
    root("test ! -e /var/lib/solo-vps-agent/permission.json; "
         f"test ! -e {ZONE}/entry; test ! -e /var/lib/solo-vps-maintenance/package.json; "
         "test ! -e /var/lib/solo-vps/operation-guard/reservation.json")


def launch():
    p.launch("prod")
    for _ in range(120):
        time.sleep(2)
        if invoke("sudo -n systemctl is-active --quiet docker", check=False).returncode == 0:
            break
    for _ in range(80):
        if invoke("""test "$(sudo -n docker inspect -f '{{.State.Health.Status}}' coolify)" = healthy""",
                  check=False).returncode == 0:
            break
        time.sleep(3)
    ready()


def start(mode):
    need(mode in ("before", "after", "receipt", "manual", "disconnect", "claim"), "bad phase")
    ready()
    work = private_copy()
    base = work / "agent-base.qcow2"
    need(not base.exists(), "existing snapshot")
    power_down()
    (work / "os.qcow2").rename(base)
    p.lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
              "-b", base.name, "os.qcow2", cwd=work)
    launch()
    root(f"""mkdir -m700 {ZONE}
echo {mode} >{ZONE}/mode
cd /opt/solo-vps-agent/scripts
python3 -IB -c 'from pathlib import Path
import sys
f = Path("maintenance_packages.py")
text = f.read_text()
hook = "            install(invoke)\\n"
assert text.count(hook) == 1
f.write_text(text.replace(hook, sys.stdin.read()))'""", BOUNDARY.encode())
    if mode == "claim":
        root("""cd /opt/solo-vps-agent/scripts
python3 -IB - <<'PY'
from pathlib import Path
file = Path("maintenance_host.py")
text = file.read_text()
line = '                            admit()\\n'
assert text.count(line) == 1
point = ('                            Path("/opt/solo-lab/agent-fault/armed").touch(exist_ok=False)\\n'
         '                            os._exit(77)\\n')
file.write_text(text.replace(line, line + point))
PY""")
    if mode == "manual":
        root("""cd /opt/solo-vps-agent/scripts
python3 -IB - <<'PY'
from pathlib import Path
file = Path("maintenance_host.py")
text = file.read_text()
line = 'def release(fd, doc):\\n'
assert text.count(line) == 1
point = ('    stage = Path("/opt/solo-lab/agent-fault/releasing")\\n'
         '    if not stage.exists():\\n'
         '        stage.touch(exist_ok=False)\\n'
         '        os._exit(77)\\n')
file.write_text(text.replace(line, line + point))
PY""")
    if mode == "receipt":
        root("""cd /opt/solo-vps-agent/scripts
python3 -IB - <<'PY'
from pathlib import Path
file = Path("maintenance_permission.py")
text = file.read_text()
line = 'def outcome(job, *, released):\\n'
assert text.count(line) == 1
point = ('    if released:\\n'
         '        Path("/opt/solo-lab/agent-fault/completed").touch(exist_ok=False)\\n'
         '        os._exit(77)\\n')
file.write_text(text.replace(line, line + point))
PY""")
    print("PASS fault armed only on disposable overlay", mode)


def discard():
    real_guest()
    work = private_copy()
    base = work / "agent-base.qcow2"
    root(f"test -d {ZONE}; test -f {ZONE}/armed || test -f {ZONE}/completed")
    # Neither branch is allowed to stop an actual installer.
    root("jobs=$(systemctl list-units --all 'solo-vps-maintenance-*.service' --no-legend); test -z \"$jobs\"; "
         "if pgrep -x dpkg; then exit 1; fi")
    need(base.is_file() and not base.is_symlink(), "no base")
    power_down()
    image = work / "os.qcow2"
    meta = json.loads(p.lab.output("qemu-img", "info", "--output=json", image))
    need(meta["format"] == "qcow2" and meta["backing-filename"] == base.name, "unexpected guest")
    base.replace(image)
    launch()
    root("test ! -e " + ZONE)
    print("PASS discarded only the verified fault overlay")


def race(plan, expire):
    root(f"echo pause >{ZONE}/mode; test ! -e {ZONE}/downloaded; test ! -e {ZONE}/continue")
    req = request(plan, 120 if expire else 360)
    authorize(req)
    reason = "PERMIT_EXPIRED" if expire else "NOT_AUTHORIZED"
    with ThreadPoolExecutor(1) as pool:
        outcome = pool.submit(command, "run", actor=True, expect=reason)
        try:
            for _ in range(90):
                if outcome.done():
                    outcome.result()
                    raise RuntimeError("worker missed pause")
                if invoke("sudo -n test -f " + ZONE + "/downloaded", check=False).returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("archive pause missing")
            command("run", actor=True, expect="OPERATION_ACTIVE")
            if expire:
                for _ in range(85):
                    status = command("status", actor=True, expect=("READY", "PERMIT_EXPIRED"))
                    if status["reason_code"] == "PERMIT_EXPIRED":
                        break
                    time.sleep(2)
                need(status["reason_code"] == "PERMIT_EXPIRED", "clock")
            else:
                command("revoke", "--operation", req["operation"], expect="REVOKED")
        finally:
            root(f"touch {ZONE}/continue")
        outcome.result()
    if expire:
        command("revoke", "--operation", req["operation"], expect="REVOKED")
    root(f"unlink {ZONE}/downloaded; unlink {ZONE}/continue; "
         "test ! -e /var/lib/solo-vps-maintenance/package.json; "
         "test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    print("PASS post-download admission refusal", reason)


def before():
    real_guest()
    plan = command("plan", expect="PACKAGE_PLAN")
    packages, workloads = package_inventory(), containers()
    initial_log = root("sha256sum /var/log/dpkg.log")
    race(plan, expire=False)
    race(plan, expire=True)
    root(f"echo before >{ZONE}/mode")
    req = request(plan)
    authorize(req)
    command("run", actor=True, expect="CHECK_MAINTENANCE")
    root(f"test -f {ZONE}/armed; test ! -e {ZONE}/entry")
    command("status", actor=True, expect="ADMITTED")
    command("run", actor=True, expect="CHECK_PACKAGE_STATE")
    command("revoke", "--operation", req["operation"], expect="ALREADY_ADMITTED")
    need(packages == package_inventory() and workloads == containers(), "interrupted job changed host")
    root("test -s /var/lib/solo-vps/operation-guard/reservation.json")
    need(root("sha256sum /var/log/dpkg.log") == initial_log, "installer activity")
    print("PASS admitted, interrupted before installer, no retry and reservation retained")
    # Isolate the missing-receipt cases to this cold overlay. Neither side
    # may turn a missing record into authority to repeat an installation.
    proof = """sha256sum /var/lib/solo-vps-agent/permission.json /var/lib/solo-vps-maintenance/package.json \\
/var/lib/solo-vps/operation-guard/reservation.json"""
    marker = root(proof)
    for filename, reason in (("/var/lib/solo-vps-agent/permission.json", "PERMIT_MISSING"),
                             ("/var/lib/solo-vps-maintenance/package.json", "OTHER_WRITER")):
        hold = filename + ".lab-held"
        root(f"test ! -e {hold}; mv -T -- {filename} {hold}")
        try:
            command("run", actor=True, expect=reason)
            root(f"test ! -e {filename}; test ! -e {ZONE}/entry")
        finally:
            root(f"test ! -e {filename}; mv -T -- {hold} {filename}")
        need(root(proof) == marker, "missing receipt created a side effect")
    boot = invoke("cat /proc/sys/kernel/random/boot_id").stdout
    power_down()
    p.launch("prod")
    for _ in range(150):
        time.sleep(2)
        result = invoke("sudo -n systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                        check=False)
        if result.returncode == 0 and result.stdout.strip() and boot != result.stdout:
            break
    else:
        raise RuntimeError("no different boot")
    p.login("prod")
    command("run", actor=True, expect="NEW_BOOT")
    command("status", actor=True, expect="ADMITTED")
    need(root(proof) == marker and package_inventory() == packages, "admitted job repeated on boot")
    root(f"test ! -e {ZONE}/entry")
    print("PASS missing permission or package record and a different boot deny a second attempt")



def disconnect(permit):
    """Disconnect only the lab SSH client after admission, letting the transient unit continue."""
    import subprocess
    from v17_agent import CLI
    real_guest()
    before = root("sha256sum /var/log/dpkg.log")
    # Keep all pin, user, port, lab marker and host key checks from pair.invoke.
    args = list(p.invoke("prod", "true").args)
    need(args[-1].endswith("\ntrue") and args[-2] == "ops@127.0.0.1", "unexpected client")
    args[-1] = args[-1][:-4] + "exec sudo -n -u " + ACCOUNT + " -- " + CLI + "run --json"
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as client:
        try:
            for _ in range(120):
                need(client.poll() is None, "client left before admission")
                if invoke(f"sudo -n test -f {ZONE}/waiting", check=False).returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("missed admission pause")
            current = command("status", actor=True, expect="ADMITTED")
            need(current["operation"] == permit["operation"] and client.poll() is None, "foreign job")
            client.kill()
            need(client.wait(10) < 0 and not client.stdout.read(), "command replied before disconnect")
            p.login("prod")
            root(f"test ! -e {ZONE}/entry && test ! -e {ZONE}/completed || exit 1")
            need(root("sha256sum /var/log/dpkg.log") == before, "installer already ran")
            command("revoke", "--operation", permit["operation"], expect="ALREADY_ADMITTED")
            # Wait on the guest's two clocks without adjusting either. Admission
            # has committed, but the real package call is still paused.
            elapsed = int(permit["duration"])
            need(elapsed == 150, "unexpected permit duration")
            clocks = """python3 -IB -c 'import time; print(int(time.time()), int(time.clock_gettime(time.CLOCK_BOOTTIME)))'"""
            deadline = time.monotonic() + elapsed + 15
            while time.monotonic() < deadline:
                wall, uptime = map(int, invoke(clocks).stdout.split())
                if wall >= permit["expires"] and uptime >= permit["uptime"] + elapsed:
                    break
                time.sleep(5)
            else:
                raise RuntimeError("guest expiry not observed")
            late = command("status", actor=True, expect="ADMITTED")
            need(late["operation"] == permit["operation"] and root("sha256sum /var/log/dpkg.log") == before,
                 "unexpected state at expiry")
            root(f"test ! -e {ZONE}/entry && test ! -e {ZONE}/completed || exit 1")
            print("PASS both guest clocks past expiry after admission, before installer")
        finally:
            if client.poll() is None:
                client.kill()
                client.wait(10)
            root(f"test -f {ZONE}/waiting && touch {ZONE}/continue")
    for _ in range(300):
        if invoke(f"""sudo -n test -f {ZONE}/completed
units=$(sudo -n systemctl list-units --all 'solo-vps-maintenance-*.service' --no-legend)
test -z "$units" """, check=False).returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("check transient service before continuing")
    root(f"test -f {ZONE}/entry && test -f {ZONE}/completed || exit 1")
    # The transient process may have exited while the original caller still
    # holds the lease in end(). Retry only this documented contention case.
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        status = command("status", actor=True, expect=("ADMITTED", "CHECKED", "DONE", "OPERATION_ACTIVE"))
        if status["reason_code"] != "OPERATION_ACTIVE":
            need(status["operation"] == permit["operation"], "changed operation")
            result = command("run", actor=True, expect=("REPEAT", "RECONCILED", "OPERATION_ACTIVE"))
            if result["reason_code"] != "OPERATION_ACTIVE":
                break
        time.sleep(1)
    else:
        raise RuntimeError("inspect original caller and lease before continuing")
    need(result["operation"] == permit["operation"] and result["phase"] == "DONE" and
         result["changes"] == 0 and result["installer"] == "SUCCESS", "connection loss caused new effect")
    print("PASS disconnected SSH client after admission, reconciled via a new connection", status["phase"])
    return result


def claim_only():
    """An admitted request that never reached INSTALLING cannot be resumed."""
    real_guest()
    p.fixture("probe", "heartbeat")
    plan = command("plan", expect="PACKAGE_PLAN")
    permit = request(plan)
    authorize(permit)
    packages, workloads = package_inventory(), containers()
    history = root("sha256sum /var/log/dpkg.log")
    command("run", actor=True, expect="CHECK_MAINTENANCE")
    root(f"test -f {ZONE}/armed; test ! -e {ZONE}/entry")
    state = command("status", actor=True, expect="ADMITTED")
    need(state["operation"] == permit["operation"], "admission mismatch")
    command("run", actor=True, expect="OWNER_REVIEW_REQUIRED")
    prefix = "sudo -n /opt/solo-vps-agent/bin/solo-vps maintenance "
    args = " ubuntu --json --exclusive --restore-tested --approve-plan " + permit["plan_id"]
    pending = invoke(prefix + "status --json", check=False)
    report = json.loads(pending.stdout)
    need(pending.returncode == 2 and report["reason_code"] == "MAINTENANCE_PENDING"
         and report["phase"] == "ARMED" and report["package_state"] == "BEFORE"
         and report["next_action"] == "REVIEW_CANCEL", "unsafe resume advice")
    blocked = invoke(prefix + "resume" + args, check=False)
    need(blocked.returncode == 2 and json.loads(blocked.stdout)["reason_code"] == "OWNER_CANCEL_REQUIRED",
         "owner resume started installation")
    root("test -s /var/lib/solo-vps/operation-guard/reservation.json")
    cancelled = json.loads(invoke(prefix + "cancel" + args).stdout)
    need(cancelled["reason_code"] == "CANCELLED" and cancelled["changes"] == 0, "owner cancellation")
    done = command("status", actor=True, expect="CANCELLED")
    need(done["operation"] == state["operation"], "different permission")
    command("run", actor=True, expect="NOT_AUTHORIZED")
    root(f"test ! -e {ZONE}/entry; test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    need(root("sha256sum /var/log/dpkg.log") == history
         and packages == package_inventory() and workloads == containers(), "claim caused effects")
    p.fixture("probe")
    print("PASS crash after ADMITTED with ARMED, both resumes blocked, exact owner cancellation, no upgrades")


def finish_receipt():
    real_guest()
    p.fixture("probe", "heartbeat")
    plan = command("plan", expect="PACKAGE_PLAN")
    before = package_inventory()
    count = root("stat -c %s /var/log/dpkg.log").decode().strip()
    permit = request(plan)
    authorize(permit)
    command("run", actor=True, expect="EXECUTOR_UNAVAILABLE")
    status = command("status", actor=True, expect="CHECKED")
    need(status["operation"] == permit["operation"] and status["installer"] == "SUCCESS"
         and status["next_action"] == "CHECK_RESERVATION", "initial result")
    root(f"test -f {ZONE}/completed; test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    marker = "sha256sum /var/lib/solo-vps-maintenance/package.json /var/log/dpkg.log"
    witness = root(marker)
    expected = before.copy()
    for row in permit["packages"]:
        name = row["name"] if row["name"] in before else row["name"] + ":" + row["architecture"]
        need(expected[name] == row["installed"], "wrong version before")
        expected[name] = row["target"]
    lines = root(f"tail -c +{int(count)+1} /var/log/dpkg.log").decode().splitlines()
    need(sorted((r[3].split(":")[0], r[4], r[5]) for r in map(str.split, lines) if len(r) > 5 and r[2] == "upgrade")
         == sorted((r["name"], r["installed"], r["target"]) for r in permit["packages"]), "unexpected changes")
    boot = invoke("cat /proc/sys/kernel/random/boot_id").stdout
    power_down()
    p.launch("prod")
    for _ in range(150):
        time.sleep(2)
        result = invoke("sudo -n systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                        check=False)
        if result.returncode == 0 and result.stdout.strip() and boot != result.stdout:
            break
    else:
        raise RuntimeError("no new boot")
    p.login("prod")
    command("run", actor=True, expect="NEW_BOOT")
    command("finish-receipt", "--operation", permit["operation"], actor=True, expect="ACTION_NOT_ALLOWED")
    command("finish-receipt", "--operation", "0"*64, expect="REVIEW_BOTH_RECORDS")
    closed = command("finish-receipt", "--operation", permit["operation"], expect="RECEIPT_CLOSED")
    need(closed["operation"] == status["operation"] and closed["phase"] == "DONE"
         and closed["installer"] == "SUCCESS" and not closed["live_probe"], "receipt mismatch")
    command("finish-receipt", "--operation", permit["operation"], expect="REPEAT")
    command("run", actor=True, expect="REPEAT")
    need(root(marker) == witness and not root("dpkg --audit") and package_inventory() == expected, "duplicate effect")
    print("PASS post-release interruption, new boot, owner-only accounting and unchanged installation")


if __name__ == "__main__":
    for name in sys.argv[1:]:
        {"first": lambda: start("before"), "second": lambda: start("after"), "before": before,
         "third": lambda: start("receipt"), "finish": finish_receipt,
         "fourth": lambda: start("manual"), "manual": lambda: apply(lost=True, manual=True),
         "fifth": lambda: start("disconnect"), "connection": lambda: apply(cut=disconnect),
         "sixth": lambda: start("claim"), "cancel": claim_only,
         "after": lambda: apply(lost=True), "discard": discard}[name]()
