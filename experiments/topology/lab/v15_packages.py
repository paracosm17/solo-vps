"""Operator decisions, interruptions and package effects on one disposable guest."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sys
import time

from v15_control import checked, cli, containers, execute, invoke, need, p, package_inventory, security_component


def private_copy():
    data = p.HOME / "copy.age"
    need(data.is_file() and data.stat().st_size > 1024 and (p.HOME / "copy.agekey").is_file(), "checkpoint")
    return p.lab.owned(p.work("prod"))


def power_down():
    work = private_copy()
    p.login("prod")
    p.lab.monitor(work, "system_powerdown")
    for _ in range(300):
        if p.lab.stopped(work):
            break
        time.sleep(1)
    need(p.lab.stopped(work), "guest still active")
    p.lab.run("qemu-img", "info", "--output=json", work / "os.qcow2", capture_output=True)
    print("PASS stopped guest, disk available")
    return work


def boot():
    p.launch("prod")
    for _ in range(120):
        time.sleep(2)
        if invoke("sudo -n systemctl is-active --quiet docker", check=False).returncode == 0:
            break
    p.login("prod")
    for _ in range(90):
        try:
            p.fixture("probe")
        except RuntimeError:
            time.sleep(2)
            continue
        break
    else:
        raise RuntimeError("application not healthy")
    # The independent application can answer while Coolify is still starting.
    for _ in range(40):
        probe = invoke("sudo -n docker inspect -f '{{.State.Health.Status}}' coolify coolify-db coolify-redis",
                       check=False)
        if probe.returncode == 0 and probe.stdout.splitlines() == [b"healthy"] * 3:
            break
        time.sleep(3)
    else:
        raise RuntimeError("panel containers not healthy")
    # Sentinel's first heartbeat may arrive after the panel is ready.
    for _ in range(12):
        if cli("status", expected=("HOST_INSPECTED", "SENTINEL_STALE"))["reason_code"] == "HOST_INSPECTED":
            break
        time.sleep(5)
    checked()


def branch():
    """The only disposable overlay in the failure branch. Never touch a real host."""
    checked()
    work = private_copy()
    base = work / "maintenance-base.qcow2"
    need(not base.exists(), "existing snapshot")
    power_down()
    (work / "os.qcow2").rename(base)
    p.lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
              "-b", base.name, "os.qcow2", cwd=work)
    boot()
    print("PASS test-only cold branch")


def discard():
    work = private_copy()
    info = json.loads(p.lab.output("qemu-img", "info", "--force-share", "--output=json", work / "os.qcow2"))
    base = work / "maintenance-base.qcow2"
    need(info["backing-filename"] == base.name and not base.is_symlink() and base.is_file(), "foreign branch")
    power_down()
    info = json.loads(p.lab.output("qemu-img", "info", "--output=json", work / "os.qcow2"))
    need(info["backing-filename"] == base.name, "wrong disk")
    # Erase only this lab overlay. Reopen the isolated, previously stopped guest.
    base.replace(work / "os.qcow2")
    boot()
    print("PASS cold lab branch discarded and original service rechecked")


def before(component):
    checked()
    plan = cli("plan", component, expected="PACKAGE_PLAN")
    need(plan["changes"] > 0 and plan["packages"], "empty upgrade")
    need(plan == cli("plan", component), "unstable plan")
    return plan["plan_id"], package_inventory(), containers(), plan


def assert_after(component, previous, workloads, plan, result, installer):
    key = plan["plan_id"]
    need(result["installer"] == installer and result["plan_id"] == key, "lost installer evidence")
    expected = previous.copy()
    for row in plan["packages"]:
        name = row["name"]
        if name not in previous:
            name += ":" + row["architecture"]
        need(previous[name] == row["installed"], "old package")
        expected[name] = row["target"]
    need(package_inventory() == expected, "unexpected installed package set")
    print("PASS exact set of installed versions", len(expected), component, len(plan["packages"]))
    now = containers()
    need([r.split()[:2] for r in now] == [r.split()[:2] for r in workloads], "replaced container")
    if component in ("ubuntu", "debian"):
        need(now == workloads, "workload process changed")
    print("workloads", len(now), "different process witness", sum(a != b for a, b in zip(now, workloads)))
    checked()
    state = cli("status")
    need(state["last_package_effect"] == "VERIFIED" and state["last_package_plan_id"] == key
         and state["last_installer"] == installer, "final receipt")
    need(cli("plan", component, expected="NO_OP")["changes"] == 0, "not converged")
    execute("apply", component, key, expected="PLAN_CHANGED")
    need(package_inventory() == expected, "stale plan mutated packages")


def attempt():
    # Run ONLY in the test branch. The worker entered INSTALLING but is killed at
    # the invocation boundary. Retrying this transaction must never run apt.
    need((private_copy() / "maintenance-base.qcow2").is_file(), "no throwaway branch")
    key, old, workloads, _ = before("docker")
    execute("apply", "docker", key, fault="before", expected="CHECK_MAINTENANCE")
    state = cli("status", expected="MAINTENANCE_PENDING")
    need(state["package_state"] == "BEFORE" and state["phase"] == "INSTALLING"
         and state["installer"] == "UNKNOWN" and state["next_action"] == "CHECK_PACKAGE_STATE", "optimistic retry")
    execute("resume", "docker", key, expected="CHECK_PACKAGE_STATE")
    execute("cancel", "docker", key, expected="VERIFY_REQUIRED")
    need(package_inventory() == old and containers() == workloads, "unexpected effects")
    p.fixture("probe")
    print("PASS unresolved installer before version change, resume and cancel both denied")


def claims():
    key, old, workloads, _ = before("docker")
    execute("apply", "docker", "0"*64, expected="PLAN_CHANGED")
    for failure, status in (("journal", "INCOMPLETE_CLAIM"), ("armed", "MAINTENANCE_PENDING")):
        execute("apply", "docker", key, fault=failure, expected="CHECK_MAINTENANCE")
        state = cli("status", expected=status)
        need(state["phase"] == "ARMED" and state["package_state"] == "BEFORE"
             and state["installer"] == "NOT_STARTED" and state["plan_id"] == key, "wrong claim")
        if failure == "armed":
            cli("plan", "coolify", expected="OPERATION_ACTIVE")
        execute("cancel", "docker", key, expected="CANCELLED")
        need(package_inventory() == old and containers() == workloads, "cancel effects")
        need(cli("plan", "docker")["plan_id"] == key, "cancel changed plan")
    print("PASS isolated unpaired and paired claim cancellation")


def foreign():
    # An inert, unprivileged process must still block the maintenance plan.
    checked()
    previous = containers()
    command = """set -eu
