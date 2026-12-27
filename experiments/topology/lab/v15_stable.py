"""Exercise the maintenance frontend against two qualified historical Stable answers."""
import sys

from v15_control import checked, cli, containers, execute, history, invoke, need, package_inventory


def pending_files():
    return invoke("sudo -n sha256sum /var/lib/solo-vps/operation-guard/reservation.json "
                  "/var/lib/solo-vps/operation-guard/stable-job.json").stdout


def step(target, interrupt):
    checked()
    plan = cli("plan", "coolify", feed=target, expected="STABLE_PATCH")
    key = plan["plan_id"]
    need(plan["target"] == target, "wrong update")
    print("PASS reviewed", plan["installed"], target, "migrations", plan["migrations"])
    history.checkpoint(plan["installed"])
    before = containers()
    packages = package_inventory()
    need(cli("plan", "coolify", feed=target) == plan, "stale decision")
    execute("apply", "coolify", "0"*64, feed=target, expected="PLAN_CHANGED")
    if interrupt:
        execute("apply", "coolify", key, feed=target, fault="stable", expected="CHECK_OPERATION")
        stopped = cli("plan", "coolify", feed=target, expected="TRANSACTION_PENDING")
        need(stopped["plan_id"] == key and stopped["phase"] == "verifying", "missing cursor")
        prior = pending_files()
        cli("plan", "docker", expected="GUIDED_HOST_BUSY_OR_UNSUPPORTED")
        execute("cancel", "coolify", key, feed=target, expected="CANCEL_UNSAFE")
        need(len(prior.splitlines()) == 2 and pending_files() == prior, "changed pending job")
    result = execute("resume" if interrupt else "apply", "coolify", key, feed=target, expected="UPDATED")
    need(result["target"] == target and result["plan_id"] == key, "wrong checkpoint")
    same = cli("plan", "coolify", feed=target, expected="CURRENT")
    need(same["target"] == target and same["changes"] == 0, "not current")
    new = containers()
    need(len(new) == len(before) and len(set(new) - set(before)) == 1, "unexpected workload changes")
    need(package_inventory() == packages, "package drift")
    checked()
    print("PASS Stable and independent application data checks", target)


if __name__ == "__main__":
    for version in sys.argv[1:]:
        need(version in ("4.7.11", "4.7.13"), "historical Stable answer required")
        step(version, version == "4.7.13")
