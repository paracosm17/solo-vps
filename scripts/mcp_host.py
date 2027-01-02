"""Fixed read-only probe sent over the controller owner's pinned SSH connection."""
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tempfile

# The only secret-related fields returned are booleans and change markers.
QUERY = rb"""<?php
chdir('/var/www/html');
require 'vendor/autoload.php';
$app=require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
try {
    DB::beginTransaction();
    DB::statement('SET TRANSACTION READ ONLY');
    $q=json_decode(base64_decode('__INPUT__'),true,flags:JSON_THROW_ON_ERROR);
    $token=App\Models\PersonalAccessToken::whereKey($q['id'])->sole();
    if (!hash_equals($token->token,$q['hash']) || $token->paused_at
        || ($token->expires_at && $token->expires_at->isPast())) exit(2);
    $team=App\Models\Team::findOrFail($token->team_id);
    $actor=$token->tokenable;
    if (!$team->members()->where('users.id',$actor->id)->exists()) exit(2);
    auth()->setUser($actor);
    session(['currentTeam'=>$team]);
    $e=App\Models\Environment::where('uuid',$q['environment'])->sole();
    $local=App\Models\Server::whereKey(0)->where('team_id',$team->id)
        ->where('ip','host.docker.internal')->sole();
    $s=$local;
    if (isset($q['regional'])) {
        $r=$q['regional'];
        if (config('constants.coolify.version') !== '4.7.13'
            || config('constants.ssh.host_key_checking') !== 'enforce'
            || $local->uuid !== $r['controller'] || $team->id !== $r['team']) exit(2);
        if (isset($r['remote'])) {
            $w=$r['remote'];
            $s=App\Models\Server::where('team_id',$team->id)->where('uuid',$q['server'])->sole();
            $settings=$s->settings;
            // Coolify may infer BOTH on unconfigured legacy servers. Require explicit agreement.
            $role=array_key_exists('server_role',$w) ? $w['server_role'] : 'deployment';
            if (!in_array($role,['deployment','both'],true)
                || $settings->effectiveServerRole()->value !== $role
                || ($role==='both' && $settings->getRawOriginal('server_role')!=='both')) exit(2);
            $file=$s->privateKey->getKeyLocation();
            $meta=lstat($file);
            if ($file !== '/var/www/html/storage/app/ssh/keys/ssh_key@'.$w['key']
                || !$meta || realpath($file)!==$file || ($meta['mode'] & 0170077)!==0100000
                || !in_array($meta['uid'],[0,posix_geteuid(),9999],true) || $meta['nlink']!==1
                || $meta['size']>65536 || file_exists($file.'-cert.pub')) exit(2);
            $actual=App\Models\PrivateKey::generateFingerprint(file_get_contents($file));
            if (!$actual || $actual!==$s->privateKey->fingerprint
                || !hash_equals($w['key_sha256'], hash('sha256',$actual))) exit(2);
            if ($s->id === 0 || $s->ip !== $w['ip'] || (int)$s->port !== $w['port']
                || $s->user !== $w['login'] || $s->privateKey->uuid !== $w['key']
                || $s->privateKey->isWeak() || !$s->privateKey->fingerprint
                || hash('sha256',$s->privateKey->fingerprint) !== $w['key_sha256']
                || App\Models\PrivateKey::where('team_id',$team->id)->where('fingerprint',$s->privateKey->fingerprint)->count() !== 1
                || App\Models\Server::where('private_key_id',$s->private_key_id)->count() !== 1
                || $s->private_key_id === $local->private_key_id
                || $settings->is_ssh_host_key_check_disabled || $settings->ssh_host_key_pending
                || trim((string)$settings->ssh_host_key) !== $w['host_key']
                || !$s->isFunctional()) exit(2);
        }
    }
    if ($s->uuid !== $q['server']) exit(2);
    if (!$s->settings->is_reachable || !$s->settings->is_usable ||
        !App\Models\PrivateKey::whereKey($s->private_key_id)->where('team_id',$team->id)->exists()) exit(2);
    $d=$s->destinations()->where('uuid',$q['destination'])->sole();
    if (isset($q['regional']) && ($d->network !== $q['regional']['network']
        || $s->destinations()->where('network',$d->network)->count() !== 1)) exit(2);
    if ($e->project->team_id!=$team->id || $e->project->uuid!==$q['project']) exit(2);
    $apps=$e->applications()->where('name',$q['name'])->get();
    if ($apps->count()>1) exit(2);
    $a=$apps->first();
    $out=['team'=>(string)$team->id,'actor'=>(string)$actor->id,'uuid'=>$a?->uuid,
          'version'=>config('constants.coolify.version'),'id'=>$a?->id,
          'abilities'=>$token->abilities, 'create'=>$actor->can('create',[App\Models\Application::class,$e]),
          'deploy'=>$a && $actor->can('deploy',$a),'write'=>$a && $actor->can('update',$a),
          'control'=>true,'secret'=>false,'queue'=>0,'generation'=>null,'latest'=>null];
    if ($a) {
        if ($a->destination->uuid!==$d->uuid || $a->destination->server->uuid!==$s->uuid) exit(2);
        $env=$a->environment_variables()->get();
        $vars=$env->where('key',$q['variable']);
        $out['secret']=$vars->count()===1 && filled($vars->first()->value);
        $out['control']=$a->build_pack==='dockerimage' && !$a->fqdn && !$a->ports_mappings
          && !$a->settings->is_auto_deploy_enabled && !$a->settings->is_preview_deployments_enabled
          && !$a->additional_servers()->exists() && !$a->persistentStorages()->exists()
          && !$a->fileStorages()->exists() && !$a->pre_deployment_command && !$a->post_deployment_command
          && !$a->custom_docker_run_options && !$a->start_command && !$a->custom_labels
          && $env->count()===$vars->count() && $vars->count()<=1
          && ($q['variable']!=='' || $env->count()===0);
        $jobs=App\Models\ApplicationDeploymentQueue::where('application_id',(string)$a->id);
        $out['queue']=(clone $jobs)->whereIn('status',['queued','in_progress'])->count();
        $out['latest']=$jobs->orderByDesc('id')->first()?->deployment_uuid;
        $out['generation']=hash('sha256',json_encode([$a->getRawOriginal(),$a->settings->getRawOriginal(),
            $env->sortBy('id')->map(fn ($v)=>$v->getRawOriginal())->values()],JSON_THROW_ON_ERROR));
    }
    DB::rollBack();
    echo json_encode($out, JSON_THROW_ON_ERROR);
} catch (Throwable $x) {exit(2);}
"""


