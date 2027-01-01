"""On one marked guest, test an owner on a different host and a UID with two exact sudo commands."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
import sys
import time

import pair as p
import copy_data
from v15_control import invoke, need, containers, package_inventory, security_component

BASE = "946328835aa679201f3e7e78720eb9c066c86303"
HERE = "/opt/solo-vps-agent"
ACCOUNT = "solo-agent"
POLICY = "/etc/sudoers.d/solo-agent-lab"
PROGRAM = "/usr/bin/python3 -IB /opt/solo-vps-agent/scripts/maintenance_agent.py"
CLI = HERE + "/bin/solo-vps autopilot maintenance "
SIGNER = p.HOME / "issuer"


def real_guest():
    w = p.lab.owned(p.work("prod"))
    need(w.name == "current" and p.lab.monitor(w, "query-status")["running"], "not our guest")
    invoke("""sudo -n python3 -IB -c 'import sys; sys.path.insert(0,"/opt/solo-lab/tests"); import lab_guest; lab_guest.check_guest(sys.argv[1])' """ + p.token("prod"))


def prepare(*, expansion=False):
    p.BASE = BASE
    disk, checksum = p.lab.image(p.HOME, "24.04")
    need(not p.work("prod").exists(), "expected empty lab")
    print("lab image", checksum)
    p.start("prod", disk, expansion=expansion)
    p.pin("prod")
    p.provision(bundle=p.HOME / "controller.bundle")
    p.fixture("probe")
    copy_data.backup()
    print("PASS independent rehearsal before agent enrollment")


def root(script, data=b""):
    return invoke("sudo -n bash -euo pipefail -c " + shlex.quote("umask 077\n" + script), data).stdout


def install():
    real_guest()
    p.login("prod")
    need(copy_data.ARCHIVE.is_file() and copy_data.PRIVATE.is_file(), "missing backup")
    root("""for file in /opt/solo-vps-agent /etc/solo-vps-agent /var/lib/solo-vps-agent /etc/sudoers.d/solo-agent-lab \
/var/lib/solo-vps-maintenance /var/lib/solo-vps/operation-guard/reservation.json; do
 test ! -e "$file" && test ! -L "$file" || exit 1
done
if getent passwd solo-agent; then exit 1; fi""")
    need(not SIGNER.exists() and not SIGNER.with_suffix(".pub").exists(), "previous authority")
    sp.run(["ssh-keygen", "-q", "-t", "ed25519", "-C", "isolated-owner", "-N", "", "-f", SIGNER],
           check=True, capture_output=True)
    public = SIGNER.with_suffix(".pub").read_bytes()
    root("""useradd -m -s /bin/sh solo-agent
install -d -m700 /etc/solo-vps-agent /var/lib/solo-vps-agent
set -C
cat >/etc/solo-vps-agent/owner.pub
test "$(stat -c %a /etc/solo-vps-agent/owner.pub)" = 600""", public)
    checkout()
    rule = f"{ACCOUNT} ALL=(root) NOPASSWD:NOSETENV: {PROGRAM} status, {PROGRAM} run\n"
    root(f"""stage=$(mktemp -d /etc/solo-agent.XXXXXXXX)
trap 'rm -f "$stage/check"; rmdir "$stage"' EXIT
cat >"$stage/check"
chmod 0440 "$stage/check"
visudo -cf "$stage/check"
test ! -e {POLICY}
ln "$stage/check" {POLICY}
visudo -c""", rule.encode())
    print("PASS two exact sudo entries, private issuer outside guest")


def checkout():
    real_guest()
    rev = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    source = sp.check_output(["git", "archive", rev, "bin", "scripts", "ansible", "templates", "config"], cwd=p.ROOT)
    root("""test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /var/lib/solo-vps-agent/permission.json
