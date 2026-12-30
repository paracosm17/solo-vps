"""Set up a real panel, two test resources and a separate controller in the private KVM lab."""
import contextlib
import hashlib
import io
import os
import json
import re
import shlex
import subprocess as sp
import sys
from unittest.mock import patch

import pair as p
import v14_pair as app
app.NODES = ("prod",)
import v14_checks as check
from scripts import operator_rebuild as cli, rebuild_model as model, solo_vps_cli

need = p.lab.require
ROOT = p.HOME / "rescue"
STATE = ROOT / "solo-rebuild"
PRIVATE = ROOT / "keys" / "identity"
PIN = ROOT / "archive-pin"
IMAGE = ROOT / "application.gz"
TOOL = "/opt/solo-lab/tests/v16_probe.py"
CASES = {"files": "photo", "notes": "first"}


def guest(cmd, data=b"", *, check=True):
    return app.guest("prod", cmd, data, check)


def owned():
    return p.lab.owned(p.work("prod"))


def helpers():
    p.login("prod")
    guest("python3 -IB -c " + shlex.quote(
          'import sys; sys.path.insert(0,"/opt/solo-lab/tests");import lab_guest;lab_guest.check_guest(sys.argv[1])')
          + " " + p.token("prod"))
    rev = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
    source = sp.check_output(["git", "archive", rev, "scripts", "templates/portable", "config", "ansible",
                              "bin/solo-vps", "experiments/topology/lab/v16_probe.py"], cwd=p.ROOT)
    guest("""umask 077
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /var/lib/solo-vps/operation-guard/stable-job.json
if test -e /var/lib/solo-vps-rebuild/journal.json; then
 python3 -IB -c 'import json; assert json.load(open("/var/lib/solo-vps-rebuild/journal.json"))["phase"] in ("CAPTURED","CANCELLED")'
fi
install -d -m700 /root/solo-rebuild
tar -xf - -C /root/solo-rebuild
install -m600 /root/solo-rebuild/experiments/topology/lab/v16_probe.py /opt/solo-lab/tests
""", source)
    print("PASS private recovery handlers", rev)


def sensor_profile():
    from scripts import rebuild_sensor
    inspect = "docker inspect -f '{{.Id}} {{.Image}} {{.State.Health.Status}} {{.State.StartedAt}}' coolify-sentinel"
    before = guest(inspect).stdout
    ref, image, health, started = before.decode().split()
    need(model.HEX.fullmatch(ref) and health == "healthy" and started.endswith("Z"), "expected healthy sensor")
    expected = rebuild_sensor.version(dict(version=model.VERSION, images={"coolify-sentinel": image}))
    actual = guest(f"docker exec {ref} curl -qfsS --max-time 8 http://127.0.0.1:8888/api/version")
    after = guest(inspect).stdout
    need(actual.stdout.decode().strip() == expected and before == after, "unexpected sensor process")
    print("PASS checked sensor version and image", expected, image)
    return image


def observed():
    """Request Coolify's observed patch only on a marked, unreserved synthetic guest."""
    from scripts import rebuild_journal, rebuild_sensor
    p.login("prod")
    need(sensor_profile() not in rebuild_sensor.SENTINEL_110_IDS, "already on the observed patch")
    cmd = "python3 -IB - " + shlex.quote(p.token("prod")) + " " + rebuild_journal.code()
    guest(cmd, br"""import os, sys
sys.path.insert(0, "/opt/solo-lab/tests")
import lab_guest as test
test.check_guest(sys.argv[1])
sys.path.insert(0, "/root/solo-rebuild")
from scripts import rebuild_journal as journal, rebuild_restore as target
test.need(journal.code() == sys.argv[2] and not os.path.lexists(journal.HOME)
          and not os.path.lexists(journal.RESERVATION), "claimed or changed fixture")
tag = "docker.io/coollabsio/sentinel:1.1.10"
test.docker("pull", tag)
image = test.docker("image", "inspect", "-f", "{{.Id}}", tag)
test.need(image in target.sensor.SENTINEL_110_IDS, "unqualified sensor")
before = target.sensor.instance()
target.panel.php(target.SENSOR_PROFILE + target.sensor.START["1.1.10"])
def replaced():
    ref, actual = test.docker("inspect", "-f", "{{.Id}} {{.Image}}", "coolify-sentinel").split()
    return ref != before and actual == image
test.wait_for("sensor changed", replaced)
""")
    p.fixture("sentinel-trust", "heartbeat")
    need(sensor_profile() in rebuild_sensor.SENTINEL_110_IDS, "observed patch not running")


