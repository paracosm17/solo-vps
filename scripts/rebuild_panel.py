"""The supported standalone panel owns only the declared Portable services."""
import os
from pathlib import Path
import re
import subprocess
import stat
import time

from scripts import coolify_instance_restore as instance, rebuild_control as control
from scripts import portable_database as pg, portable_init, portable_service, portable_target
from scripts import rebuild_model as m, stable_host as host
from scripts.existing_common import HEX, Stop, decode, digest, require

EMPTY_TABLES = (
    "applications", "standalone_clickhouses", "standalone_dragonflies", "standalone_keydbs",
    "standalone_mariadbs", "standalone_mongodbs", "standalone_mysqls", "standalone_postgresqls",
    "standalone_redis", "standalone_sqlites", "swarm_dockers", "additional_destinations",
    "scheduled_tasks", "scheduled_volume_backups", "scheduled_database_backups",
    "personal_access_tokens", "integration_tokens", "secret_manager_links",
    "cloud_provider_tokens", "s3_storages", "github_runner_configs",
)
BLOCKED = {
    "email_notification_settings": "smtp_enabled OR resend_enabled",
    "telegram_notification_settings": "telegram_enabled",
    "slack_notification_settings": "slack_enabled",
    "discord_notification_settings": "discord_enabled",
    "webhook_notification_settings": "webhook_enabled",
    "pushover_notification_settings": "pushover_enabled",
    "instance_settings": ("is_api_enabled OR smtp_enabled OR resend_enabled OR is_auto_update_enabled "
                          "OR coalesce(docker_registry_url,'') NOT IN ('','docker.io')"),
    "server_settings": ("is_cloudflare_tunnel OR is_build_server OR is_jump_server OR is_swarm_manager "
                        "OR is_swarm_worker OR is_logdrain_custom_enabled OR is_logdrain_axiom_enabled "
                        "OR is_logdrain_cloudwatch_enabled OR is_logdrain_newrelic_enabled"),
    "application_deployment_queues": "status IN ('queued','in_progress')",
    "services": "deleted_at IS NOT NULL OR server_id <> 0",
}
KEY = Path("/etc/ssh/ssh_host_ed25519_key.pub")
DATA = host.DATA


