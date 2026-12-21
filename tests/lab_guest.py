"""Guest-only fixtures for Solo VPS Test Lab. Never installed by Solo VPS."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = Path("/opt/solo-lab")
PANEL = "panel.solo.test"
APP = "app.solo.test"
GUEST = "192.168.247.2"
DB = "solo-lab-db"
STAMP = Path("/root/.solo-vps-disposable-clean-target")
CA = ROOT / "ca.crt"


def need(ok, why):
    if not ok:
        raise RuntimeError(why)


def cmd(*args, data=None, timeout=360):
    result = subprocess.run(args, input=data, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode})")
    return result.stdout.strip()


def docker(*args, **kwargs):
    return cmd("/usr/bin/docker", *args, **kwargs)


def check_guest(token):
    need(os.getuid() == 0 and re.fullmatch("svlab-[0-9a-f]{16}", token), "lab identity")
    need(not STAMP.is_symlink() and STAMP.stat().st_uid == 0 and STAMP.stat().st_mode & 0o777 == 0o600
         and STAMP.read_text().strip() == token, "lab marker")
    need(cmd("systemd-detect-virt", "--vm") in ("kvm", "qemu"), "expected a QEMU guest")
    interfaces = json.loads(cmd("ip", "-j", "addr"))
    need(any(row.get("address") == "52:54:00:57:11:02" and any(
        addr["local"] == GUEST and addr["prefixlen"] == 30 for addr in row["addr_info"]
    ) for row in interfaces), "lab network")


def php(source):
    result = docker("exec", "-i", "coolify", "php", data=r"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$server=App\Models\Server::where('id',0)->where('team_id',0)
    ->where('ip','host.docker.internal')->where('user','ops')->firstOrFail();
""" + source + "\necho 'SVLAB_OK';\n")
    need(result.endswith("SVLAB_OK"), "native Coolify action")


def owner():
    php(r"""
$address='owner@solo.test';
if (App\Models\User::count() === 0) {
    $password=bin2hex(random_bytes(32)).'Aa1!';
    (new App\Actions\Fortify\CreateNewUser)->create([
        'name'=>'Lab Owner','email'=>$address,'password'=>$password,'password_confirmation'=>$password
    ]);
}
if (App\Models\User::count() !== 1 || !App\Models\User::where('email',$address)->exists()) exit(2);
$settings=App\Models\InstanceSettings::get();
if ($settings->is_registration_enabled) exit(3);
""")
    print("PASS synthetic owner and closed registration")


def proxy():
    from scripts import coolify_proxy_policy as policy
    from scripts.coolify_proxy_upgrade import replace_image
    from scripts.coolify_release import load_release
    from scripts.operator_versions import OBSERVED_PROXIES

    state = policy.proxy_state("/usr/bin/docker")
    pin = load_release(ROOT / "config/coolify-release.yml")["proxy"]
    if state:
        for version, (index, config) in OBSERVED_PROXIES.items():
            if state["Image"] in (index, config):
                pin = dict(image=f"traefik:v{version}@{index}",
                           image_id_x86_64=index, image_config_id_x86_64=config)
                break
        else:
            need(state["Config"]["Image"].startswith("traefik:v3.7"), "unknown native proxy")
    image = pin["image"]
    saved = policy.native("/usr/bin/docker", {"mode": "check", "admin_user": "ops"})["configuration"]
    updated = replace_image(saved, image)
    if updated != saved or not state or not state["State"]["Running"] or state["Config"]["Image"] != image:
        policy.native("/usr/bin/docker", {"mode": "setup-restart", "admin_user": "ops", "restart": True,
                                        "configuration": updated,
                                        "original_sha256": hashlib.sha256(saved.encode()).hexdigest()})
    wait_for("native Traefik", lambda: docker("inspect", "--format", "{{.State.Health.Status}}",
                                             "coolify-proxy") == "healthy")
    state = policy.proxy_state("/usr/bin/docker")
    need(state["Config"]["Image"] == image and state["Image"] in {
        pin["image_id_x86_64"], pin["image_config_id_x86_64"]} and policy.safe_publications(state),
        "unexpected proxy identity or port bindings")
    print("PASS native proxy with expected image", image.split("@")[0])