def build():
    need(not ROOT.exists(), "existing lab")
    ROOT.mkdir(mode=0o700)
    PRIVATE.parent.mkdir(mode=0o700)
    sp.run(["age-keygen", "-o", PRIVATE], capture_output=True, check=True)
    guest("df -h /; export DEBIAN_FRONTEND=noninteractive; command -v age || "
          "apt-get -o Acquire::Retries=3 install --no-install-recommends -y age; test -x /usr/bin/age")
    image = app.images(standalone=True)
    with IMAGE.open("xb") as out:
        out.write(image)
    (ROOT / "image-pin").write_text(hashlib.sha256(image).hexdigest())
    print("PASS independent deployment image")


def retire_fixture():
    """Remove only the previous isolated canary after checking its recovery copy."""
    need((p.HOME / "copy.age").is_file() and (p.HOME / "copy.agekey").is_file(), "prior lab copy")
    p.fixture("probe")
    old = json.loads(guest("docker inspect solo-lab-app solo-lab-db").stdout)
    ids = []
    for row, name, path in zip(old, ["solo-lab-app", "solo-lab-db"], ["uploads", "pg-secret"]):
        need(row["Name"] == "/" + name and re.fullmatch("[a-f0-9]{64}", row["Id"])
             and [m["Source"] for m in row["Mounts"] if m["Type"] == "bind"] == ["/opt/solo-lab/" + path],
             "foreign workload")
        ids.append(row["Id"])
    guest("docker rm -fv " + " ".join(ids))
    # Leave unidentified or orphaned volumes for the disposable guest's teardown.
    print("PASS retired previous test-only canary")


def owner_setup():
    app.load_tools()
    data = sp.check_output(["tar", "-cf", "-", "scripts", "-C", "experiments/topology/lab",
                            "nodes_guest.py", "resource.py"], cwd=p.ROOT)
    guest("mkdir -m700 /opt/solo-lab/nodes; tar xf - -C /opt/solo-lab/nodes", data)
    app.isolate()
    check.persistent()
    try:
        for slot in CASES:
            app.initialize("prod", slot, "source")
            resource = app.enroll("prod", slot, standalone=True)
            app.wait_service("prod", resource["service"])
    finally:
        close_api()


