"""Local guided-host adapter. Only the guarded worker can change the Coolify service."""
from __future__ import annotations

import hashlib
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time

from scripts import inspect_coolify_proxy, inspect_coolify_sentinel, setup_host
from scripts.coolify_release import load_release
from scripts.coolify_upgrade_checkpoint import checkpoint
from scripts.operator_versions import OBSERVED_PROXIES, SENTINEL_110_IDS
from scripts.stable_release import BASE_COMMIT, BASE_DIGEST, Blocked, ROOT, MANIFEST, DIGEST, require, version

DATA = Path("/data/coolify")
SOURCE = DATA / "source"
MARKER = DATA / ".solo-vps-managed"
PENDING = DATA / ".solo-vps-upgrading"
ENV = SOURCE / ".env"
OVERRIDE = "docker-compose.solo-vps.yml"
CHECKPOINTS = Path("/var/lib/solo-vps/checkpoints")
DOCKER = "/usr/bin/docker"
PORTS = {"8080/tcp": "8000", "6001/tcp": "6001", "6002/tcp": "6002"}
ENGINE = {"live-restore": True, "log-driver": "local", "log-opts": {"max-size": "20m", "max-file": "5"}}
CLEAN = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/root",
         "DOCKER_HOST": "unix:///var/run/docker.sock"}


def run(*cmd, timeout=45, latest_image=None):
    env = CLEAN if latest_image is None else dict(CLEAN, LATEST_IMAGE=latest_image)
    result = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd="/",
                            stdin=subprocess.DEVNULL, timeout=timeout)
    require(result.returncode == 0, "HOST_COMMAND_FAILED")
    return result.stdout.strip()


def docker(*args, **kwargs):
    # Root can have a persistent context pointing at another engine. All
    # platform checks and effects belong to the daemon on this host.
    return run(DOCKER, "--host", "unix:///var/run/docker.sock", *args, **kwargs)


def image(ver, digest=None):
    version(ver)
    require(not digest or DIGEST.fullmatch(digest), "IMAGE_UNKNOWN")
    return "docker.io/coollabsio/coolify:" + ver + ("@" + digest if digest else "")


def atomic(path, data, uid=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        try:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fchown(stream.fileno(), uid, 0)
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def private(path, uid):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1024**2, "UNSAFE_FILE")
    return path.read_bytes()


def exact_env(data, key):
    rows = [line for line in data.splitlines() if re.match(rb"^\s*(?:export\s+)?" + key + rb"\s*=", line)]
    require(len(rows) == 1 and rows[0].startswith(key+b"="), "ENV_DRIFT")
    return rows[0].split(b"=", 1)[1].decode("ascii")


def environment(data, current, requested):
    require(exact_env(data, b"AUTOUPDATE") == "false" and exact_env(data, b"REGISTRY_URL") == "docker.io",
            "ENV_DRIFT")
    old = exact_env(data, b"LATEST_IMAGE")
    require(old in (current, requested), "ENV_DRIFT")
    return re.sub(rb"(?m)^LATEST_IMAGE=" + re.escape(old.encode()) + rb"$",
                  b"LATEST_IMAGE=" + requested.encode(), data)


def marker(admin, ver):
    return ("managed_by=solo-vps\ncoolify_version=" + ver + "\nlocalhost_user=" + admin + "\n").encode()


def published(ports):
    active = {key: val for key, val in (ports or {}).items() if val}
    return active == {key: [{"HostIp": "127.0.0.1", "HostPort": port}] for key, port in PORTS.items()}


def health(row):
    state = row["State"]
    return state["Running"] and state.get("Health", {}).get("Status") == "healthy"


def panel():
    """Do not run native checks inside a missing, created or stopped panel."""
    try:
        row, = json.loads(docker("container", "inspect", "coolify"))
        state = row["State"]
        require(row["Name"] == "/coolify" and state["Running"] is True
                and state["Status"] == "running" and re.fullmatch(r"[a-f0-9]{64}", row["Id"])
                and row["Config"]["Labels"]["com.docker.compose.service"] == "coolify",
                "RECONCILE_CONTAINER")
        return row
    except (Blocked, KeyError, ValueError, TypeError, subprocess.TimeoutExpired):
        raise Blocked("RECONCILE_CONTAINER") from None


