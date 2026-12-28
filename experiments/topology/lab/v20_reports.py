"""Separate owner rehearsal of Sentinel pushes, after the three-guest operator run.

Synthetic KVM guests only. Never ship test trust as a Solo VPS operation.
Check server registration, monitoring and the workloads independently.
"""
import json
import re
import sys
import time


def need(ok, message):
    if not ok:
        raise ValueError(message)


NAME = "panel.solo.test"
LINKS = {"edge": "192.168.247.2", "extra": "192.168.246.2"}
# Keep this query entirely inside the lab panel. Report only clocks, without
# addresses, names, tokens, URLs or push payloads. Keep the row IDs in memory.
QUERY = r"""
SELECT CASE WHEN id=0 THEN 0 WHEN ip='192.168.247.1' THEN 1 ELSE 2 END,
       id, (extract(epoch FROM statement_timestamp())*1000000)::bigint,
       coalesce((extract(epoch FROM sentinel_updated_at)*1000000)::bigint, 0)
  FROM servers WHERE team_id=0
   AND ((id=0 AND ip='host.docker.internal') OR
        (name='apps' AND ip='192.168.247.1' AND port::text='2222') OR
        (name='future' AND ip='192.168.246.1' AND port::text='2222'))
 ORDER BY 1
"""

# Use the native settings model and its events, like the owner's panel.
# The controller already has its private test endpoint. Never touch its URL.
ENDPOINTS = rb"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
if (config('constants.coolify.version') !== '4.7.13' ||
    config('constants.ssh.host_key_checking') !== 'enforce') exit(1);
$all=App\Models\Server::where('team_id',0)->get();
if ($all->count()!==3 || $all->where('id',0)->sole()->ip!=='host.docker.internal') exit(2);
$settings=[];
foreach (['apps'=>'192.168.247.1','future'=>'192.168.246.1'] as $name=>$ip) {
    $worker=$all->where('name',$name)->sole();
    if (!$worker->id || $worker->ip!==$ip || $worker->port!=2222 || !$worker->isSentinelEnabled()) exit(3);
    $settings[]=$worker->settings;
}
foreach ($settings as $row) {
    if ($row->sentinel_custom_url!=='https://panel.solo.test') {
        $row->sentinel_custom_url='https://panel.solo.test';
        if (!$row->save()) exit(4);
    }
}
echo 'LAB_ENDPOINTS';
"""


# Nothing here performs a test push. Each side computes a fresh, salted
# comparison value locally. Do not let pair.invoke save a private diagnostic.
BINDINGS = rb"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$all=App\Models\Server::where('team_id',0)->get();
if ($all->count()!==3 || config('constants.coolify.version')!=='4.7.13') exit(1);
$proof=[];
foreach (['host.docker.internal','192.168.247.1','192.168.246.1'] as $ip) {
    $server=$all->where('ip',$ip)->sole();
    $value=(string)$server->settings->sentinel_token;
    if (!$server->isSentinelEnabled() || strlen($value)<32) exit(2);
    $proof[]=[(int)$server->id, hash('sha256', '@NONCE@:'.$value)];
}
echo json_encode($proof, JSON_THROW_ON_ERROR);
"""


def matched(expected, seen, keys):
    import hmac
    need(len(expected) == len(seen) == len(keys) == len(set(keys)) == 3 and [k for k, _ in expected] == keys
         and expected[0][0] == 0 and len(set(seen)) == 3, "incomplete or repeated identity")
    for (_, reference), received in zip(expected, seen):
        need(re.fullmatch("[a-f0-9]{64}", reference) and hmac.compare_digest(reference, received),
             "sensor bound to a different server")