test ! -e /opt/solo-vps-agent
umask 022
mkdir /opt/solo-vps-agent
tar -xf - -C /opt/solo-vps-agent --no-same-owner --no-same-permissions
unsafe=$(find /opt/solo-vps-agent \\( ! -user root -o -perm /022 -o -type l \\) -print -quit)
test -z "$unsafe"
test -x /opt/solo-vps-agent/bin/solo-vps""", source)
    # Only adapt the address check on this private lab guest. No production
    # fallback, environment variable or alternate command is part of the executor.
    code = sp.check_output(["git", "show", rev + ":scripts/setup_host.py"], cwd=p.ROOT)
    suffix = b'\n\ndef usable_addresses():\n    return [str(ip) for ip in local_addresses() if str(ip) == "' + p.lab.GUEST.encode() + b'"]\n'
    original = hashlib.sha256(code).hexdigest()
    adapted = hashlib.sha256(code + suffix).hexdigest()
    root(f"""cd /opt/solo-vps-agent/scripts
echo '{original}  setup_host.py' | sha256sum -c -
cat >>setup_host.py
echo '{adapted}  setup_host.py' | sha256sum -c -""", suffix)
    print("PASS private IPv4 fixture, operator and package code from", rev)


def command(*args, actor=False, expect=None, data=b""):
    prefix = ("sudo -n -u " + ACCOUNT + " -- ") if actor else "sudo -n -- "
    result = invoke(prefix + CLI + shlex.join(args) + " --json", data, check=False)
    need(result.returncode in (0, 2), "command exit")
    doc = json.loads(result.stdout)
    need(doc.get("request_ok") is (result.returncode == 0) and doc["exit_code"] == result.returncode
         and doc["schema"] == "solo-vps.delegation.v1", "wrong response")
    need(not ({"signature", "host", "key", "uid", "environment", "private_key"} & set(doc)), "private output")
    if actor:
        need("request" not in doc and len(result.stdout) < 1024, "unnecessary disclosure")
    outcomes = (expect,) if isinstance(expect, str) else expect
    code = doc["reason_code"]
    print("agent" if actor else "admin", args[0], code if re.fullmatch("[A-Z_]{1,48}", code) else "unexpected")
    if outcomes is not None:
        need(code in outcomes, "unexpected outcome for " + args[0])
    else:
        need(result.returncode == 0, "failed operation")
    return doc


def request(plan, ttl=900):
    system = security_component()
    doc = command("request", "--agent", ACCOUNT, "--lifetime", str(ttl), "--approve-plan", plan["plan_id"],
                  "--exclusive", "--restore-tested", expect="SIGNATURE_REQUIRED")["request"]
    need(doc["plan_id"] == plan["plan_id"] and doc["packages"] == plan["packages"] and doc["duration"] == ttl
         and doc["agent"] == ACCOUNT and doc["action"] == system + ".install-security-plan"
         and doc["schema"] == "solo-vps-" + system + "-v1" and doc["exclusive"] and doc["restore_tested"], "incorrect request")
    return doc


def sign(request, *, wrong_system=False):
    system = security_component()
    if wrong_system:
        system = "debian" if system == "ubuntu" else "ubuntu"
    framed = json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n"
    return sp.run(["ssh-keygen", "-Y", "sign", "-n", "solo-vps-" + system + "-v1", "-f", SIGNER],
                  check=True, input=framed.encode(), capture_output=True).stdout


def authorize(request, signature=None, expect="AUTHORIZED"):
    return command("authorize", "--operation", request["operation"], "--signature-stdin",
                   data=signature or sign(request), expect=expect)


def privileges():
    real_guest()
    # Paths here are fixture inputs only. No credential is printed or passed to the untrusted client.
    for path in ("/etc/solo-vps-agent/owner.pub", "/var/lib/solo-vps-agent/permission.json",
                 "/var/lib/solo-vps/operation-guard/setup.json", "/home/ops/.ssh/authorized_keys",
                 "/data/coolify/source/.env"):
        root("test -s " + path)
        need(invoke(f"sudo -n -u {ACCOUNT} -- test -r {path}", check=False).returncode == 1, "reader isolation")
    checks = [
        "test -w /var/run/docker.sock",
        "test -w /opt/solo-vps-agent/scripts/maintenance_agent.py",
        "test -w /opt/solo-vps-agent/scripts",
        "sudo -n -- /usr/bin/true",
        "sudo -n -- " + PROGRAM + " run --help",
        "sudo -n -- " + PROGRAM + " request",
        "sudo -n -- " + CLI + "plan",
        "sudo -n -- " + HERE + "/bin/solo-vps maintenance resume " + security_component(),
    ]
    for check in checks:
        need(invoke(f"sudo -n -u {ACCOUNT} -- {check}", check=False).returncode == 1, "agent privileges")
    root("visudo -c >/dev/null; test ! -f /etc/solo-vps-agent/owner")
    print("PASS unprivileged UID denied secret, receipt, checkout write, Docker socket and extra sudo commands")


def refusals():
    real_guest()
    previous = package_inventory()
    workloads = containers()
    first = command("plan", expect="PACKAGE_PLAN")
    need(first["changes"] > 0, "security updates required")
    command("run", actor=True, expect="PERMIT_MISSING")
    rejected = request(first)
    privileges()
    command("run", actor=True, expect="NOT_AUTHORIZED")
    authorize(rejected, sign(dict(rejected, agent="different")), "SIGNATURE_INVALID")
    authorize(rejected, sign(rejected, wrong_system=True), "SIGNATURE_INVALID")
    authorize(rejected)
    authorize(rejected, expect="NO_OP")
    command("status", actor=True, expect="READY")
    command("revoke", "--operation", rejected["operation"], expect="REVOKED")
    command("run", actor=True, expect="NOT_AUTHORIZED")
    brief = request(first, 18)
    need(brief["operation"] != rejected["operation"] and brief["generation"] == rejected["generation"] + 1,
         "old permission reused")
    authorize(brief, sign(rejected), "SIGNATURE_INVALID")
    authorize(brief)
    time.sleep(19)
    command("run", actor=True, expect="PERMIT_EXPIRED")
    command("revoke", "--operation", brief["operation"], expect="REVOKED")
    need(package_inventory() == previous and containers() == workloads and first == command("plan"), "side effect")
    root("test ! -e /var/lib/solo-vps-maintenance/package.json; "
         "test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    print("PASS unsigned, revoked, replayed and expired requests refused without side effects")


def owner_check(req):
    """Reconcile an admitted job as the owner and stop just before releasing the ticket."""
    cli = HERE + "/bin/solo-vps maintenance resume " + security_component()
    cli += " --exclusive --restore-tested --json --approve-plan "
    journal = root("sha256sum /var/log/dpkg.log")
    first = invoke("sudo -n -- " + cli + req["plan_id"], check=False)
    need(first.returncode == 77, "missing release interruption")
    root("test -f /opt/solo-lab/agent-fault/releasing; test -s /var/lib/solo-vps/operation-guard/reservation.json")
    observed = command("status", actor=True, expect="CHECKED")
    need(observed["next_action"] == "CHECK_RESERVATION", "premature receipt advice")
    command("finish-receipt", "--operation", req["operation"], expect="REVIEW_BOTH_RECORDS")
    second = invoke("sudo -n -- " + cli + req["plan_id"], check=False)
    result = json.loads(second.stdout)
    need(second.returncode == result["exit_code"] == 2 and result["request_ok"] is False
         and result["reason_code"] == "VERIFIED_AFTER_INTERRUPTION" and result["installer"] == "UNKNOWN"
         and result["changes"] == 0 and result["next_action"] == "REVIEW_INSTALLER",
         "manual reconciliation hid uncertainty")
    need(root("sha256sum /var/log/dpkg.log") == journal, "manual reconciliation invoked dpkg")
    print("PASS owner and delegated paths report a missing result, no second installer invocation")


def apply(lost=False, manual=False, cut=None):
    real_guest()
    p.fixture("probe", "heartbeat")
    before = package_inventory()
    workloads = containers()
    plan = command("plan", expect="PACKAGE_PLAN")
    log = root("stat -c %s /var/log/dpkg.log").decode().strip()
    need(log.isdigit(), "package history")
    req = request(plan, 150 if cut else 900)
    authorize(req)
    if cut is not None:
        result = cut(req)
    elif lost:
        result = command("run", actor=True, expect="CHECK_MAINTENANCE")
        need(result["exit_code"] == 2, "lost result")
        root("test -f /opt/solo-lab/agent-fault/completed")
        need(command("status", actor=True)["phase"] == "ADMITTED", "lost operation")
        command("revoke", "--operation", req["operation"], expect="ALREADY_ADMITTED")
        if manual:
            owner_check(req)
            result = command("status", actor=True, expect="DONE")
        else:
            result = command("run", actor=True, expect="RECONCILED")
        need(result["exit_code"] == 2 and result["installer"] == "UNKNOWN" and result["changes"] == 0
             and result["next_action"] == "REVIEW_INSTALLER", "unknown result hidden")
    else:
        with ThreadPoolExecutor(2) as pool:
            allowed = ("PACKAGES_VERIFIED", "OPERATION_ACTIVE", "MAINTENANCE_PENDING",
                       "CHECK_MAINTENANCE", "OWNER_REVIEW_REQUIRED", "REPEAT")
            jobs = [pool.submit(command, "run", actor=True, expect=allowed) for _ in range(2)]
            outcomes = [f.result() for f in jobs]
        winners = [r for r in outcomes if r["reason_code"] == "PACKAGES_VERIFIED"]
        need(len(winners) == 1 and winners[0]["installer"] == "SUCCESS"
             and winners[0]["changes"] == len(req["packages"]), "single grant admission")
        result, = winners
    need(result["operation"] == req["operation"] and result["phase"] == "DONE", "not reconciled")
    expected = before.copy()
    for pkg in req["packages"]:
        key = pkg["name"]
        if key not in before:
            key += ":" + pkg["architecture"]
        need(expected[key] == pkg["installed"], "installed package drift")
        expected[key] = pkg["target"]
    need(package_inventory() == expected and workloads == containers(), "unexpected mutation")
    need(not root("dpkg --audit"), "incomplete package installation")
    installed = root(f"tail -c +{int(log)+1} /var/log/dpkg.log").decode().splitlines()
    effects = [r.split()[3:] for r in installed if len(r.split()) > 3 and r.split()[2] == "upgrade"]
    need(sorted((p[0].split(":")[0], p[1], p[2]) for p in effects) ==
         sorted((t["name"], t["installed"], t["target"]) for t in req["packages"]), "unexpected upgrade record")
    receipt = root("""test ! -e /var/lib/solo-vps/operation-guard/reservation.json