def docker(*args, data=None):
    cmd = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock", *args]
    return subprocess.run(cmd, input=data, capture_output=True, timeout=75, check=True,
                          env={"HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "LC_ALL": "C"}).stdout


def identity():
    return docker("inspect", "--type", "container", "-f",
                  "{{.Id}} {{.State.StartedAt}} {{.Image}}", "coolify").split()


def query(q, cid):
    script = QUERY.replace(b"__INPUT__", base64.b64encode(json.dumps(q).encode()))
    return json.loads(docker("exec", "-i", cid, "php", "-d", "display_errors=0", "-d", "log_errors=0",
                             data=script))


def candidates(uuid, application_id):
    # Current Coolify uses the UUID. Include old labels and the canonical name
    # so a stale or partially labelled container cannot look like an empty slot.
    lines = docker("ps", "-a", "--no-trunc", "--format",
                   '{{.ID}} {{.Names}} {{json (.Label "coolify.applicationUuid")}} '
                   '{{json (.Label "coolify.applicationId")}}').splitlines()
    for line in lines:
        cid, name, labels = line.decode().split(" ", 2)
        app, end = json.JSONDecoder().raw_decode(labels)
        old_id = json.loads(labels[end:])
        if app == uuid or old_id == str(application_id) or name.startswith(uuid + "-"):
            yield cid


def check_route(remote, cid):
    if remote["transport"] == "direct":
        result = subprocess.run(["/usr/sbin/ip", "-j", "-4", "route", "get", remote["ip"]],
                                capture_output=True, timeout=5, check=True).stdout
        route, = json.loads(result)
        if route.get("type", "unicast") != "unicast" or route["dev"] == "lo":
            raise ValueError()
        return
    relay = remote["relay"]
    info, = json.loads(docker("inspect", "--type", "container", cid))
    if relay["panel_ip"] not in [v["IPAddress"] for v in info["NetworkSettings"]["Networks"].values()]:
        raise ValueError()
    verify_firewall(dict(relay, bind=remote["ip"], listen=remote["port"]))


# Do not reuse the panel's SSH control socket. A successful pinned session
# proves possession of the host key and the availability of the selected key.
AUTHENTICATE = r"""
set -eu
umask 077
known=$(mktemp /tmp/solo-peer.XXXXXXXX)
trap 'rm -f -- "$known"' EXIT
printf 'solo-worker %s\n' "$1" >"$known"
ssh -F /dev/null -T -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none \
  -o ControlPath=none -o HostKeyAlias=solo-worker -o HostKeyAlgorithms=ssh-ed25519 \
  -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null -o "UserKnownHostsFile=$known" \
  -o PreferredAuthentications=publickey -o UpdateHostKeys=no -o ConnectTimeout=8 \
  -i "/var/www/html/storage/app/ssh/keys/ssh_key@$2" -p "$3" -l "$4" "$5" true
"""


def panel_query(q):
    before = identity()
    data = query(q, before[0])
    data["panel"] = hashlib.sha256(b" ".join(before)).hexdigest()
    if "remote" in q.get("regional", {}):
        remote = q["regional"]["remote"]
        check_route(remote, before[0])
        docker("exec", before[0], "sh", "-ec", AUTHENTICATE, "probe", remote["host_key"],
               remote["key"], str(remote["port"]), remote["login"], remote["ip"])
        check_route(remote, before[0])
    if identity() != before:
        raise ValueError()
    data["time"] = int(time.time())
    return data


def check_network(net, item=None):
    raw, = json.loads(docker("network", "inspect", net["id"]))
    if raw["Id"] != net["id"] or raw["Name"] != net["name"] or raw["Driver"] != "bridge":
        raise ValueError()
    if item is not None:
        links = item["NetworkSettings"]["Networks"]
        if (set(links) != {net["name"]} or links[net["name"]]["NetworkID"] != net["id"]
                or item["Id"] not in (raw.get("Containers") or {})):
            raise ValueError()


def networks(q):
    for net in q.values():
        check_network(net)
    return dict(observed=q, time=int(time.time()))


def runtime(q):
    if "network" in q:
        check_network(q["network"])
    data = {"uuid": q["uuid"], "id": q["id"]}
    data.update(running=0, runtime=None, instance=None, verified=False)
    if data["uuid"]:
        rows = list(candidates(data["uuid"], data["id"]))
        if len(rows) > 1:
            raise ValueError()
        if rows:
            item, = json.loads(docker("inspect", "--type", "container", rows[0]))
            labels = item["Config"]["Labels"]
            state = item["State"]
            if (labels.get("coolify.type") != "application" or labels.get("coolify.managed") != "true"
                    or labels.get("coolify.applicationUuid") != data["uuid"]
                    or labels.get("coolify.applicationId", str(data["id"])) != str(data["id"])
                    or labels.get("coolify.pullRequestId") != "0"
                    or not item["Name"].startswith("/"+data["uuid"]+"-")
                    or state["Status"] not in ("running", "exited")
                    or item["HostConfig"]["PortBindings"] or item["HostConfig"]["Privileged"]):
                raise ValueError()
            data["instance"] = hashlib.sha256((item["Id"]+state["StartedAt"]).encode()).hexdigest()
            if state["Status"] == "running":
                if "network" in q:
                    check_network(q["network"], item)
                image, = json.loads(docker("image", "inspect", item["Image"]))
                ref = item["Config"]["Image"]
                host = item["HostConfig"]
                config = item["Config"]
                if (host["NetworkMode"] in ("host", "none") or host["NetworkMode"].startswith("container:")
                        or host["CapAdd"] or host["Devices"] or item["Mounts"] or host["Binds"]
                        or host["PidMode"] == "host" or host["IpcMode"] == "host"
                        or any(config[k] != image["Config"][k] for k in ("Cmd", "Entrypoint", "User"))):
                    raise ValueError()
                data.update(running=1, runtime=ref, verified=bool(
                    ref in (image.get("RepoDigests") or []) and item["Image"] == image["Id"]
                    and state.get("Health", {}).get("Status", "healthy") == "healthy"
                    and (not q["variable"] or any(x.startswith(q["variable"]+"=") and x.split("=", 1)[1]
                            for x in item["Config"]["Env"]))))
    data["capacity"] = (shutil.disk_usage("/var/lib/docker").free >= 2 * 1024**3
                        and int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                                     if line.startswith("MemAvailable:"))) >= 512 * 1024)
    data["time"] = int(time.time())
    return data