def bindings(processes, keys):
    import secrets
    nonce = secrets.token_hex(24)
    result = p.invoke("prod", "sudo -n docker exec -i coolify php",
                      BINDINGS.replace(b"@NONCE@", nonce.encode()), check=False, timeout=35)
    need(result.returncode == 0 and len(result.stdout) < 512, "unverified server settings")
    expected = json.loads(result.stdout)
    observed = []
    for node, instance in zip(("prod", "edge", "extra"), processes, strict=True):
        cid = instance.split()[0].decode("ascii")
        command = (f"exec {cid} sh -ec 'test -n \"$TOKEN\"; "
                   f"printf \"%s:%s\" {nonce} \"$TOKEN\" | sha256sum'")
        report = transfer(node, command, check=False)
        need(not report.returncode and re.fullmatch(rb"[a-f0-9]{64}\s+-\n", report.stdout),
             "sensor did not answer")
        observed.append(report.stdout[:64].decode("ascii"))
    matched(expected, observed, keys)
    need(processes == sensors(), "changed sensor during comparison")


def read_times():
    import shlex
    command = """sudo -n docker exec coolify-db sh -ec 'exec psql -XAt -v ON_ERROR_STOP=1 \
-U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' lab """ + shlex.quote(QUERY)
    lines = p.invoke("prod", command, timeout=14).stdout.splitlines()
    values = [list(map(int, row.split(b"|"))) for row in lines]
    return by_role(values)


def by_role(values):
    need([role for role, *_ in values] == [0, 1, 2] and len({t for _, _, t, _ in values}) == 1, "three sensor rows")
    keys = [k for _, k, _, _ in values]
    need(len(set(keys)) == 3 and keys[0] == 0 and min(keys[1:]) > 0, "changed server set")
    return keys, values[0][2], [stamp for _, _, _, stamp in values]


def bounds(start, previous, sampled, current):
    """Require strictly newer, recent pushes on every row with one DB clock."""
    need(sampled >= start and len(current) == len(previous) == 3 and
         all(0 <= stamp <= sampled for stamp in current), "clock or report from the future")
    return all(stamp > max(start, old) and sampled - stamp < 120_000_000
               for stamp, old in zip(current, previous))


def final_sample(keys, start, previous, final):
    current_keys, sampled, current = final
    need(keys == current_keys and sampled >= start and len(current) == len(previous) == 3 and
         all(old <= stamp <= sampled and sampled - stamp < 120_000_000
             for old, stamp in zip(previous, current)), "final sensor drift")


def readings():
    keys, now, stamps = read_times()
    need(all(0 <= stamp <= now for stamp in stamps), "report from the future")
    print("Reports less than 120s old before private setup",
          sum(now - stamp < 120_000_000 for stamp in stamps), "of 3")
    return keys


def sensor(node, invoke=None):
    invoke = invoke or p.invoke
    command = r"""sudo -n docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.State.Pid}} {{.RestartCount}} {{.State.Health.Status}} {{index .Config.Labels "coolify.managed"}}' coolify-sentinel"""
    result = invoke(node, command, check=False, timeout=12)
    if result.returncode or not re.fullmatch(rb"[0-9a-f]{64} sha256:[0-9a-f]{64} [0-9T.:-]+Z [1-9][0-9]* [0-9]+ healthy true\n",
                                             result.stdout):
        return None
    cid = result.stdout.split()[0].decode("ascii")
    endpoint = invoke(node, f"sudo -n docker exec {cid} printenv PUSH_ENDPOINT", check=False, timeout=10)
    if endpoint.returncode or endpoint.stdout != f"https://{NAME}\n".encode():
        return None
    after = invoke(node, command, check=False, timeout=12)
    return result.stdout if not after.returncode and result.stdout == after.stdout else None


def sensors():
    rows = [sensor(node) for node in p.NODES]
    need(len(rows) == 3 and all(rows) and len(set(rows)) == 3, "sensor identity")
    return rows


def wait_healthy(node):
    deadline = time.monotonic() + 165
    while time.monotonic() < deadline:
        row = sensor(node)
        if row:
            return row
        time.sleep(3)
    raise RuntimeError("check lab endpoint and sensor")


def transfer(node, command, payload=b"", *, check=True):
    return p.invoke(node, "sudo -n docker " + command, payload, timeout=45, check=check)