sha256sum /var/lib/solo-vps-agent/permission.json /var/lib/solo-vps-maintenance/package.json""")
    for _ in range(3):
        repeat = command("run", actor=True, expect="REPEAT")
        need(repeat["operation"] == req["operation"] and repeat["changes"] == 0
             and result["installer"] == repeat["installer"], "duplicate launch")
    need(root("sha256sum /var/lib/solo-vps-agent/permission.json /var/lib/solo-vps-maintenance/package.json")
         == receipt, "receipt changed on repeat")
    need(command("plan", expect="NO_OP")["changes"] == 0, "repeat plan")
    p.login("prod")
    p.fixture("probe", "heartbeat")
    need(package_inventory() == expected and workloads == containers(), "changed after receipt")
    print("PASS", result["installer"], len(req["packages"]), "updates of", len(expected),
          "package records and", len(workloads), "unchanged workloads, private DB, upload, SSH, TLS and repeat")


def outside_grant(revoked):
    root("""for file in /var/lib/solo-vps/operation-guard/reservation.json /var/lib/solo-vps-maintenance/package.json
do test ! -e "$file" && test ! -L "$file" || exit 1; done""")
    if revoked is None:
        root("""test ! -e /var/lib/solo-vps-agent/permission.json
test ! -L /var/lib/solo-vps-agent/permission.json""")
    else:
        receipt = command("status", expect="REVOKED")
        need(receipt["phase"] == "REVOKED" and receipt["operation"] == revoked, "different permission")


def test_ca_after_boot(revoked=None):
    """Coolify may recreate Sentinel during startup. Keep test trust outside every grant."""
    real_guest()
    outside_grant(revoked)
    # The first minute jobs can replace a healthy sensor after Docker is up.
    # Allow two scheduler ticks before restoring this guest's test trust.
    for _ in range(135):
        if invoke("""test "$(cut -d. -f1 /proc/uptime)" -ge 155 &&
