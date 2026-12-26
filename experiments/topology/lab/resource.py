"""Runs over stdin inside the disposable guest. Never return credentials or raw logs."""
import base64
import http.client
import json
import subprocess
import time


def run(stage):
    php = r"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$u=App\Models\User::where('email','owner@solo.test')->sole();
if (!instanceSettings()->is_api_enabled) {
    auth()->login($u);
    session(['currentTeam'=>App\Models\Team::findOrFail(0)]);
    $form=app(App\Livewire\Settings\Advanced::class);
    $form->mount();
    $form->is_api_enabled=true;
    $form->submit();
    if (!instanceSettings()->fresh()->is_api_enabled) exit(42);
}
echo $u->createToken('p2',['read','write','deploy'],now()->addMinutes(10),0)->plainTextToken;
"""
    result = subprocess.run(["docker", "exec", "-i", "coolify", "php"], input=php.encode(),
                            capture_output=True, timeout=30)
    if result.returncode or b"|" not in result.stdout:
        raise RuntimeError("token action %s" % result.returncode)
    headers = {"Authorization": "Bearer " + result.stdout.decode().strip(), "Accept": "application/json",
               "Content-Type": "application/json"}

    def api(method, route, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=30)
        try:
            conn.request(method, "/api/v1/" + route, None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            body = response.read()
            if not 200 <= response.status < 300:
                print(method, route.split("/")[0], response.status, flush=True)
                errors = json.loads(body).get("errors", {})
                print([k for k in errors if k.isidentifier()][:6], flush=True)
                raise RuntimeError("API refused")
            return json.loads(body)
        finally:
            conn.close()

    name = "p2-managed"
    server, = api("GET", "servers")
    projects = [r for r in api("GET", "projects") if r["name"] == name]
    project = projects[0] if projects else api("POST", "projects", dict(name=name))
    apps = [r for r in api("GET", "applications") if r["name"] == name]
    dockerfile = ("FROM busybox:musl\nRUN mkdir -p /www/p2 && echo " + stage +
                  " >/www/p2/index.html\nEXPOSE 8080\nCMD [\"httpd\",\"-f\",\"-p\",\"8080\",\"-h\",\"/www\"]\n")
    config = dict(dockerfile=base64.b64encode(dockerfile.encode()).decode())
    if not apps:
        if stage != "v1":
            raise RuntimeError("missing app")
        apps.append(api("POST", "applications/dockerfile", dict(
            name=name, project_uuid=project["uuid"], server_uuid=server["uuid"],
            environment_name="production", ports_exposes="8080", instant_deploy=False,
            **config)))
    app, = apps
    uuid = app["uuid"]
    path = "applications/" + uuid
    if stage == "restart":
        job = api("POST", path + "/restart", {})["deployment_uuid"]
    else:
        labels = ("traefik.enable=true\n"
                  "traefik.http.routers.p2.rule=Host(" + chr(96) + "app.solo.test" + chr(96) +
                  ") && PathPrefix(" + chr(96) + "/p2/" + chr(96) + ")\n"
                  "traefik.http.routers.p2.tls=true\n"
                  "traefik.http.routers.p2.service=p2\n"
                  "traefik.http.services.p2.loadbalancer.server.port=8080")
        api("PATCH", path, dict(**config, custom_labels=base64.b64encode(labels.encode()).decode(),
                                is_container_label_readonly_enabled=False))
        job = api("POST", "deploy", dict(uuid=uuid, force=True))["deployments"][0]["deployment_uuid"]
    print("queued", stage, flush=True)
    for _ in range(120):
        item = api("GET", "deployments/" + job)
        if item["status"] == "finished":
            print("finished", stage, flush=True)
            return
        if item["status"] in ("failed", "cancelled"):
            log = str(item.get("logs", "")).lower()
            print([s for s in ("helper", "denied", "permission", "not found", "timeout", "error",
                               "refused", "ssh", "dockerfile", "unauthorized", "rate limit") if s in log])
            raise RuntimeError("deployment failed")
        time.sleep(3)
    raise RuntimeError("deployment timeout")