def plain_paths(cid, hosts, mounts):
    """Only the normal private Docker hosts file and root layer may be written."""
    import posixpath
    need(re.fullmatch("[a-f0-9]{64}", cid) and hosts == f"/var/lib/docker/containers/{cid}/hosts",
         "unexpected hosts file")
    for row in mounts:
        path = posixpath.normpath(row["Destination"])
        need(path.startswith("/") and not path.startswith("//") and path == row["Destination"] and
             not any(posixpath.commonpath((file, path)) == path
                     for file in ("/etc/hosts", "/etc/ssl/certs/ca-certificates.crt")),
             "mount overlaps test trust")


def disposable_paths(node, row):
    cid, _, _, pid, *_ = row.decode().split()
    result = transfer(node, "inspect -f '{{.HostsPath}} {{json .Mounts}}' " + cid)
    hosts, mounts = result.stdout.decode().strip().split(" ", 1)
    plain_paths(cid, hosts, json.loads(mounts))
    # Refuse parent symlinks, a bind added in the guest, or a foreign
    # hosts inode. Only this fixture owns the guest during trust setup.
    check = f"""set -euo pipefail
process=/proc/{pid}
test "$(realpath -e {hosts})" = {hosts}
test "$(stat -Lc '%d:%i' {hosts})" = "$(stat -Lc '%d:%i' "$process/root/etc/hosts")"
awk '$5=="/etc/hosts" {{n++}} $5~/^\\/etc(\\/ssl(\\/certs(\\/ca-certificates\\.crt)?)?)?$/ {{bad=1}}
    END {{exit (n!=1 || bad)}}' "$process/mountinfo"
for f in /etc /etc/hosts /etc/ssl /etc/ssl/certs /etc/ssl/certs/ca-certificates.crt
do test ! -L "$process/root$f"; done
"""
    p.invoke(node, "sudo -n bash -seu", check.encode(), timeout=12)
    need(sensor(node) == row, "replacement before lab trust")


def worker_ca(node, certificate):
    """Connect only these two mounted test sensors to the private lab panel."""
    import shlex
    address = LINKS[node]
    ready = wait_healthy(node)
    cid = ready.split()[0].decode("ascii")
    endpoint = f"https://{NAME}/api/health"
    probe = f"curl -qfsS --noproxy '*' --max-time 8 --output /dev/null --write-out '%{{http_code}}'"
    target = f"--resolve {NAME}:443:{address} {endpoint}"
    # Verify the private path and certificate before modifying the running fixture.
    setup = f"""set -eu
umask 077
area=$(mktemp -d)
trap 'rm -f "$area/ca"; rmdir "$area"' EXIT
cat > "$area/ca"
{probe} --cacert "$area/ca" {target}
"""
    test = transfer(node, f"exec -u 0 -i {cid} sh -ec " + shlex.quote(setup), certificate)
    need(test.stdout == b"200", "panel unavailable from sensor")
    previous = transfer(node, f"exec {cid} {probe} {target}", check=False)
    if previous.returncode:
        need(previous.returncode == 60 and sensor(node) == ready, "unexpected TLS failure or replacement")
        disposable_paths(node, ready)
        trust = r"""test -f /etc/ssl/certs/ca-certificates.crt
test ! -L /etc/ssl/certs/ca-certificates.crt
printf '\n' >> /etc/ssl/certs/ca-certificates.crt
cat >> /etc/ssl/certs/ca-certificates.crt"""
        transfer(node, f"exec -u 0 -i {cid} sh -ec " + shlex.quote(trust), certificate)
        transfer(node, "restart " + cid)
        updated = wait_healthy(node)
        need(updated.split()[:2] == ready.split()[:2] and updated != ready, "changed sensor")
        ready = updated
        print("PASS private certificate required test CA (curl 60)")
    else:
        need(previous.stdout == b"200", "unexpected response with existing trust")
        print("Existing private sensor anchor verified")
    # Only the disposable container gets the alias. Both peers have a dedicated
    # NIC on the controller guest. Never edit host DNS, host trust or firewall.
    disposable_paths(node, ready)
    alias = f"""set -eu
test -f /etc/hosts
test ! -L /etc/hosts
if ! grep -Fq {NAME} /etc/hosts; then
    echo '{address} {NAME}' >> /etc/hosts
fi
test "$(grep -F {NAME} /etc/hosts)" = '{address} {NAME}'
{probe} {endpoint}
"""
    result = transfer(node, f"exec -u 0 {cid} sh -ec " + shlex.quote(alias))
    need(result.stdout == b"200" and wait_healthy(node).split()[:2] == ready.split()[:2], "strict TLS")
    print("PASS private panel from", node)