def database(services, *, empty=False):
    forbidden = [f"NOT EXISTS(SELECT 1 FROM {name})" for name in EMPTY_TABLES]
    forbidden += [f"NOT EXISTS(SELECT 1 FROM {name} WHERE {predicate})" for name, predicate in BLOCKED.items()]
    conditions = " AND ".join(forbidden)
    # Aggregate configuration predicates and hash the owner list and service
    # identities on the host. Do not send the SQL output to the client.
    result = decode(control.database(f"""SELECT json_build_object(
        'scope', {conditions},
        'local', (SELECT count(*)=1 AND bool_and(id=0 AND team_id=0 AND ip='host.docker.internal'
                 AND "user"='ops' AND port=22) FROM servers),
        'key', (SELECT pk.uuid FROM private_keys pk JOIN servers s ON s.private_key_id=pk.id WHERE s.id=0),
        'keys', (SELECT count(*) FROM private_keys),
        'registration', (SELECT is_registration_enabled FROM instance_settings),
        'owner', EXISTS(SELECT 1 FROM team_user tu JOIN users u ON u.id=tu.user_id
            WHERE tu.team_id=0 AND tu.role='owner' AND length(u.email)>0 AND length(u.password)>0),
        'topology', NOT EXISTS(SELECT FROM services AS s WHERE
            (SELECT count(*) FROM service_applications a WHERE a.service_id=s.id AND a.name='web'
                AND a.deleted_at IS NULL AND NOT a.is_log_drain_enabled AND NOT a.is_removed_from_compose
                AND coalesce(a.ports,'')='' AND coalesce(a.fqdn,'')='') <> 1 OR
            -- With an image pinned by digest Coolify can classify PostgreSQL as an
            -- application. Require one private database component across both tables.
            (SELECT count(*) FROM service_databases d WHERE d.service_id=s.id AND d.name='database'
                AND d.deleted_at IS NULL AND NOT d.is_public AND NOT d.is_log_drain_enabled) +
            (SELECT count(*) FROM service_applications a WHERE a.service_id=s.id AND a.name='database'
                AND a.deleted_at IS NULL AND NOT a.is_log_drain_enabled AND NOT a.is_removed_from_compose
                AND coalesce(a.ports,'')='' AND coalesce(a.fqdn,'')='') <> 1),
        'accounts', (SELECT json_agg(json_build_array(id,email) ORDER BY id) FROM users),
        'members', (SELECT json_agg(json_build_array(user_id,team_id,role) ORDER BY user_id,team_id) FROM team_user),
        'teams', (SELECT count(*) FROM teams),
        'projects', (SELECT json_agg(uuid ORDER BY uuid) FROM projects),
        'migrations', (SELECT json_agg(migration ORDER BY migration) FROM migrations),
        'services', (SELECT json_agg(uuid ORDER BY uuid) FROM services),
        'jobs', (SELECT count(*) FROM application_deployment_queues),
        'parts', (SELECT count(*) FROM service_applications) + (SELECT count(*) FROM service_databases)
    )"""))
    require(result["scope"] and result["local"] and result["keys"] == 1
            and m.UUID.fullmatch(result["key"]) and result["migrations"], "PANEL_SCOPE")
    if empty:
        require(not any(result[k] for k in ("accounts", "members", "projects", "services", "parts", "jobs")),
                "TARGET_OCCUPIED")
    else:
        require(result["owner"] and result["accounts"] and result["members"] and result["teams"] == 1
                and result["registration"] is False and result["projects"], "OWNER_REQUIRED")
        require(result["topology"] and sorted(result["services"] or []) == sorted(row["service"] for row in services)
                and result["parts"] == 2 * len(services), "INVENTORY_DISAGREES")
    key = result.pop("key")
    return m.fingerprint(result), key


def identity(session):
    current = KEY.read_text().split()
    require(len(current) >= 2 and current[0] == "ssh-ed25519", "SSH_PROFILE")
    system = host.setup_host.setup_guard.amd64_profile(session["identity"])
    require(system in m.worker_model.SYSTEMS, "HOST_MISMATCH")
    fields = dict(machine=session["identity"]["machine"], pin=m.network_name(" ".join(current[:2])),
                  domain=digest(session["domain"].encode()), installation=digest(session["installation_id"].encode()))
    # Keep the original Noble journal and generation bytes readable.
    if system != m.LEGACY_SYSTEM:
        fields["system"] = system
    return fields


def images():
    names = list(m.PLATFORM)
    lines = host.docker("container", "inspect", "-f",
                        "{{.Name}} {{.Image}} {{.State.Status}}", *names).splitlines()
    require(len(lines) == len(names), "PANEL_SCOPE")
    rows = {}
    for name, line in zip(names, lines):
        key, image, status = line.split()
        require(key == "/" + name and status == "running" and m.IMAGE.fullmatch(image), "PANEL_SCOPE")
        rows[name] = image
    return dict(version=m.VERSION, images=rows)


def local_path(path):
    require(path.resolve(strict=True) == path, "STORAGE_PATH")
    mount = host.run("/usr/bin/findmnt", "-n", "-r", "-o", "TARGET,FSTYPE", "-T", str(path))
    require(mount in ("/ ext4", "/ xfs"), "EXTERNAL_STORAGE")


def local_volume(name):
    require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,180}", name), "VOLUME_NAME")
    row, = decode(host.docker("volume", "inspect", name))
    path = Path("/var/lib/docker/volumes") / name / "_data"
    require(row["Name"] == name and row["Driver"] == "local" and row["Scope"] == "local"
            and not row["Options"] and row["Mountpoint"] == str(path), "EXTERNAL_STORAGE")
    local_path(path)