def measure(q):
    data = panel_query(q)
    data.update(runtime(dict(uuid=data["uuid"], id=data["id"], variable=q["variable"])))
    if hashlib.sha256(b" ".join(identity())).hexdigest() != data["panel"]:
        raise ValueError()
    return data


# Run HTTP only on loopback inside the exact container. Request data travels on
# stdin, never through an argument, a client-selected path or a redirect.
LOCAL_RPC = r"""
[$headers, $body, $window] = json_decode(stream_get_contents(STDIN), true, flags:JSON_THROW_ON_ERROR);
$c = curl_init('http://127.0.0.1:8080/mcp');
$data = '';
$meta = [];
curl_setopt_array($c, [
    CURLOPT_PROXY => '', CURLOPT_FOLLOWLOCATION => false, CURLOPT_TIMEOUT => 45,
    CURLOPT_HTTPHEADER => $headers, CURLOPT_POSTFIELDS => $body,
    CURLOPT_HEADERFUNCTION => function ($h, $line) use (&$meta) {
        $pair = explode(':', $line, 2);
        if (count($pair) === 2) {
            $key = strtolower(trim($pair[0]));
            if (in_array($key, ['content-type', 'mcp-session-id'], true)) {
                if (isset($meta[$key])) return 0;
                $meta[$key] = trim($pair[1]);
            }
        }
        return strlen($line);
    },
    CURLOPT_WRITEFUNCTION => function ($h, $chunk) use (&$data) {
        if (strlen($data)+strlen($chunk) > 1048576) return 0;
        $data .= $chunk;
        return strlen($chunk);
    }
]);
if ($window !== null && (time() < $window[0] || time() >= $window[1])) exit(2);
if (!curl_exec($c)) exit(2);
echo json_encode([curl_getinfo($c, CURLINFO_RESPONSE_CODE), $meta, base64_encode($data)]);
"""