def wait_for(label, check, seconds=180):
    for _ in range(seconds // 3):
        try:
            if check():
                return
        except RuntimeError:
            pass
        time.sleep(3)
    raise RuntimeError(label + " timeout")


def server_certificate(certs):
    cert, key = certs / "server.crt", certs / "server.key"
    if not all(p.is_file() for p in (CA, cert, key, ROOT / "cert-ready")):
        cmd("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-subj", "/CN=Temporary Solo Lab CA", "-keyout", ROOT / "issuer.key", "-out", CA)
        cmd("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=" + PANEL,
            "-keyout", key, "-out", ROOT / "cert.csr")
        (ROOT / "names").write_text(f"subjectAltName=DNS:{PANEL},DNS:{APP}\nextendedKeyUsage=serverAuth\n")
        cmd("openssl", "x509", "-req", "-in", ROOT / "cert.csr", "-CA", CA, "-CAkey", ROOT / "issuer.key",
            "-CAcreateserial", "-days", "2", "-extfile", ROOT / "names", "-out", cert)
        (ROOT / "issuer.key").unlink()
        (ROOT / "cert-ready").touch()
    for host in (PANEL, APP):
        cmd("openssl", "verify", "-x509_strict", "-purpose", "sslserver", "-CAfile", CA,
            "-verify_hostname", host, cert)
    return cert, key


def route():
    folder = Path("/data/coolify/proxy/dynamic")
    certs = folder / "certs"
    certs.mkdir(mode=0o750, parents=True, exist_ok=True)
    cert, key = server_certificate(certs)
    for path in (certs, cert, key):
        shutil.chown(path, user=9999, group="ops")
        path.chmod(0o750 if path == certs else 0o640)
    ca_path = Path("/usr/local/share/ca-certificates/solo-lab.crt")
    shutil.copyfile(CA, ca_path)
    ca_path.chmod(0o644)
    cmd("update-ca-certificates")
    if PANEL not in Path("/etc/hosts").read_text():
        with open("/etc/hosts", "a") as hosts:
            hosts.write(f"\n{GUEST} {PANEL} {APP}\n")
    routes, services = {}, {}
    for name, hostname, backend in (("lab-panel", PANEL, "coolify"), ("lab-app", APP, "solo-lab-app")):
        routes[name] = {"rule": "Host(" + chr(96) + hostname + chr(96) + ")", "entryPoints": ["https"],
                        "service": name, "tls": {}}
        services[name] = {"loadBalancer": {"servers": [{"url": f"http://{backend}:8080"}]}}
    model = {"http": {"routers": routes, "services": services}, "tls": {"certificates": [{
        "certFile": "/traefik/dynamic/certs/" + cert.name, "keyFile": "/traefik/dynamic/certs/" + key.name}]}}
    config = folder / "solo-lab.yml"
    config.write_text(json.dumps(model))
    config.chmod(0o644)
    wait_for("dashboard TLS", lambda: bool(get(PANEL, "/api/health")))
    print("PASS strict certificate verification for both names and private TLS health")


def get(host, path):
    return cmd("curl", "-qfsS", "--noproxy", "*", "--max-time", "6", "--cacert", CA, "https://" + host + path)


def sentinel(*, rebind=False, trust_only=False):
    def configured():
        return docker("exec", "coolify-sentinel", "printenv", "PUSH_ENDPOINT") == "https://" + PANEL

    previous = docker("inspect", "--format", "{{.Id}}", "coolify-sentinel") if rebind else None
    if trust_only:
        # The browser must save the URL. Only attach the private DNS alias
        # and test CA to the container started by that change.
        need(not rebind, "unexpected Sentinel rebind")
        wait_for("browser-configured Sentinel URL", configured, seconds=60)
    elif rebind or not configured():
        php(r"""
$server->settings->sentinel_custom_url='https://panel.solo.test';
$server->settings->is_sentinel_debug_enabled=false;
$server->settings->save();
App\Actions\Server\StartSentinel::run($server, true, '1.1.5');
""")
    wait_for("Sentinel start", lambda: configured() and docker("inspect", "--format", "{{.State.Health.Status}}",
                                                              "coolify-sentinel") == "healthy")
    if "solo-lab-tls" not in docker("network", "ls", "--format", "{{.Name}}").splitlines():
        docker("network", "create", "--internal", "solo-lab-tls")
    for name in ("coolify-proxy", "coolify-sentinel"):
        networks = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", name))
        if "solo-lab-tls" not in networks:
            alias = ["--alias", PANEL] if name == "coolify-proxy" else []
            docker("network", "connect", *alias, "solo-lab-tls", name)
    identity = docker("inspect", "--format", "{{.Id}}", "coolify-sentinel")
    need(identity != previous, "Sentinel still uses pre-restore settings")
    if CA.read_text().strip() not in docker("exec", identity, "cat", "/etc/ssl/certs/ca-certificates.crt"):
        docker("exec", "-u", "0", "-i", identity, "sh", "-ec",
               "cat >> /etc/ssl/certs/ca-certificates.crt", data="\n" + CA.read_text())
        docker("restart", identity)
    docker("exec", identity, "curl", "-fsS", "--max-time", "8", "https://" + PANEL + "/api/health")
    heartbeat()


def sql(statement):
    return docker("exec", "coolify-db", "sh", "-ec",
                  'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
                  "lab", statement)


def heartbeat():
    started = docker("inspect", "--format", "{{.State.StartedAt}}", "coolify-sentinel")
    need(re.fullmatch(r"[0-9:.TZ-]+", started), "bad start time")
    wait_for("new Sentinel report", lambda: sql(
        "SELECT count(*) FROM servers WHERE id=0 AND sentinel_updated_at > '" + started +
        "'::timestamptz AND sentinel_updated_at > now()-interval '5 minutes'") == "1")
    print("PASS new Sentinel report after service start")


def application():
    names = docker("ps", "-a", "--format", "{{.Names}}").splitlines()
    files = ROOT / "uploads"
    files.mkdir(mode=0o755, exist_ok=True)
    staged = ROOT / "restore"
    if staged.exists():
        shutil.copyfile(staged / "canary", files / "canary")
    elif not (files / "canary").exists():
        (files / "canary").write_text(secrets.token_hex(16))
    files.chmod(0o755)
    (files / "canary").chmod(0o644)
    if "solo-lab-app" not in names:
        image = docker("inspect", "--format", "{{.Image}}", "coolify")
        docker("run", "-d", "--name", "solo-lab-app", "--restart", "unless-stopped", "--read-only",
               "--network", "coolify", "--user", "9999", "--cap-drop", "ALL", "--entrypoint", "php",
               "--health-cmd", "curl -fsS -o /dev/null http://127.0.0.1:8080/canary",
               "--health-interval", "5s", "--health-timeout", "3s", "--health-retries", "6",
               "-v", str(files) + ":/srv:ro", image, "-S", "0.0.0.0:8080", "-t", "/srv")
    if DB not in names:
        image = docker("inspect", "--format", "{{.Image}}", "coolify-db")
        password = ROOT / "pg-secret"
        password.write_text(secrets.token_hex(24))
        password.chmod(0o600)
        uid = int(docker("run", "--rm", "--network", "none", "--entrypoint", "id", image, "-u", "postgres"))
        os.chown(password, uid, -1)
        docker("run", "-d", "--name", DB, "--restart", "unless-stopped", "--network", "none",
               "-v", str(password) + ":/run/pg:ro", "-e", "POSTGRES_PASSWORD_FILE=/run/pg", image)
    wait_for("application DB", lambda: "accepting connections" in docker(
        "exec", DB, "pg_isready", "-U", "postgres", "-h", "127.0.0.1"))
    exists = docker("exec", DB, "psql", "-XAt", "-U", "postgres", "-c",
                    "SELECT to_regclass('public.lab_data') IS NOT NULL")
    if exists == "f" and staged.exists():
        with (staged / "app.dump").open("rb") as stream:
            subprocess.run(["docker", "exec", "-i", DB, "pg_restore", "--exit-on-error", "--single-transaction",
                            "--no-owner", "--no-acl", "-U", "postgres", "-d", "postgres"],
                           stdin=stream, capture_output=True, check=True, timeout=120)
    elif exists == "f":
        docker("exec", DB, "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-c",
               "CREATE TABLE lab_data AS SELECT generate_series(1,42) AS n")
    probe()


def probe():
    wait_for("application health", lambda: docker("inspect", "--format", "{{.State.Health.Status}}",
                                                 "solo-lab-app") == "healthy", seconds=45)
    need(get(APP, "/canary") == (ROOT / "uploads/canary").read_text(), "application content")
    need(docker("exec", DB, "psql", "-XAt", "-U", "postgres", "-c",
                "SELECT n FROM lab_data ORDER BY n").splitlines() == list(map(str, range(1, 43))),
         "application data")
    need(bool(get(PANEL, "/api/health")), "panel health")
    print("PASS TLS, uploaded file and application PostgreSQL canary")


def interrupted():
    from scripts import stable_host
    pending = Path("/data/coolify/.solo-vps-upgrading")
    need(not pending.is_symlink() and pending.stat().st_uid == 0 and pending.stat().st_mode & 0o777 == 0o600,
         "unprotected marker")
    lines = pending.read_text().splitlines()
    need({"managed_by=solo-vps", "from_version=4.7.8", "to_version=4.7.10",
          "state=upgrading"} <= set(lines), "unexpected transition")
    folder, = [Path(line.split("=", 1)[1]) for line in lines if line.startswith("checkpoint=")]
    need(folder.parent == stable_host.CHECKPOINTS, "checkpoint location")
    stable_host.verify_checkpoint(folder.name)
    need(docker("inspect", "--format", "{{.Config.Image}}", "coolify").endswith(":4.7.8"), "origin changed")
    print("PASS interruption before promotion, protected marker and checkpoint hashes")


def panel_version(reference):
    match = re.fullmatch(r"(?:docker\.io/)?coollabsio/coolify:(4\.7\.(?:8|10|11))(?:@sha256:[0-9a-f]{64})?",
                         reference)
    need(match, "unqualified backup source")
    return match[1]


def backup(*, app_only=False):
    from scripts import stable_host
    probe()
    version = panel_version(docker("inspect", "--format", "{{.Config.Image}}", "coolify"))
    folder = ROOT / ("export-" + version)
    folder.mkdir(mode=0o700)
    if not app_only:
        checkpoint = stable_host.prepare_checkpoint()
        stable_host.verify_checkpoint(checkpoint)
        for name in ("coolify-db.dump", "control-plane.tar.gz", "checkpoint.json"):
            shutil.copyfile(stable_host.CHECKPOINTS / checkpoint / name, folder / name)
    with (folder / "app.dump").open("xb") as stream:
        subprocess.run(["docker", "exec", DB, "pg_dump", "-Fc", "-U", "postgres", "postgres"],
                       stdout=stream, stderr=subprocess.PIPE, check=True, timeout=120)
    shutil.copyfile(ROOT / "uploads/canary", folder / "canary")
    (folder / "release").write_text(version)
    (folder / "counts").write_text(sql("SELECT (SELECT count(*) FROM users),"
                                      "(SELECT count(*) FROM teams),(SELECT count(*) FROM migrations)"))
    print("PASS application dump and file" if app_only else "PASS verified checkpoint, application dump and file")


def unpack(staged):
    for file, digest in json.loads((staged / "checkpoint.json").read_text())["files"].items():
        need(file in {"coolify-db.dump", "control-plane.tar.gz"}, "unexpected checkpoint member")
        with (staged / file).open("rb") as stream:
            need(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "archive changed")
    with tarfile.open(staged / "control-plane.tar.gz") as archive:
        need(all(not m.issym() and not m.islnk() for m in archive), "unexpected archive link")
        archive.extractall(staged / "data/coolify", filter="data")


def mismatch():
    from scripts import coolify_instance_restore as recovery
    staged = ROOT / "mismatch"
    need((staged / "release").read_text() == "4.7.11", "expected a migrated export")
    unpack(staged)
    try:
        recovery.build_plan(archive=staged / "coolify-db.dump", recovery_root=staged, expected_version="4.7.10")
    except recovery.CoolifyInstanceRestoreError as exc:
        need("does not match the expected restore version" in str(exc), "unexpected refusal")
    else:
        raise RuntimeError("wrong-version backup accepted")
    print("PASS real migrated backup refused on the older replacement before mutation")


def replacement(version):
    ref = docker("inspect", "--format", "{{.Config.Image}}", "coolify")
    need(panel_version(ref) == version, "replacement must run the matching Coolify release")
    need(sql("SELECT count(*) FROM users") == "0", "replacement already has owners")
    names = set(docker("ps", "-a", "--format", "{{.Names}}").splitlines())
    need(not (ROOT / "uploads").exists() and not {DB, "solo-lab-app"} & names,
         "replacement has application data")


def restore(version="4.7.10"):
    from scripts import coolify_instance_restore as recovery
    staged = ROOT / "restore"
    need((staged / "release").read_text() == version, "matching export required")
    replacement(version)
    unpack(staged)
    args = dict(archive=staged / "coolify-db.dump", recovery_root=staged, expected_version=version)
    recovery.build_plan(**args)
    before_key = recovery.parse_env(recovery.DEFAULT_LIVE_ENV)["APP_KEY"]
    previous = recovery.parse_env(staged / "data/coolify/source/.env")["APP_KEY"]
    need(before_key != previous, "expected a distinct replacement installation")
    token = STAMP.read_text().strip()
    with recovery.DEFAULT_TARGET_MARKER.open("x") as marker:
        marker.write(token + "\n")
    os.environ["SOLO_VPS_DISASTER_RECOVERY_CONFIRM"] = recovery.CONFIRMATION
    result = recovery.apply_restore(target_id=token, **args)
    need(result.localhost_key_authorized, "restored localhost key")
    after = recovery.parse_env(recovery.DEFAULT_LIVE_ENV)
    need(after["APP_KEY"] == before_key and previous in after.get("APP_PREVIOUS_KEYS", "").split(","),
         "replacement application key or decryption history changed")
    wait_for("restored panel", lambda: docker("inspect", "--format", "{{.State.Health.Status}}", "coolify") == "healthy")
    need(panel_version(docker("inspect", "--format", "{{.Config.Image}}", "coolify")) == version,
         "restored panel version changed")
    need(sql("SELECT (SELECT count(*) FROM users),(SELECT count(*) FROM teams),"
             "(SELECT count(*) FROM migrations)") == (staged / "counts").read_text(), "restored rows")
    need(sql("SELECT count(*) FROM users WHERE email='owner@solo.test'") == "1", "recovered owner")
    php(r"""
if (App\Models\InstanceSettings::get()->is_registration_enabled) exit(3);
if (trim(instant_remote_process(['id -un'], $server, true, true, 20, true)) !== 'ops') exit(4);
""")
    print("PASS matching-version panel restore, owner, application key history and fresh localhost SSH")


def database_check():
    folder = ROOT / "postcheck"
    need((folder / "release").read_text() == "4.7.11", "wrong migrated backup")
    image = docker("inspect", "--format", "{{.Image}}", "coolify-db")
    instance = docker("run", "-d", "--rm", "--network", "none", "--tmpfs",
                      "/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
                      "-v", str(ROOT / "pg-secret") + ":/run/pg:ro",
                      "-e", "POSTGRES_PASSWORD_FILE=/run/pg", image)
    need(re.fullmatch("[0-9a-f]{64}", instance), "wrong database identity")
    try:
        wait_for("isolated database", lambda: "accepting connections" in docker(
            "exec", instance, "pg_isready", "-U", "postgres", "-h", "127.0.0.1"))
        with (folder / "coolify-db.dump").open("rb") as stream:
            subprocess.run(["docker", "exec", "-i", instance, "pg_restore", "--exit-on-error",
                            "--no-owner", "--no-acl", "-U", "postgres", "-d", "postgres"],
                           stdin=stream, capture_output=True, check=True, timeout=180)
        query = ("SELECT (SELECT count(*) FROM users),(SELECT count(*) FROM teams),"
                 "(SELECT count(*) FROM migrations)")
        need(docker("exec", instance, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", "postgres",
                    "-c", query) == (folder / "counts").read_text(), "migrated row counts")
    finally:
        docker("stop", instance)
    print("PASS migrated database restored into network-isolated PostgreSQL and removed")


if __name__ == "__main__":
    os.umask(0o077)
    check_guest(sys.argv[1])
    sys.path.insert(0, str(ROOT))
    actions = {"owner": owner, "proxy": proxy, "route": route, "sentinel": sentinel, "application": application,
               "probe": probe, "heartbeat": heartbeat, "interrupted": interrupted, "backup": backup,
               "backup-app": lambda: backup(app_only=True), "restore": restore, "database-check": database_check,
               "mismatch": mismatch, "empty": lambda: replacement("4.7.10"),
               "restore-stable": lambda: restore("4.7.11"), "rebind": lambda: sentinel(rebind=True),
               "sentinel-trust": lambda: sentinel(trust_only=True)}
    for action in sys.argv[2:]:
        actions[action]()