def inventory(services, *, present):
    names = set(m.PLATFORM)
    volumes = {"coolify-db", "coolify-redis"}
    base = portable_init.BASE
    slots = set()
    if os.path.lexists(base):
        portable_init.protected(base)
        slots = {p.name for p in base.iterdir()}
    require(slots == {v["slot"] for v in services}, "INVENTORY_DISAGREES")
    for row in services:
        for relative in ("gate", "files"):
            local_path(base / row["slot"] / relative)
        if row["slot"] in present:
            ref = row["service"]
            names.update(("web-" + ref, "database-" + ref))
            volume = host.docker("inspect", "-f", '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}}{{end}}{{end}}',
                                 "database-" + ref)
            require(volume and volume not in volumes, "DATABASE_VOLUME")
            volumes.add(volume)
    require(set(host.docker("ps", "-a", "--format", "{{.Names}}").splitlines()) == names, "INVENTORY_DISAGREES")
    for volume in volumes:
        local_volume(volume)
    found = set(host.docker("volume", "ls", "-q").splitlines())
    require(volumes <= found and len(found - volumes) <= 8, "INVENTORY_DISAGREES")
    if found != volumes:
        # Docker can leave an anonymous empty volume after a probe. Do not
        # delete it or accept a detached volume containing even one entry.
        unused = set(host.docker("volume", "ls", "-q", "--filter", "dangling=true").splitlines())
        require(found - volumes <= unused, "EXTRA_STORAGE")
        for ref in found - volumes:
            require(HEX.fullmatch(ref), "EXTRA_STORAGE")
            row, = decode(host.docker("volume", "inspect", ref))
            path = Path("/var/lib/docker/volumes") / ref / "_data"
            require(row["Name"] == ref and row["Driver"] == "local" and not row["Options"]
                    and "com.docker.volume.anonymous" in (row["Labels"] or {})
                    and row["Mountpoint"] == str(path) and path.resolve(strict=True) == path
                    and not os.listdir(path), "EXTRA_STORAGE")


def service(row, side):
    templates = [portable_init.templates(v) for v in ((True, False) if side == "source" else (False,))]
    hashes = {key: [digest(files[key]) for files in templates] for key in templates[0]}
    point = dict(row, ssh_host_key=" ".join(KEY.read_text().split()[:2]), system=portable_target.host_system())
    profile = dict(schema=portable_target.model.PROFILE, image=row["image"], postgres=row["postgres"], **{side: point})
    return portable_target.Host(portable_init.BASE / row["slot"],
                                dict(templates=hashes, side=side, profile=profile))


def container():
    row = host.panel()
    require(host.health(row) and host.published(row["HostConfig"]["PortBindings"]), "PANEL_UNHEALTHY")
    return row["Id"]


def credentials(uuid):
    # The replacement retains its own localhost key. Never export a raw SSH key.
    key = control.public_id(uuid)
    control.authorized(key)
    env = instance.parse_env(host.ENV)
    require(re.fullmatch(r"base64:[A-Za-z0-9+/]{43}=", env["APP_KEY"]) and not env.get("APP_PREVIOUS_KEYS"),
            "KEY_HISTORY")
    marker = host.private(host.MARKER, 0)
    require(marker == host.marker("ops", m.VERSION), "MARKER_DRIFT")
    return dict(environment=m.pack(env["APP_KEY"].encode()), marker=m.pack(marker), key=key)


def control_copy(records, uuid, identity):
    parts = credentials(uuid)
    db = control.LocalDatabase()
    require(db.identity == identity, "CONTROL_DATABASE_CHANGED")
    raw = db.dump()
    require(parts == credentials(uuid), "PANEL_CHANGED")
    return dict(uuid=uuid, records=records, dump=m.pack(raw), **parts)


def wait(check, failure, attempts=90):
    for index in range(attempts):
        try:
            if check():
                return
        except (host.Blocked, Stop, subprocess.SubprocessError, OSError):
            pass
        if index + 1 < attempts:
            time.sleep(2)
    raise Stop(failure)


def php(body):
    """Use the installed panel's own local service and deployment API."""
    bootstrap = r"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$server=App\Models\Server::where('id',0)->where('team_id',0)
    ->where('ip','host.docker.internal')->where('user','ops')->firstOrFail();
