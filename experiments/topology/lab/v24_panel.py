"""Real Coolify read transaction on a private PostgreSQL database and synthetic identities."""
import base64
import json
from pathlib import Path
import secrets
import re
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.mcp_host import QUERY, LOCAL_RPC, INVENTORY
from experiments.topology.lab.v23_link import cmd, need

BOOT = rb"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
"""
SETUP = BOOT + rb"""
try {
 $user=App\Models\User::find(0);
 if (!$user) {
   $user=(new App\Models\User)->forceFill(['id'=>0,'name'=>'Fixture','email'=>'owner@example.test',
     'password'=>password_hash(bin2hex(random_bytes(32)), PASSWORD_DEFAULT)]);
   $user->save();
 }
 $team=App\Models\Team::findOrFail(0);
 $team->members()->syncWithoutDetaching([$user->id=>['role'=>'owner']]);
 auth()->setUser($user);
 session(['currentTeam'=>$team]);
 App\Models\InstanceSettings::findOrFail(0)->forceFill(['is_mcp_server_enabled'=>true])->saveQuietly();
 $token=$user->createToken('fixture',['read','write','deploy'],now()->addMinutes(10),0)->plainTextToken;
 file_put_contents('/tmp/session', $token);
 [$id,$secret]=explode('|',$token);
 $p=App\Models\Project::create(['name'=>'demo','team_id'=>0]);
 $e=$p->environments()->firstOrFail();
 $local=App\Models\Server::findOrFail(0);
 $local->settings->forceFill(['is_reachable'=>true, 'is_usable'=>true, 'force_disabled'=>false])->saveQuietly();
 $key=(new App\Models\PrivateKey)->forceFill(['name'=>'fixture','team_id'=>0,'private_key'=>file_get_contents('/tmp/peer')]);
 $key->save();
 $key->storeInFileSystem();
 $s=(new App\Models\Server)->forceFill(['name'=>'east','team_id'=>0,'private_key_id'=>$key->id,
    'ip'=>'10.18.0.2','user'=>'root','port'=>12022]);
 $s->save();
 $s->settings->forceFill(['is_reachable'=>true,'is_usable'=>true,'force_disabled'=>false,'server_role'=>'deployment',
   'ssh_host_key'=>trim(file_get_contents('/tmp/host.pub')),'is_ssh_host_key_check_disabled'=>false])->saveQuietly();
 $d=App\Models\StandaloneDocker::create(['server_id'=>$s->id,'name'=>'east-network','network'=>'east']);
 $r=['ip'=>$s->ip, 'port'=>$s->port,'login'=>'root','key'=>$key->uuid,'key_sha256'=>hash('sha256',$key->fingerprint),'host_key'=>$s->settings->ssh_host_key];
 echo json_encode(['id'=>(int)$id,'hash'=>hash('sha256',$secret),'project'=>$p->uuid,'environment'=>$e->uuid,
   'server'=>$s->uuid,'destination'=>$d->uuid,'name'=>'fixture-site','variable'=>'',
   'regional'=>['network'=>'east','controller'=>$local->uuid,'team'=>0,'remote'=>$r]]);
} catch (Throwable $x) {file_put_contents('php://stderr', get_class($x).' line '.$x->getLine().' '.basename($x->getFile()));exit(1);}
"""


def exercise(panel, postgres, redis):
    label = "solo-qa-" + secrets.token_hex(5)
    net = cmd("network", "create", "--internal", label).stdout.decode().strip()
    owned = []
    try:
        def spawn(*args):
            node = cmd("run", "-d", "--rm", "--pull=never", "--network", net,
                       "--label", "net.smisla.solo-qa="+label, *args).stdout.decode().strip()
            owned.append(node)
            return node

        spawn("--network-alias", "coolify-redis", redis)
        db = spawn("--tmpfs", "/var/lib/postgresql:rw,size=512m", "--network-alias", "coolify-db",
                   "-e", "POSTGRES_USER=coolify", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", postgres)
        app = spawn("--entrypoint", "/bin/sh", "-e", "APP_ENV=production", "-e", "REDIS_HOST=coolify-redis", "-e", "CACHE_STORE=array",
                    "-e", "CACHE_DRIVER=array", "-e", "SESSION_DRIVER=array", "-e", "QUEUE_CONNECTION=null",
                    "-e", "APP_KEY=base64:"+base64.b64encode(secrets.token_bytes(32)).decode(),
                    "-e", "SSH_HOST_KEY_CHECKING=enforce",
                    panel, "-c", "sleep 300")
        for _ in range(60):
            if not cmd("exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "coolify", check=False).returncode:
                break
            time.sleep(.5)
        def inside(*args, data=None, check=True):
            return cmd("exec", "-i", app, *args, data=data, timeout=100, check=check)

        inside("sh", "-ec", """mkdir -p storage/app/ssh/keys