def guards():
    import v17_agent
    need(v17_agent.command("status", expect="DONE")["installer"] == "SUCCESS", "unfinished agent job")
    proof = r"""set -euo pipefail
active=$(docker exec coolify-db sh -ec 'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' lab \
"SELECT count(*) FROM application_deployment_queues WHERE status IN ('queued','in_progress')")
test "$active" = 0
cd /var/lib/solo-vps/operation-guard
for f in stable-job.json reservation.json ansible-writer.json /data/coolify/.solo-vps-upgrading /etc/sudoers.d/solo-agent-lab
do test ! -e "$f" && test ! -L "$f" || exit 1; done
sha256sum setup.json stable.json /var/lib/solo-vps-agent/permission.json /var/lib/solo-vps-maintenance/package.json
cd /root/.local/share/solo-nodes
sha256sum registry.json registrations.json dispatch-*.json
ids=$(docker ps -q --no-trunc)
test -n "$ids"
docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}}' $ids | sort
"""
    rows = p.invoke("prod", "sudo -n bash -seu", proof.encode(), timeout=25).stdout
    return rows, tuple(trio.workload(name) for name in LINKS)


def panel_status():
    result = trio.link.panel("sudo -n " + trio.advisor.CLI + " nodes status --state " + trio.advisor.REGISTRY)
    reply = trio.journey.supplied(json.loads(result.stdout), "nodes", "CHECK_SERVER_ROLES")
    need(reply["runtime"] == "UNKNOWN" and reply["simulated"] is None and reply["inventory"]["panel_unavailable"] == 0 and
         reply["inventory"]["registered_workers"] == 2, "registration does not prove monitoring")


def stage():
    trio.workloads()
    panel_status()
    before = guards()
    keys = readings()
    certificate = p.invoke("prod", "sudo -n cat /opt/solo-lab/ca.crt", timeout=15).stdout
    need(re.fullmatch(rb"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]{100,4096}-----END CERTIFICATE-----\n",
                      certificate), "test CA only")
    response = p.invoke("prod", "sudo -n docker exec -i coolify php", ENDPOINTS, timeout=90)
    need(response.stdout == b"LAB_ENDPOINTS", "lab model")
    for node in LINKS:
        worker_ca(node, certificate)
    need(keys == read_times()[0] and guards() == before, "changed registration, panel or application")
    trio.workloads()


def verify():
    before = guards()
    processes = sensors()
    keys, start, previous = read_times()
    need(max(previous) <= start, "future report")
    bindings(processes, keys)
    for number in (1, 2):
        deadline = time.monotonic() + 155
        while time.monotonic() < deadline:
            current_keys, sampled, current = read_times()
            need(keys == current_keys, "server rows changed")
            if bounds(start, previous, sampled, current):
                break
            time.sleep(4)
        else:
            raise RuntimeError("missing fresh reports")
        need(processes == sensors() and before == guards(), "replacement or workload drift")
        bindings(processes, keys)
        print("PASS newer Sentinel reports from all three records", number,
              "max age ms", (sampled - min(current)) // 1000)
        start, previous = sampled, current
    trio.workloads()
    panel_status()
    need(before == guards() and processes == sensors(), "drift after reports")
    bindings(processes, keys)
    final_sample(keys, start, previous, read_times())
    need(processes == sensors(), "last sensor changed")
    print("PASS final role bindings and three recent reports")


if __name__ == "__main__":
    import pair as p
    import v20_extra as trio

    need(sys.argv[1:] in (["stage"], ["verify"], ["stage", "verify"]), "explicit lab mode required")
    trio.configure()
    for action in sys.argv[1:]:
        {"stage": stage, "verify": verify}[action]()