def check_queue(since=None):
    # Only aggregate booleans leave PostgreSQL. No passwords or deployment names.
    query = """SELECT (SELECT count(*) FROM instance_settings WHERE update_channel='stable'
                  AND previous_update_channel IS NULL),
                  (SELECT count(*) FROM application_deployment_queues WHERE status IN ('queued','in_progress')),
                  (SELECT count(*) FROM servers WHERE id=0 AND sentinel_updated_at > now()-interval '5 minutes')"""
    if since is not None:
        require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+Z", since), "START_TIME_UNKNOWN")
        query = query[:-1] + f" AND sentinel_updated_at > '{since}'::timestamptz)"
    value = docker("exec", "coolify-db", "sh", "-c",
                   'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
                   "stable", query)
    fields = value.split("|")
    require(len(fields) == 3 and fields[0] == "1", "CHANNEL_MISMATCH")
    require(fields[1] == "0", "DEPLOYMENTS_ACTIVE")
    require(fields[2] == "1", "SENTINEL_STALE")


def check_migrations(target):
    applied = docker("exec", "coolify-db", "sh", "-c",
                     'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
                     '-c "SELECT migration FROM migrations"')
    # Upstream filenames are data only. Never interpolate them into SQL or commands.
    require(set(target["required_migrations"]) <= set(applied.splitlines()), "MIGRATIONS_PENDING")