for f in /tmp/peer /tmp/host storage/app/ssh/keys/id.root@host.docker.internal; do
    ssh-keygen -q -N '' -t ed25519 -f "$f"
done
cut -d' ' -f1-2 /tmp/host.pub > /tmp/pub; mv /tmp/pub /tmp/host.pub""")
        for action in (("migrate", "--force"), ("db:seed", "--class=ProductionSeeder", "--force")):
            result = inside("php", "artisan", *action, check=False)
            if result.returncode:
                # Avoid printing exception context or credentials.
                lines = [row for row in result.stdout.splitlines() if row.strip()]
                error = next((w for w in (b"SQLSTATE", b"Redis", b"Connection", b"Permission denied") if
                              w in result.stdout), b"unknown")
                safe = re.findall(rb'SQLSTATE\[[0-9A-Z]+\]|(?:column|relation|table|constraint) "[a-z0-9_]+"|[a-zA-Z]+Seeder.php:\d+|[a-zA-Z]+Exception|[a-zA-Z]+Exception.php|(?:duplicate key|not-null|null value|could not|does not exist|syntax error)',result.stdout)
                raise RuntimeError((action, result.returncode, len(lines), error,safe[:14]))
        q = json.loads(inside("php", data=SETUP).stdout)
        def query(request):
            script = QUERY.replace(b"__INPUT__",base64.b64encode(json.dumps(request).encode()))
            return inside("php", data=script, check=False)
        reply = query(q)
        need(reply.returncode == 0)
        data = json.loads(reply.stdout)
        need(data["version"] == "4.7.13" and data["uuid"] is None and data["control"] and data["create"])
        def explicit(role):
            return dict(q, regional=dict(q["regional"], remote=q["regional"]["remote"] | {"server_role":role}))
        def set_role(role):
            need(role in ("deployment", "both", "build", None))
            code = BOOT + rb"""