def close_api():
    guest("docker exec -i coolify php", br"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$u=App\Models\User::where('email','owner@solo.test')->sole();
$u->tokens()->where('name','p2')->delete();
if (instanceSettings()->is_api_enabled) {
    auth()->login($u);
    session(['currentTeam'=>App\Models\Team::findOrFail(0)]);
    $form=app(App\Livewire\Settings\Advanced::class);
    $form->mount();
    $form->is_api_enabled=false;
    $form->submit();
}
if ($u->tokens()->count() || instanceSettings()->fresh()->is_api_enabled) exit(2);
""")
    print("PASS panel API off and fixture tokens removed")


def write(initial):
    for slot, key in CASES.items():
        name = key if initial else "new"
        check.web("prod", "write", name, f"201 {1 if initial else 2}|file-{name}", slot)
    proof(initial)


def proof(initial=True):
    for slot, key in CASES.items():
        check.web("prod", "read", key, f"200 1|file-{key}", slot)
        check.rows("prod", [key] if initial else [key, "new"], slot)


def former_key(*, before=False):
    """Use only the generated lab panel key for a positive and a negative SSH test."""
    p.login("prod")
    previous = ROOT / "keys" / "before.age"
    if before and not previous.exists():
        receiver = p.lab.output("age-keygen", "-y", PRIVATE)
        need(re.fullmatch(r"age1[a-z0-9]{58}", receiver), "key")
        sealed = guest("""mapfile -t keys < <(find /data/coolify/ssh/keys -name 'ssh_key@*' -type f -size +0)
test "${#keys[@]}" -eq 1
exec age -r """ + receiver + ' "${keys[0]}"').stdout
        need(sealed.startswith(b"age-encryption.org/v1\n") and len(sealed) < 8192, "old-key test")
        with previous.open("xb") as out:
            out.write(sealed)
    need(previous.is_file() and not previous.is_symlink(), "no source witness")
    with os.fdopen(os.memfd_create("disposable-key", os.MFD_CLOEXEC), "w+b") as handle:
        os.fchmod(handle.fileno(), 0o600)
        decrypt = sp.run(["age", "-d", "-i", PRIVATE, previous], stdout=handle, stderr=sp.DEVNULL)
        need(not decrypt.returncode and 0 < handle.tell() < 4096, "invalid witness")
        handle.seek(0)
        conn = sp.run(["ssh", "-F", "/dev/null", "-p", str(p.port("prod")), "-T", "-oBatchMode=yes",
                       "-oIdentitiesOnly=yes", "-oIdentityAgent=none", "-oPreferredAuthentications=publickey", "-oStrictHostKeyChecking=yes",
                       "-oGlobalKnownHostsFile=/dev/null", "-oUserKnownHostsFile=" + str(owned() / "pins"),
                       "-oConnectTimeout=10", "-i", f"/proc/{os.getpid()}/fd/{handle.fileno()}",
                       "ops@127.0.0.1", "id -un"], capture_output=True, timeout=25)
    if before:
        need(conn.returncode == 0 and conn.stdout.strip() == b"ops", "no positive SSH control")
    else:
        need(conn.returncode == 255 and b"Permission denied" in conn.stderr and b"Load key" not in conn.stderr
             and b"not accessible" not in conn.stderr, "key accepted or inconclusive")
    print("PASS old panel key", "positive control" if before else "rejected externally")


def configure(source):
    pin, = [line.split() for line in (owned() / "pins").read_text().splitlines()
            if line and not line.startswith("#")]
    need(len(pin) == 3 and pin[1] == "ssh-ed25519", "guest key")
    endpoint = dict(schema=model.FORMAT, host="127.0.0.1", port=p.port("prod"), ssh_host_key=" ".join(pin[1:]))
    model.endpoint(endpoint, True)
    STATE.mkdir(mode=0o700)
    (STATE / "host.json").write_text(json.dumps(endpoint))
    (STATE / "admin").write_bytes((owned() / "admin").read_bytes())
    if source:
        image, pg = guest("docker image inspect -f '{{.Id}}' " + app.IMAGE + " " + app.PG).stdout.decode().splitlines()
        recipient = p.lab.output("age-keygen", "-y", PRIVATE)
        inventory = dict(schema=model.FORMAT, recipient=recipient, services=[
            dict(slot=slot, service=check.service("prod", slot), image=image, postgres=pg) for slot in CASES])
        (STATE / "inventory.json").write_text(json.dumps(model.owner(inventory)))
    print("PASS separate operator, pinned host and workspace")


def invoke(action, key=None, *, want=None, archive=None, sha=None, identity=PRIVATE, lost="NONE"):
    original = cli.remote_command
    token = p.token("prod") if action != "inspect" else None

    def command(unit):
        actual = original(unit)
        need(actual[-1] == cli.HANDLER, "production handler changed")
        return [*actual[:-1], TOOL, token, lost]

    args = ["rebuild", action, "--json"]
    if action != "inspect":
        args.extend(("--lab", "--state", str(STATE)))
    if key:
        args.extend(("--approve-plan", key, "--exclusive"))
        if action == "isolate":
            args.append("--console")
        if action == "restore":
            args.append("--old-host-fenced")
    if action in cli.COPY:
        args.extend(("--archive", str(archive or ROOT / "generation.age"), "--sha256", sha or PIN.read_text(),
                     "--identity", str(identity)))
    out = io.StringIO()
    with patch.object(cli, "remote_command", command), contextlib.redirect_stdout(out):
        code = solo_vps_cli.main(args)
    doc = json.loads(out.getvalue())
    need(doc["schema"] == model.FORMAT and doc["exit_code"] == code and doc["request_ok"] == (code == 0),
         "malformed result")
    print(action, lost, doc["reason_code"], doc.get("phase", "-"), doc.get("changes", "-"), flush=True)
    if lost not in ("NONE", "FOREIGN_PANEL_KEY", "FOREIGN_DB_KEY", "FOREIGN_REGISTRY",
                    "FOREIGN_SENSOR_IMAGE", "SERVICE_TIMEOUT", "SLOW_APPROVAL"):
        need(code == 2 and doc["reason_code"] == "RETRY_STATUS", "lost response")
    elif want:
        need(doc["reason_code"] == want, "wrong code, expected " + want)
    else:
        need(code == 0, "request refused")
    return doc


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"code": helpers, "build": build, "retire": retire_fixture, "admin": owner_setup, "seed": lambda: write(True),
         "before": lambda: former_key(before=True), "configure": lambda: configure(True), "preview": lambda: invoke("capture-plan"),
         "sensor": sensor_profile, "observed": observed, "status": lambda: invoke("status")}[step]()