def local_rpc(q):
    before = identity()
    pin = hashlib.sha256(b" ".join(before)).hexdigest()
    if q["instance"] is not None and q["instance"] != pin:
        raise ValueError()
    payload = json.dumps([q["headers"], q["body"], q.get("window")]).encode()
    result = docker("exec", "-i", before[0], "php", "-r", LOCAL_RPC, data=payload)
    if identity() != before:
        raise ValueError()
    return dict(response=json.loads(result), instance=pin, time=int(time.time()))


INVENTORY = rb"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
try {
    DB::beginTransaction();
    DB::statement('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY');
    $team=__TEAM__;
    $local=App\Models\Server::whereKey(0)->where('team_id',$team)->where('ip','host.docker.internal')->sole();
    if (App\Models\ApplicationDeploymentQueue::whereIn('status',['queued','in_progress'])->exists()) exit(2);
    $out=['version'=>config('constants.coolify.version'),'team'=>$team,'local'=>$local->uuid,
          'servers'=>[],'resources'=>[]];
    foreach (App\Models\Server::where('team_id',$team)->get() as $s) {
        $out['servers'][]=$s->uuid;
        if ($s->additionalApplications()->isNotEmpty()) exit(2);
        foreach ([$s->primaryApplications(), $s->databases(), $s->services()->get()] as $rows) {
            foreach ($rows as $item) {
                $env=$item->environment;
                $project=$env->project;
                if ($project->team_id !== $team || $item->destination->server_id !== $s->id) exit(2);
                $identity=[$project->name,$env->name,get_class($item),$item->name];
                $id=hash('sha256',json_encode($identity, JSON_THROW_ON_ERROR));
                if (isset($out['resources'][$id])) exit(2);
                $parts=[];
                if ($item instanceof App\Models\Service) {
                    foreach ([$item->applications()->get(),$item->databases()->get()] as $children)
                        foreach ($children as $child) $parts[]=[get_class($child),$child->name,$child->image];
                    sort($parts);
                } elseif ($item instanceof App\Models\Application) {
                    $parts=[$item->build_pack,$item->docker_registry_image_name,$item->docker_registry_image_tag,
                            $item->git_repository,$item->git_branch,$item->git_commit_sha,$item->base_directory];
                } else $parts=[$item->image];
                if ($s->destinations()->where('network',$item->destination->network)->count() !== 1) exit(2);
                $out['resources'][$id]=['network'=>$item->destination->network,'server' =>$s->uuid,'destination'=>$item->destination->uuid,
                    'uuid'=>$item->uuid,'shape'=>hash('sha256',json_encode($parts, JSON_THROW_ON_ERROR))];
            }
        }
    }
    DB::rollBack();
    echo json_encode($out, JSON_THROW_ON_ERROR);
} catch (Throwable $x) {exit(2);}
"""


def inventory(q):
    before = identity()
    raw = INVENTORY.replace(b"__TEAM__", str(int(q["team"])).encode("ascii"))
    result = json.loads(docker("exec", "-i", before[0], "php", data=raw))
    if identity() != before:
        raise ValueError()
    return dict(result, instance=hashlib.sha256(b" ".join(before)).hexdigest(), time=int(time.time()))


def sample_host(q):
    def cpu():
        return [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]

    a = cpu()
    time.sleep(1)
    delta = [y - x for x, y in zip(a, cpu())]
    if len(delta) != 8 or min(delta) < 0 or not sum(delta):
        raise ValueError()
    mem = {line.split(":")[0]: int(line.split()[1]) for line in
           Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemAvailable:", "MemTotal:"))}
    disk = shutil.disk_usage(q["path"])
    return dict(cpu_busy_bp=10000 - delta[3] * 10000 // sum(delta),
                ram_total_mib=mem["MemTotal"] // 1024, ram_free_mib=mem["MemAvailable"] // 1024,
                disk_total_mib=disk.total >> 20, disk_free_mib=disk.free >> 20, time=int(time.time()))


def probe(alias, profile, function, q, host_key=None):
    from scripts.mcp_store import decode, encode, match, need, now
    need(function in ("networks", "inventory", "local_rpc", "sample_host", "runtime", "measure", "panel_query"))
    need(match(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", alias))
    args = ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oIdentitiesOnly=yes", "-oControlPath=none", "-oClearAllForwardings=yes",
            "-oForwardAgent=no", "-oForwardX11=no", "-oConnectTimeout=15", alias,
            "/usr/bin/python3 -IB -" if function == "sample_host" else "sudo -n /usr/bin/python3 -IB -"]
    script = Path(__file__).read_bytes() + b"\nprint(json.dumps(" + function.encode() + b"(json.loads(" + repr(encode(q)).encode() + b"))))\n"
    if function == "panel_query" and q["regional"].get("remote", {}).get("transport") == "nat":
        # Ship the same ACL verifier as nat-link without relying on a host installation.
        import inspect
        from scripts import nat_link
        helper = ("import subprocess, json\nENV = " + repr(nat_link.ENV) + "\n" +
                  "\n".join(inspect.getsource(f) for f in
                            (nat_link.require, nat_link.firewall, nat_link.verify_firewall)))
        script = helper.encode() + b"\n" + script
    if profile.get("ssh_config"):
        config = Path(profile["ssh_config"])
        need(config.is_absolute() and config.resolve() == config and
             hashlib.sha256(config.read_bytes()).hexdigest() == profile["ssh_config_sha256"], "CHECK_SSH_PIN")
        args[1:1] = ["-F", str(config)]
    with tempfile.NamedTemporaryFile() as known:
        if host_key:
            known.write(("solo-node " + host_key + "\n").encode())
            known.flush()
            args[1:1] = ["-oHostKeyAlias=solo-node", "-oUserKnownHostsFile="+known.name,
                         "-oGlobalKnownHostsFile=/dev/null", "-oUpdateHostKeys=no",
                         "-oKnownHostsCommand=none", "-oVerifyHostKeyDNS=no", "-oHostKeyAlgorithms=ssh-ed25519"]
        r = subprocess.run(args, input=script, capture_output=True, timeout=30 if function == "sample_host" else 160,
                           env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": str(Path.home())})
    need(r.returncode == 0 and len(r.stdout) <= (1500000 if function == "local_rpc" else 60000 if function == "inventory" else 8192), "CHECK_HOST_PROBE")
    facts = decode(r.stdout)
    need(type(facts["time"]) is int and abs(now() - facts["time"]) <= 45, "REFRESH_OBSERVATION")
    return facts


def sample(alias, node, profile):
    from scripts.mcp_store import need
    path = "/"
    row = probe(alias, profile, "sample_host", dict(path=path), node["host_key"])
    need(row.keys() == {"time", "cpu_busy_bp", "ram_total_mib", "ram_free_mib",
                        "disk_total_mib", "disk_free_mib"} and all(type(v) is int and v >= 0 for v in row.values())
         and row["cpu_busy_bp"] <= 10000 and row["ram_free_mib"] <= row["ram_total_mib"]
         and row["disk_free_mib"] <= row["disk_total_mib"], "CHECK_COUNTERS")
    return row


def observe(panel, profile):
    from scripts.mcp_store import digest, need, now
    token_id, secret = panel.token.split("|")
    q = {k: profile[k] for k in ("project", "environment", "server", "destination", "name", "variable")}
    q.update(id=int(token_id), hash=hashlib.sha256(secret.encode()).hexdigest())
    alias = profile["ssh"]
    cluster = profile.get("cluster")
    if not cluster:
        facts = probe(alias, profile, "measure", q)
    else:
        owner = cluster["nodes"][alias]
        node = cluster["nodes"][profile["node"]]
        net = node["networks"][profile["destination"]]
        q["regional"] = dict(controller=owner["server"], team=cluster["team"], network=net["name"])
        if node["role"] == "application":
            q["regional"]["remote"] = node
        facts = probe(alias, profile, "panel_query", q, owner["host_key"])
        # Send no panel token, actor, token digest, credentials or other nodes to a deployment host.
        request = dict(uuid=facts["uuid"], id=facts["id"], variable=q["variable"], network=net)
        data = probe(profile["node"], profile, "runtime", request, node["host_key"])
        need(data.keys() == {"uuid", "id", "running", "runtime", "instance", "verified", "capacity", "time"}
             and (data["uuid"], data["id"]) == (facts["uuid"], facts["id"]), "CHECK_HOST_PROBE")
        again = probe(alias, profile, "panel_query", q, owner["host_key"])
        times = [d.pop("time") for d in (facts, data, again)]
        need(panel.instance == facts["panel"], "PANEL_CHANGED")
        need(digest(facts) == digest(again) and all(abs(now()-t) <= 45 for t in times), "REFRESH_OBSERVATION")
        facts.update(data)
    facts.pop("time", None)
    need(facts["version"] == panel.version and type(facts["abilities"]) is list
         and set(facts["abilities"]) <= {"read", "write", "deploy"} and "read" in facts["abilities"],
         "CHECK_TOKEN_SCOPE")
    return facts