$s=App\Models\Server::where('name','east')->where('id','>',0)->sole();
$role=json_decode('__ROLE__',true,flags:JSON_THROW_ON_ERROR);
DB::table('server_settings')->where('server_id',$s->id)->update(['server_role'=>$role,'is_build_server'=>false]);
if ($s->settings->getRawOriginal('server_role')!==$role) exit(3);
"""
            inside("php", data=code.replace(b"__ROLE__", json.dumps(role).encode()))
        need(query(explicit("deployment")).returncode == 0)
        need(query(explicit("both")).returncode != 0)
        for role in ("both", "build", None):
            set_role(role)
            need(query(q).returncode != 0)
            need(query(explicit("deployment")).returncode != 0)
            need((query(explicit("both")).returncode == 0) == (role == "both"))
            need(query(explicit(role if role != "both" else "build")).returncode != 0)
        set_role("both")
        q = explicit("both")
        need(query(q).returncode == 0)
        print("PASS explicit dual role, deployment compatibility, build and fallback refusals")
        for attr, value in (("port", 22), ("key_sha256","0"*64), ("key", "changed"), ("ip", "10.19.0.2"), ("host_key", "")):
            changed = dict(q, regional=dict(q["regional"], remote=q["regional"]["remote"] | {attr:value}))
            need(query(changed).returncode != 0)
        need(query(dict(q, regional=dict(q["regional"], network="other"))).returncode != 0)
        # A stale file under the same key UUID must not inherit the DB pin.
        path = "storage/app/ssh/keys/ssh_key@" + q["regional"]["remote"]["key"]
        inside("cp", "/tmp/host", path)
        need(query(q).returncode != 0)
        inside("cp", "/tmp/peer", path)
        need(query(q).returncode == 0)
        need(query(dict(q, destination="wrongtarget")).returncode != 0)
        need(query(dict(q, server=q["regional"]["controller"])).returncode != 0)
        inside("sh", "-ec", "php -S 127.0.0.1:8080 -t public public/index.php >/tmp/http 2>&1 &")
        time.sleep(1)
        rpc = LOCAL_RPC.replace("$c = curl_init", "$headers[]='Authorization: Bearer '.trim(file_get_contents('/tmp/session')); $c = curl_init")
        headers = ["Content-Type: application/json", "Accept: application/json, text/event-stream"]
        for i, method in enumerate(("initialize", "tools/list"), 1):
            params = (dict(protocolVersion="2025-11-25", capabilities={},
                           clientInfo=dict(name="solo-vps", version="2.4.1")) if i == 1 else {})
            message = json.dumps(dict(id=i, jsonrpc="2.0", method=method, params=params))
            response = inside("php", "-r", rpc, data=json.dumps([headers, message, None]).encode())
            code, meta, body = json.loads(response.stdout)
            if code != 200:
                log = inside("sh", "-c", "cat /tmp/http storage/logs/*.log 2>/dev/null | tail -c 64000",check=False)
                names = re.findall(rb"[A-Za-z0-9_]+(?:Exception|Error|Middleware)|(?:Connection refused|Redis|redis|SQLSTATE|APP_KEY|Missing|Permission denied)|[A-Za-z0-9_]+\.php:[0-9]+",log.stdout)
                raise RuntimeError(("local HTTP", method, code,list(dict.fromkeys(names))[:14]))
            if i == 1 and "mcp-session-id" in meta:
                headers.append("Mcp-Session-Id: "+meta["mcp-session-id"])
            need((b"serverInfo" if i == 1 else b"create_application") in base64.b64decode(body))
        denied = inside("php", "-r", rpc, data=json.dumps([headers, message, [1,2]]).encode(), check=False)
        need(denied.returncode == 2)
        # Exercise the actual client serializer and response decoder with a synthetic
        # server record. No deployment, outbound image fetch or Docker socket.
        from scripts import mcp_host, mcp_panel, mcp_tools
        from scripts.mcp_store import digest
        from tests.test_regional import sample
        cluster = sample()

        class Synthetic:
            def get(self, name):
                return {"cluster.json": cluster, "panel.json": {"catalog": digest(cluster)}}.get(name)

            def read(self, name):
                need(name == "coolify.token")
                return b"1|" + b"a"*32

            def exists(self, name):
                return False

        def local(alias, profile, function, request, host_key):
            need(function == "local_rpc" and alias == "hub")
            public = [h for h in request["headers"] if not h.startswith("Authorization:")]
            wire = json.dumps([public, request["body"], request["window"]]).encode()
            result = inside("php", "-r", rpc, data=wire)
            return dict(response=json.loads(result.stdout), instance="a"*64)
        with patch.object(mcp_host, "probe", side_effect=local):
            client = mcp_panel.Panel(Synthetic())
            need(client.environment(q) is None)
            target = "ghcr.io/example/demo@sha256:" + "7"*64
            uid = mcp_tools.write(client, "CREATE", q, dict(target=target), None, None)
            actual = json.loads(query(q).stdout)
            need(actual["uuid"] == uid and actual["control"] and not actual["queue"])
            resumed = mcp_panel.Panel(Synthetic()).environment(q)
            need(resumed["uuid"] == uid and resumed["image"] == target)
        audit = json.loads(inside("php", data=INVENTORY.replace(b"__TEAM__", b"0")).stdout)
        need(audit["version"] == "4.7.13" and audit["local"] == q["regional"]["controller"]
             and set(audit["servers"]) == {audit["local"], q["server"]})
        item, = audit["resources"].values()
        need(item["uuid"] == uid and item["network"] == "east" and item["destination"] == q["destination"])
        print("PASS private app creation, inventory and destination")
        print("PASS private MCP initialization and tool discovery")
        print("PASS remote Coolify team, role and destination, network drift and deadline refusals")
    finally:
        for cid in reversed(owned):
            cmd("rm", "-f", cid, check=False)
        cmd("network", "rm", net)


if __name__ == "__main__":
    exercise(*sys.argv[1:])