test "$(sudo -n docker inspect -f '{{.State.Health.Status}}' coolify)" = healthy &&
test "$(sudo -n docker inspect -f '{{.State.Health.Status}}' coolify-sentinel)" = healthy""",
                  check=False).returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("check panel startup")
    inspect = "docker inspect -f '{{.Id}}' coolify-sentinel"
    for attempt in range(2):
        identity = root(inspect)
        outside_grant(revoked)
        try:
            p.fixture("sentinel-trust")
        except RuntimeError:
            outside_grant(revoked)
            if attempt or root(inspect) == identity:
                raise
        else:
            outside_grant(revoked)
            if identity == root(inspect):
                break
        print("CHECK replaced lab sensor during trust setup")
    else:
        raise RuntimeError("sensor replacement during setup")
    p.fixture("probe")
    outside_grant(revoked)
    need(identity == root(inspect), "sensor replacement during probe")
    print("PASS private test trust and fresh heartbeat before the next grant")


def restart():
    """A reboot cannot extend a ready grant."""
    real_guest()
    permit = request(command("plan", expect="PACKAGE_PLAN"))
    authorize(permit)
    original = package_inventory()
    boot = invoke("cat /proc/sys/kernel/random/boot_id").stdout
    invoke("sudo -n systemctl reboot", check=False)
    for _ in range(130):
        time.sleep(2)
        result = invoke("sudo -n systemctl is-active --quiet docker && cat /proc/sys/kernel/random/boot_id",
                        check=False)
        if result.returncode == 0 and result.stdout.strip() and boot != result.stdout:
            break
    else:
        raise RuntimeError("did not reboot")
    p.login("prod")
    command("run", actor=True, expect="NEW_BOOT")
    command("revoke", "--operation", permit["operation"], expect="REVOKED")
    need(package_inventory() == original, "package change")
    print("PASS earlier boot permission unusable")
    test_ca_after_boot(permit["operation"])


def withdraw():
    """Owner removes only this exercise's rule. The private journal is still available to root."""
    real_guest()
    result = command("status", actor=True, expect="DONE")
    need(result["installer"] == "SUCCESS", "verify installation first")
    rule = f"{ACCOUNT} ALL=(root) NOPASSWD:NOSETENV: {PROGRAM} status, {PROGRAM} run\n"
    root(f"""test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test -f {POLICY} && test ! -L {POLICY} || exit 1
test "$(stat -c '%u:%g:%a:%h' {POLICY})" = 0:0:440:1
cmp - {POLICY}
visudo -c >/dev/null
unlink {POLICY}
visudo -c >/dev/null""", rule.encode())
    for verb in ("status", "run"):
        need(invoke(f"sudo -n -u {ACCOUNT} -- sudo -n -- {PROGRAM} {verb}",
                    check=False).returncode == 1, "sudo still available")
        command(verb, actor=True, expect="EXECUTOR_UNAVAILABLE")
    owner = command("status", expect="DONE")
    need(owner == result, "receipt changed")
    p.fixture("probe")
    p.login("prod")
    print("PASS exact sudo grant removed, both delegated commands denied, owner receipt unchanged")


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"prepare": prepare, "install": install, "refusals": refusals, "restart": restart, "apply": apply,
         "withdraw": withdraw}[step]()