def check_edge(admin):
    unit = run("/usr/bin/systemctl", "show", "docker.service", "--property=ExecStartPre", "--value")
    hook = "/usr/local/lib/solo-vps/coolify_proxy_ingress_guard.py"
    require(re.search(r"\{[^{}]*argv\[\]=/usr/bin/python3 " + re.escape(hook) +
                      r" --interface [^{};]+; ignore_errors=no ;[^{}]*\}", unit)
            and "MANAGE_BUILTINS=no" in Path("/etc/default/ufw").read_text().splitlines(),
            "INGRESS_GUARD")
    interfaces = {row["dev"] for family in ("-4", "-6") for row in
                  json.loads(run("/usr/sbin/ip", "-j", family, "route", "show", "default"))}
    require(interfaces and all(re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", i) for i in interfaces), "INGRESS_GUARD")
    run("/usr/bin/python3", "-IB", hook, "--check", *["--interface=" + i for i in sorted(interfaces)])
    run("/usr/bin/python3", "-IB", str(ROOT / "scripts/coolify_proxy_policy.py"), "--admin-user", admin)


def check_identity(session):
    release = platform.freedesktop_os_release()
    version_id = release.get("VERSION_ID")
    require(release.get("ID") == "ubuntu" and version_id in ("24.04", "26.04")
            and release.get("VERSION_CODENAME") == {"24.04": "noble", "26.04": "resolute"}[version_id]
            and platform.machine() == "x86_64" and session["identity"].get("ubuntu") == version_id
            and ("recovery" not in session or version_id == "24.04")
            and session["identity"]["machine"] == setup_host.digest(Path("/etc/machine-id").read_bytes())
            and session["host"] in setup_host.usable_addresses()
            and setup_host.valid_domain(session["domain"])
            and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", session["admin"]), "HOST_MISMATCH")
    require(session["identity"]["manifest"] == setup_host.digest(MANIFEST.read_bytes()),
            "INTEGRATION_REVIEW")
    require(all(path.is_dir() and not path.is_symlink() for path in (DATA.parent, DATA, SOURCE))
            and not os.path.lexists(DATA / ".solo-vps-installing"), "UNMANAGED_HOST")


def check_untouched(session, origin):
    """Cancellation needs local identity even when patch prerequisites are unavailable."""
    check_identity(session)
    row = panel()
    require(row["Id"] == origin["container_id"] and row["Image"] == origin["image_id"]
            and row["Config"]["Image"] == "docker.io/coollabsio/coolify:" + origin["tag"]
            and private(MARKER, 0) == marker(session["admin"], origin["version"])
            and setup_host.digest(private(ENV, 9999)) == origin["environment"], "CANCEL_UNSAFE")


def identify(session):
    check_identity(session)
    require(json.loads(Path("/etc/docker/daemon.json").read_bytes()) == ENGINE
            and docker("version", "--format", "{{.Server.Version}}").startswith("29."), "DOCKER_DRIFT")
    require(shutil.disk_usage(DATA).free > 3 * 1024**3, "DISK")
    base = load_release(MANIFEST)
    for name, digest in base["artifacts"].items():
        path = SOURCE / name
        require(not path.is_symlink() and "sha256:" + setup_host.digest(path.read_bytes()) == digest,
                "ARTIFACT_DRIFT")
    template = ROOT / "ansible/roles/coolify/templates/docker-compose.solo-vps.yml.j2"
    override = SOURCE / OVERRIDE
    require(not override.is_symlink() and override.read_bytes() == template.read_bytes(), "OVERRIDE_DRIFT")
    require(not any(os.path.lexists(SOURCE / f"docker-compose.{key}.yml")
                    for key in ("custom", "postgres-upgrade")), "CUSTOM_COMPOSE")
    panel()
    check_edge(session["admin"])
    return base


def components(session, base):
    proxy, agent = json.loads(docker("inspect", "coolify-proxy", "coolify-sentinel"))
    require(all(inspect_coolify_proxy.evidence(proxy).values()), "PROXY_DRIFT")
    proxy_id = proxy["Image"]
    expected = base["proxy"]
    proxy_version = expected["version"]
    for candidate, (index, config) in OBSERVED_PROXIES.items():
        if proxy_id in (index, config):
            metadata, = json.loads(docker("image", "inspect", proxy_id))
            require(metadata["Id"] == proxy_id and metadata["Architecture"] == "amd64"
                    and metadata["Os"] == "linux" and any(
                        ref.removeprefix("docker.io/").removeprefix("library/") == "traefik@" + index
                        for ref in metadata["RepoDigests"]), "PROXY_DRIFT")
            proxy_version = candidate
            break
    else:
        require(proxy_id in (expected["image_id_x86_64"], expected["image_config_id_x86_64"]), "PROXY_DRIFT")
    sentinel = docker("exec", "coolify-sentinel", "curl", "-fsS", "http://127.0.0.1:8888/api/version")
    spec = base["sentinel"]
    ids = SENTINEL_110_IDS if sentinel == "1.1.10" else {
        spec["image_id_x86_64"], spec["image_config_id_x86_64"]}
    require(sentinel in ("1.1.10", spec["version"]) and agent["Image"] in ids, "SENTINEL_DRIFT")
    inspect_coolify_sentinel.evaluate_inspect(
        [agent], expected_push_endpoint="https://" + session["domain"],
        expected_image="docker.io/coollabsio/sentinel:" + sentinel,
        expected_image_id=agent["Image"], observed_version=sentinel, expected_version=sentinel)
    result = {"proxy": proxy_version, "sentinel": sentinel, "proxy_id": proxy_id, "agent_id": agent["Image"]}
    if session.get("edge") == "cloudflare-tunnel":
        result["tunnel"] = tunnel_identity(session)
    return result


def tunnel_identity(session):
    """Bind the running connector without inspecting its token."""
    domain, name = session["domain"], session["connector"]
    require("recovery" in session and setup_host.valid_domain(domain)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,126}", name), "TUNNEL_DRIFT")
    # Docker's default inspect includes secrets in Args and Env. Select only these fields.
    fmt = "{{.Name}}|{{.State.Status}}|{{.HostConfig.NetworkMode}}|{{.Config.Image}}|{{.Image}}|{{.Id}}"
    fields = docker("container", "inspect", "--format", fmt, name).split("|")
    require(len(fields) == 6 and fields[:3] == ["/" + name, "running", "host"]
            and re.fullmatch(r"(?:docker\.io/)?cloudflare/cloudflared@sha256:[a-f0-9]{64}", fields[3])
            and DIGEST.fullmatch(fields[4]) and re.fullmatch(r"[a-f0-9]{64}", fields[5]), "TUNNEL_DRIFT")
    require(docker("image", "inspect", "--format", "{{.Id}}", fields[3]) == fields[4], "TUNNEL_DRIFT")
    return setup_host.digest("|".join(fields).encode())


def tunnel_dashboard(domain):
    """Verify the local TLS origin and the public endpoint independently."""
    require(setup_host.valid_domain(domain), "TUNNEL_DRIFT")
    try:
        addresses = {IPv4Address(info[4][0]) for info in
                     socket.getaddrinfo(domain, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)}
    except OSError:
        raise Blocked("DNS_PENDING") from None
    require(addresses and all(ip.is_global and not ip.is_multicast for ip in addresses), "DNS_PENDING")
    args = ("/usr/bin/curl", "-qsS", "--noproxy", "*", "--max-time", "10", "-o", "/dev/null",
            "https://" + domain + "/api/health")
    require(run(*args, "--resolve", domain + ":443:127.0.0.1", "-w", "%{http_code}") == "200",
            "ORIGIN_HTTPS_PENDING")
    edge = run(*args, "--resolve", domain + ":443:" + str(min(addresses)), "-w", "%{http_code} %header{cf-ray}")
    require(re.fullmatch(r"200 [a-fA-F0-9]{12,32}-[A-Z]{3}", edge), "EDGE_HTTPS_PENDING")


def runtime(session, expected, image_id=None, *, after_start=False):
    row, db, redis = json.loads(docker("inspect", "coolify", "coolify-db", "coolify-redis"))
    require(row["Config"]["Image"] == expected and DIGEST.fullmatch(row["Image"])
            and (not image_id or row["Image"] == image_id), "IMAGE_DRIFT")
    require([line for line in row["Config"]["Env"] if line.startswith("AUTOUPDATE=")]
            == ["AUTOUPDATE=false"], "AUTOUPDATE_DRIFT")
    require(all(health(item) for item in (row, db, redis)), "UNHEALTHY")
    require(published(row["NetworkSettings"]["Ports"]) and published(row["HostConfig"]["PortBindings"])
            and all(not any((item["NetworkSettings"]["Ports"] or {}).values()) for item in (db, redis)),
            "PORT_DRIFT")
    for endpoint in ("8000/api/health", "6001/up", "6002/ready"):
        require(run("/usr/bin/curl", "-qsS", "--noproxy", "*", "--max-time", "8", "-o", "/dev/null",
                    "-w", "%{http_code}", "http://127.0.0.1:" + endpoint) == "200", "UNHEALTHY")
    if session.get("edge") == "cloudflare-tunnel":
        tunnel_dashboard(session["domain"])
    else:
        setup_host.check_dashboard(session["domain"], session["host"])
    check_queue(row["State"]["StartedAt"] if after_start else None)
    return row


def inspect(session, receipt):
    base = identify(session)
    require(not os.path.lexists(PENDING), "TRANSACTION_PENDING")
    current = base["version"]
    image_id = digest = None
    if receipt:
        require(receipt["installation"] == session["installation_id"], "HOST_MISMATCH")
        current, digest, image_id = receipt["version"], receipt["digest"], receipt["image_id"]
    require(private(MARKER, 0) == marker(session["admin"], current), "MARKER_DRIFT")
    tag = image(current, digest).split(":", 1)[1]
    data = private(ENV, 9999)
    environment(data, tag, tag)
    commit = receipt["commit"] if receipt else BASE_COMMIT
    row = runtime(session, image(current, digest), image_id)
    inspect_image(row["Image"], commit, digest or BASE_DIGEST)
    return {"version": current, "commit": commit, "image_id": row["Image"], "container_id": row["Id"],
            "tag": tag, "environment": setup_host.digest(data),
            "components": components(session, base)}


def inspect_image(ref, commit, digest):
    meta, = json.loads(docker("image", "inspect", ref))
    require(meta["Architecture"] == "amd64" and meta["Os"] == "linux" and DIGEST.fullmatch(meta["Id"])
            and meta["Config"]["Labels"]["org.opencontainers.image.revision"] == commit
            and any(d.removeprefix("docker.io/") == "coollabsio/coolify@" + digest
                    for d in meta["RepoDigests"]), "IMAGE_REVISION")
    return meta["Id"]


def pull(target):
    ref = image(target["version"], target["digest"])
    docker("pull", ref, timeout=600)
    return inspect_image(ref, target["commit"], target["digest"])


def ensure_image(target, expected):
    """A paused job may have lost its unused local image to Docker cleanup."""
    ref = image(target["version"], target["digest"])
    try:
        actual = inspect_image(ref, target["commit"], target["digest"])
    except Blocked as exc:
        if str(exc) != "HOST_COMMAND_FAILED":
            raise
        actual = pull(target)  # Never resolve a new tag, digest or commit on resume.
    require(actual == expected, "IMAGE_DRIFT")


def prepare_checkpoint():
    return checkpoint(DATA, CHECKPOINTS).name


def verify_checkpoint(name):
    try:
        _verify_checkpoint(name)
    except (Blocked, OSError, ValueError, KeyError, TypeError):
        raise Blocked("CHECKPOINT_INVALID") from None


def _verify_checkpoint(name):
    require(re.fullmatch(r"coolify-[a-zA-Z0-9_-]{6,64}", name), "CHECKPOINT_INVALID")
    folder = CHECKPOINTS / name
    for path in (CHECKPOINTS, folder):
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_uid
                and stat.S_IMODE(info.st_mode) == 0o700, "CHECKPOINT_INVALID")
    hashes = json.loads(private(folder / "checkpoint.json", 0))["files"]
    for filename in ("control-plane.tar.gz", "coolify-db.dump"):
        path = folder / filename
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and not info.st_uid and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600, "CHECKPOINT_INVALID")
        with path.open("rb") as file:
            require(hashes[filename] == hashlib.file_digest(file, "sha256").hexdigest(), "CHECKPOINT_INVALID")


def compose(*args, latest_image=None):
    return docker("compose", "--env-file", str(ENV), "-f", str(SOURCE / "docker-compose.yml"),
                  "-f", str(SOURCE / "docker-compose.prod.yml"), "-f", str(SOURCE / OVERRIDE),
                  *args, timeout=600, latest_image=latest_image)


def promote(session, plan, target_id):
    old, target = plan["origin"], plan["target"]
    ref = image(target["version"], target["digest"])
    tag = ref.split(":", 1)[1]
    data = private(ENV, 9999)
    require(setup_host.digest(environment(data, tag, old["tag"])) == old["environment"], "ENV_DRIFT")
    actual = panel()
    if actual["Image"] == target_id:
        require(exact_env(data, b"LATEST_IMAGE") == tag, "ENV_DRIFT")
        require(actual["Config"]["Image"] == ref and actual["Id"] != old["container_id"],
                "RECONCILE_CONTAINER")
        return actual["Id"]  # A lost reply must not repeat a successful recreation.
    require(actual["Image"] == old["image_id"], "IMAGE_DRIFT")
    require(actual["Id"] == old["container_id"] and health(actual), "RECONCILE_CONTAINER")
    require(private(MARKER, 0) == marker(session["admin"], old["version"]), "MARKER_DRIFT")
    validate_compose(ref, preview=True)
    ensure_image(target, target_id)
    check_queue()
    if exact_env(data, b"LATEST_IMAGE") != tag:
        atomic(ENV, environment(data, old["tag"], tag), 9999)
    validate_compose(ref)
    check_queue()
    require(panel()["Id"] == old["container_id"], "RECONCILE_CONTAINER")
    compose("up", "-d", "--no-deps", "--pull", "never", "--wait", "--wait-timeout", "300", "coolify")
    started = panel()
    require(started["Image"] == target_id and started["Config"]["Image"] == ref
            and started["Id"] != old["container_id"], "RECONCILE_CONTAINER")
    return started["Id"]


def validate_compose(ref, *, preview=False):
    tag = ref.split(":", 1)[1] if preview else None
    config = json.loads(compose("config", "--format", "json", latest_image=tag))["services"]["coolify"]
    mappings = config["ports"]
    require(config["image"] == ref and len(mappings) == 3 and {str(p["target"])+"/tcp" for p in mappings} == set(PORTS) and all(
        p["host_ip"] == "127.0.0.1" and p["protocol"] == "tcp" and
        PORTS[str(p["target"])+"/tcp"] == str(p["published"]) for p in mappings), "COMPOSE_DRIFT")


def verify(session, plan, target_id, container_id):
    target = plan["target"]
    ref = image(target["version"], target["digest"])
    for attempt in range(36):
        try:
            row = runtime(session, ref, target_id, after_start=True)
            require(row["Id"] == container_id, "RECONCILE_CONTAINER")
            check_migrations(target)
            break
        except (Blocked, setup_host.Stop) as exc:
            if attempt == 35 or str(exc) not in (
                    "UNHEALTHY", "SENTINEL_STALE", "HTTPS_PENDING", "HOST_COMMAND_FAILED", "MIGRATIONS_PENDING",
                    "ORIGIN_HTTPS_PENDING", "EDGE_HTTPS_PENDING", "DNS_PENDING"):
                raise
            time.sleep(5)
    old = plan["origin"]
    require(components(session, identify(session)) == old["components"], "COMPONENT_CHANGED")
    tag = ref.split(":", 1)[1]
    data = private(ENV, 9999)
    require(exact_env(data, b"LATEST_IMAGE") == tag
            and setup_host.digest(environment(data, tag, old["tag"])) == old["environment"], "ENV_DRIFT")
    require(private(MARKER, 0) in (marker(session["admin"], old["version"]),
                                  marker(session["admin"], target["version"])), "MARKER_DRIFT")
    validate_compose(ref)
    require(inspect_image(ref, target["commit"], target["digest"]) == target_id, "IMAGE_DRIFT")
    require(panel()["Id"] == container_id, "RECONCILE_CONTAINER")
    atomic(MARKER, marker(session["admin"], target["version"]))