image=$(sudo -n docker inspect -f '{{.Image}}' coolify-db)
sudo -n docker run -d --rm --pull never --network none --read-only --user 65534:65534 \\
    --cap-drop ALL --security-opt no-new-privileges --entrypoint /bin/sleep \\
    --mount type=bind,source=/var/run/docker.sock,target=/other.sock,readonly "$image" 180"""
    ref = invoke(command).stdout.decode().strip()
    need(re.fullmatch("[0-9a-f]{64}", ref), "fixture container")
    try:
        cli("plan", "docker", expected="UNSUPPORTED_SOCKET_CLIENT")
    finally:
        invoke("sudo -n docker rm -f " + ref)
    need(containers() == previous, "other consumer changed the host")
    print("PASS rejected an additional socket consumer at a non-standard target")


def lost_replies(key):
    # The two stale bind mounts in this Ubuntu/Docker combination must require
    # exactly two automatic attempts. A host with no stale mounts is a different test.
    proxy, sensor = "coolify-proxy", "coolify-sentinel"
    ids = invoke("sudo -n docker inspect -f '{{.Id}}' " + proxy + " " + sensor).stdout.decode().splitlines()
    need(len(ids) == 2 and len(set(ids)) == 2 and all(re.fullmatch("[0-9a-f]{64}", x) for x in ids),
         "socket consumer IDs")
    first = containers()
    execute("resume", "docker", key, fault="lost", expected="CHECK_MAINTENANCE")
    info = cli("status", expected="MAINTENANCE_PENDING")
    need(info["restart_intents"] == [proxy], "missing proxy attempt")
    second = containers()
    need([r.split()[0] for r in set(second) - set(first)] == ids[:1], "expected single proxy reconnect")
    execute("resume", "docker", key, fault="stop", expected="TEST_ROUTE_UNAVAILABLE")
    need(containers() == second, "unavailable route changed other services")
    execute("resume", "docker", key, fault="lost", expected="CHECK_MAINTENANCE")
    info = cli("status", expected="MAINTENANCE_PENDING")
    need(info["restart_intents"] == [proxy, sensor], "missing Sentinel attempt")
    third = containers()
    need([r.split()[0] for r in set(third) - set(second)] == ids[1:], "expected single Sentinel reconnect")
    return third


def docker(failed=False):
    key, old, workloads, plan = before("docker")
    installer = "FAILED" if failed else "UNKNOWN"
    if failed:
        execute("apply", "docker", key, fault="drift", expected="PLAN_CHANGED")
        need(cli("plan", "docker") == plan and package_inventory() == old, "hook drift")
        invoke("sudo -n test ! -e /opt/solo-lab/tests/v15-result")
        execute("apply", "docker", key, fault="failed", expected="INSTALLER_FAILED")
        result = invoke("sudo -n cat /opt/solo-lab/tests/v15-result")
        need(result.stdout == ("RESULT_COMPLETED " + key).encode(), "no successful installer witness")
    else:
        execute("apply", "docker", key, fault="after", expected="CHECK_MAINTENANCE")
    state = cli("status", expected="MAINTENANCE_PENDING")
    need(state["package_state"] == "AFTER" and state["installer"] == installer, "post-install")
    execute("cancel", "docker", key, expected="VERIFY_REQUIRED")
    execute("apply", "docker", key, expected="MAINTENANCE_PENDING")
    before_resume = package_inventory()
    final_services = lost_replies(key) if failed else None
    result = execute("resume", "docker", key,
                     expected="VERIFIED_AFTER_INSTALLER_ERROR" if failed else "VERIFIED_AFTER_INTERRUPTION")
    need(result["exit_code"] == (2 if failed else 0) and
         result["next_action"] == ("REVIEW_INSTALLER" if failed else
                                   "REVIEW_REBOOT" if result["reboot_pending"] else "VERIFY_APPLICATION"),
         "installer outcome suppressed")
    need(before_resume == package_inventory(), "changed packages on verify")
    if failed:
        need(final_services == containers(), "duplicate restart")
        need(invoke("sudo -n docker exec coolify-sentinel curl -fsS --unix-socket "
                    "/var/run/docker.sock http://localhost/_ping").stdout.strip() == b"OK", "socket")
        p.fixture("heartbeat", "probe")
        print("PASS successful dpkg, injected failure retained, both ACKs lost and one route refused")
    assert_after("docker", old, workloads, plan, result, installer)


def security(system):
    need(system == security_component(), "different package component")
    key, old, workloads, plan = before(system)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(execute, "apply", system, key, fault="pause", expected="PACKAGES_VERIFIED")
        path = "/var/lib/solo-vps-maintenance/package.json"
        for _ in range(90):
            if task.done():
                task.result()
                raise RuntimeError("missed active worker")
            if not invoke("sudo -n grep -q INSTALLING " + path, check=False).returncode:
                break
            time.sleep(1)
        else:
            raise RuntimeError("no live reservation")
        execute("apply", system, key, expected="OPERATION_ACTIVE")
        cli("plan", "coolify", expected="OPERATION_ACTIVE")
        result = task.result()
    assert_after(system, old, workloads, plan, result, "SUCCESS")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"branch": branch, "discard": discard, "attempt": attempt, "claims": claims,
         "docker": docker, "ubuntu": lambda: security("ubuntu"), "debian": lambda: security("debian"),
         "failed": lambda: docker(True), "foreign": foreign}[step]()
