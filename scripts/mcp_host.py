"""Fixed read-only probe sent over the controller owner's pinned SSH connection."""
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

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
    $s=App\Models\Server::whereKey(0)->where('team_id',$team->id)
        ->where('ip','host.docker.internal')->where('uuid',$q['server'])->sole();
    if (!$s->settings->is_reachable || !$s->settings->is_usable ||
        !App\Models\PrivateKey::whereKey($s->private_key_id)->where('team_id',$team->id)->exists()) exit(2);
    $d=$s->destinations()->where('uuid',$q['destination'])->sole();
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
          && $env->count()===$vars->count() && $vars->count()<=1;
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


def measure(q):
    before = identity()
    data = query(q, before[0])
    data["panel"] = hashlib.sha256(b" ".join(before)).hexdigest()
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
                    and any(x.startswith(q["variable"]+"=") and x.split("=", 1)[1]
                            for x in item["Config"]["Env"])))
    data["capacity"] = (shutil.disk_usage("/var/lib/docker").free >= 2 * 1024**3
                        and int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                                     if line.startswith("MemAvailable:"))) >= 512 * 1024)
    if identity() != before:
        raise ValueError()
    data["time"] = int(time.time())
    return data


def observe(panel, profile):
    from scripts.mcp_store import decode, encode, match, need, now
    token_id, secret = panel.token.split("|")
    q = {k: profile[k] for k in ("project", "environment", "server", "destination", "name", "variable")}
    q.update(id=int(token_id), hash=hashlib.sha256(secret.encode()).hexdigest())
    alias = profile["ssh"]
    need(match(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", alias))
    # No command, option or filename from MCP arguments. The trusted owner's SSH
    # profile supplies IdentityFile, HostName, User and the pinned known_hosts.
    args = ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oIdentitiesOnly=yes", "-oControlPath=none", "-oClearAllForwardings=yes",
            "-oForwardAgent=no", "-oForwardX11=no", "-oConnectTimeout=30", alias,
            "sudo -n /usr/bin/python3 -IB -"]
    script = Path(__file__).read_bytes() + b"\nprint(json.dumps(measure(json.loads(" + repr(encode(q)).encode() + b"))))\n"
    if profile.get("ssh_config"):
        config = Path(profile["ssh_config"])
        need(config.is_absolute() and config.resolve() == config and
             hashlib.sha256(config.read_bytes()).hexdigest() == profile["ssh_config_sha256"], "CHECK_SSH_PIN")
        args[1:1] = ["-F", str(config)]
    r = subprocess.run(args, input=script, capture_output=True, timeout=160,
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": str(Path.home())})
    need(r.returncode == 0 and len(r.stdout) <= 8192, "CHECK_HOST_PROBE")
    facts = decode(r.stdout)
    need(type(facts["time"]) is int and abs(now() - facts.pop("time")) <= 45, "REFRESH_OBSERVATION")
    need(facts["version"] == panel.version and type(facts["abilities"]) is list
         and set(facts["abilities"]) <= {"read", "write", "deploy"} and "read" in facts["abilities"],
         "CHECK_TOKEN_SCOPE")
    return facts