"""
    text = bootstrap + body + "\necho 'SOLO_REBUILD_OK';"
    result = pg.run("docker", "exec", "-i", "coolify", "php", data=text.encode(),
                    timeout=180, failure="PANEL_ACTION")
    require(result.strip().endswith(b"SOLO_REBUILD_OK"), "PANEL_ACTION")


def ssh_access(key, public):
    control.fresh_login(key, public)
    require(HEX.fullmatch(public), "LOCAL_KEY_MISMATCH")
    php(r"""$parts=preg_split('/\s+/', trim($server->privateKey->public_key));
if (count($parts)<2 || $parts[0] !== 'ssh-ed25519'
 || !hash_equals(hash('sha256',$parts[1]), '""" + public + """')) exit(3);""")


def owner_access():
    php(r"""
if (App\Models\InstanceSettings::get()->is_registration_enabled) exit(1);
if (trim(instant_remote_process(['id -un'], $server, true, true, 20, true)) !== 'ops') exit(2);
if (!strlen($server->privateKey->private_key)) exit(3);
""")


def service_action(row, start=False, render=False):
    key = row["service"]
    require(m.UUID.fullmatch(key), "SERVICE_PROFILE")
    action = r"App\Actions\Service\StartService::run($service, false, false);" if start else ""
    if render:
        action = "$service->parse(); $service->saveComposeConfigs();"
    php("$service=App\\Models\\Service::where('uuid','" + key + "')->where('server_id',0)->firstOrFail();" + r"""
if (trim($service->docker_compose_raw) === '') exit(3);
foreach ($service->environment_variables()->get() as $var) { $value=$var->value; }
""" + action)


def panel_tls(domain):
    require(host.setup_host.valid_domain(domain), "DASHBOARD_DOMAIN")
    value = host.run("/usr/bin/curl", "-qfsS", "--noproxy", "*", "--max-time", "8", "--resolve",
                     domain + ":443:127.0.0.1", "-o", "/dev/null", "-w", "%{http_code}",
                     "https://" + domain + "/api/health")
    require(value == "200", "PRIVATE_TLS")
    return True


def check_restored(session, doc, local, previous):
    control.history(dict(APP_KEY=local["current"], APP_PREVIOUS_KEYS=previous))
    expected = local["access"]
    info = doc["info"]
    require(images() == info["platform"], "IMAGE_DRIFT")
    container()
    panel_tls(session["domain"])
    records, key = database(info["inventory"]["services"])
    require(records == doc["panel"]["records"] and digest(key.encode()) == expected["uuid"]
            and key != doc["panel"]["uuid"], "PANEL_RECORDS")
    require(control.binding(control.LocalDatabase(), doc["panel"]["key"])[0] == expected, "LOCAL_KEY_MISMATCH")
    ssh_access(key, expected["public"])
    owner_access()
    for row in info["inventory"]["services"]:
        service_action(row)
    return True


def install_panel(doc, local, start, recheck):
    current = instance.parse_env(instance.DEFAULT_LIVE_ENV)
    previous = m.binary(doc["panel"]["environment"], 128).decode("ascii")
    require(re.fullmatch(r"base64:[A-Za-z0-9+/]{43}=", previous)
            and m.binary(doc["panel"]["marker"], 4096) == host.marker("ops", m.VERSION)
            and current.get("APP_KEY") and current["APP_KEY"] != previous
            and not current.get("APP_PREVIOUS_KEYS"), "FRESH_KEY_REQUIRED")
    control.activate(doc, previous, local, start, recheck)
    changed = instance.parse_env(instance.DEFAULT_LIVE_ENV)
    require(changed["APP_KEY"] == current["APP_KEY"] and changed["APP_PREVIOUS_KEYS"] == previous, "KEY_HISTORY")


def start_proxy():
    state = host.docker("container", "inspect", "-f", "{{.State.Status}}", "coolify-proxy")
    if state == "exited":
        host.docker("start", "coolify-proxy")
    else:
        require(state == "running", "PROXY_STATE")
    wait(container, "PANEL_UNHEALTHY")


def service_ready(row):
    app = service(row, "target")
    app.inspect_state()
    return True
