"""Check the Coolify deployment and its writable surface before moving data."""
from pathlib import Path
import re
import time

from scripts.existing_common import HEX, Stop, decode, digest, encode, require
from scripts.portable_database import run

INDEX = ("application/vnd.oci.image.index.v1+json",
         "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFEST = ("application/vnd.oci.image.manifest.v1+json",
            "application/vnd.docker.distribution.manifest.v2+json")
CONFIG = ("application/vnd.oci.image.config.v1+json",
          "application/vnd.docker.container.image.v1+json")


def image_blob(ref):
    """Local content only. Never fetch, tag or resolve a mutable name."""
    require(isinstance(ref, str) and re.fullmatch("sha256:[a-f0-9]{64}", ref), "IMAGE_OR_RUNTIME")
    raw = run("/usr/bin/ctr", "--address", "/run/containerd/containerd.sock", "--namespace", "moby",
              "content", "get", ref, failure="IMAGE_OR_RUNTIME")
    require("sha256:" + digest(raw) == ref, "IMAGE_OR_RUNTIME")
    try:
        data = decode(raw)
    except (ValueError, RecursionError):
        raise Stop("IMAGE_OR_RUNTIME") from None
    require(isinstance(data, dict), "IMAGE_OR_RUNTIME")
    return data


def image_match(row, profile, endpoint, field):
    """Different Docker stores can name the same config by different descriptors."""
    expected = profile[field]
    cross = profile.get("containerd")
    if not cross:
        require(row["Image"] == expected, "IMAGE_OR_RUNTIME")
        return
    desc = row.get("ImageManifestDescriptor")
    if endpoint != profile[cross["side"]]:
        require(row["Image"] == expected and desc is None, "IMAGE_OR_RUNTIME")
        return
    ref = cross[field]
    require(row["Image"] == ref and isinstance(desc, dict) and desc.get("mediaType") in MANIFEST
            and isinstance(desc.get("digest"), str), "IMAGE_OR_RUNTIME")
    manifest = image_blob(ref)
    if manifest.get("mediaType") in INDEX:
        entries = manifest.get("manifests")
        require(type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"] == 2 and isinstance(entries, list)
                and all(isinstance(item, dict) for item in entries), "IMAGE_OR_RUNTIME")
        selected = [item for item in entries if isinstance(item.get("platform"), dict)
                    and item["platform"].get("os") == "linux" and item["platform"].get("architecture") == "amd64"]
        require(len(selected) == 1 and selected[0].get("mediaType") == desc["mediaType"]
                and selected[0].get("digest") == desc.get("digest"), "IMAGE_OR_RUNTIME")
        ref = selected[0]["digest"]
        manifest = image_blob(ref)
    config = manifest.get("config")
    require(desc.get("digest") == ref and type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"] == 2
            and manifest.get("mediaType") == desc["mediaType"] and isinstance(config, dict)
            and config.get("mediaType") in CONFIG and config.get("digest") == expected, "IMAGE_OR_RUNTIME")
    actual = image_blob(expected)
    require(actual.get("os") == "linux" and actual.get("architecture") == "amd64", "IMAGE_OR_RUNTIME")


def fields(record):
    pairs = [entry.split("=", 1) for entry in record["Config"]["Env"]]
    env = dict(pairs)
    require(len(env) == len(pairs), "SERVICE_ENV")
    return env


def endpoint(web, db, profile, endpoint, home):
    project = endpoint["service"]
    for name, row, field in (("web", web, "image"), ("database", db, "postgres")):
        labels = row["Config"]["Labels"]
        host = row["HostConfig"]
        require(labels.get("coolify.managed") == "true" and labels.get("coolify.type") == "service"
                and labels.get("com.docker.compose.project") == project
                and labels.get("com.docker.compose.service") == name
                and row["Name"] == "/" + name + "-" + project, "SERVICE_ID")
        require(HEX.fullmatch(row["Id"]) and row["State"]["Status"] == "running", "IMAGE_OR_RUNTIME")
        image_match(row, profile, endpoint, field)
        require(not host["Privileged"] and not host.get("CapAdd") and not host.get("Devices")
                and not host.get("PidMode") and not host.get("PortBindings") and not host.get("PublishAllPorts")
                and not host.get("Tmpfs") and not host.get("VolumesFrom")
                and not any(row["NetworkSettings"]["Ports"].values())
                and len(row["NetworkSettings"]["Networks"]) == 1
                and host["RestartPolicy"]["Name"] == "unless-stopped", "SERVICE_ISOLATION")
    require(db["State"].get("Health", {}).get("Status") == "healthy"
            and set(web["NetworkSettings"]["Networks"]) == set(db["NetworkSettings"]["Networks"])
            and set(db["NetworkSettings"]["Networks"]) == {project}, "SERVICE_NETWORK")
    cfg = web["Config"]
    security = web["HostConfig"]
    require(cfg["User"] == "10001:10001" and cfg["Entrypoint"] == ["python3", "-IB", "/solo/gate/runner.py"]
            and cfg["Cmd"] and security["ReadonlyRootfs"] and security["CapDrop"] == ["ALL"]
            and security["SecurityOpt"] == ["no-new-privileges:true"]
            and not security.get("Init") and not cfg.get("Healthcheck"), "SUPERVISOR_REQUIRED")
    app, sql = fields(web), fields(db)
    require(db["Config"]["Entrypoint"] == ["/bin/sh", "/solo-postgres.sh"]
            and db["Config"]["Cmd"] in ([], None) and sql.get("PGDATA") == "/var/lib/postgresql/data"
            and {k for k in sql if k.startswith("PG")} <=
            {"PG_MAJOR", "PG_VERSION", "PG_SHA256", "PGDATA", "PGPASSWORD"}
            and {k for k in app if k.startswith("PG")} == {"PGUSER", "PGHOST", "PGDATABASE", "PGPASSWORD"}
            and "POSTGRES_PASSWORD" not in sql and "POSTGRES_PASSWORD" not in app
            and not any(k.startswith("LD_") for k in sql), "DATABASE_ENDPOINT")
    require((app.get("PGHOST"), app.get("PGUSER"), app.get("PGDATABASE")) == ("database", "solo_app", "portable")
            and app.get("PGPASSWORD") == sql.get("APP_PASSWORD") and len(app["PGPASSWORD"]) >= 16
            and sql.get("POSTGRES_DB") == "portable" and sql.get("POSTGRES_USER", "postgres") == "postgres"
            and "POSTGRES_HOST_AUTH_METHOD" not in sql
            and not any(k.startswith(("LD_", "PYTHON")) for k in app if k != "PYTHON_VERSION"),
            "SERVICE_ENV")
    require(len(web["Mounts"]) == 2 and len(db["Mounts"]) == 3, "EXTRA_MOUNT")
    mounts = {(m["Destination"], m["Type"], m.get("Source"), m["RW"]) for m in web["Mounts"]}
    require(mounts == {("/solo/gate", "bind", str(home / "gate"), False),
                       ("/solo/files", "bind", str(home / "files"), True)}, "SERVICE_MOUNTS")
    binds = [m for m in db["Mounts"] if m["Type"] == "bind"]
    volumes = [m for m in db["Mounts"] if m["Type"] == "volume"]
    require(len(binds) == 2 and len(volumes) == 1
            and {(mount["Source"], mount["Destination"], mount["RW"]) for mount in binds} ==
            {(str(home / "gate/role.sql"), "/docker-entrypoint-initdb.d/01-role.sql", False),
             (str(home / "gate/postgres.sh"), "/solo-postgres.sh", False)}
            and volumes[0]["Destination"] == "/var/lib/postgresql/data" and volumes[0]["RW"], "SERVICE_MOUNTS")
    return volumes[0]["Source"]


def inspect(profile, side, home):
    point = profile[side]
    service = point["service"]
    web, db = decode(run("docker", "inspect", "web-" + service, "database-" + service,
                         failure="SERVICE_UNAVAILABLE"))
    volume = Path(endpoint(web, db, profile, point, home))
    rows = run("docker", "ps", "-aq", "--no-trunc").decode().splitlines()
    require(2 <= len(rows) <= 256 and all(HEX.fullmatch(v) for v in rows)
            and {web["Id"], db["Id"]}.issubset(rows), "INVENTORY_CHANGED")
    others = sorted(set(rows) - {web["Id"], db["Id"]})
    if others:
        items = run("docker", "inspect", "-f", "{{json .Mounts}}", *others).splitlines()
        require(len(items) == len(others), "INVENTORY_CHANGED")
        for raw in items:
            for entry in decode(raw) or ():
                if entry.get("Source"):
                    path = Path(entry["Source"]).resolve()
                    require(all(not (path.is_relative_to(base) or base.is_relative_to(path))
                                for base in (home, volume)), "SHARED_STORAGE")
    command = digest(encode(web["Config"]["Cmd"]))
    identity = digest(encode([service, command, str(volume)]))
    addresses = tuple(row["NetworkSettings"]["Networks"][service]["IPAddress"] for row in (web, db))
    return web["Id"], db["Id"], identity, command, addresses


def database_endpoint(web, addresses):
    probe = """import socket,sys
resolved = {a[4][0] for a in socket.getaddrinfo('database',5432,type=socket.SOCK_STREAM)}
if resolved != {sys.argv[1]}:
    raise SystemExit(1)
with socket.create_connection((sys.argv[1],5432),timeout=3) as s:
    if s.getsockname()[0]!=sys.argv[2]:
        raise SystemExit(1)
"""
    require(all(addresses), "DATABASE_ENDPOINT")
    run("docker", "exec", web, "python3", "-IBc", probe, addresses[1], addresses[0],
        timeout=10, failure="DATABASE_ENDPOINT")


def application_connection(web, addresses):
    value = run("docker", "exec", web, "/usr/bin/psql", "-XAtqw", "-c",
                "SELECT current_user,current_database(),host(inet_client_addr()),"
                "host(inet_server_addr()),inet_server_port()", failure="APPLICATION_DATABASE")
    require(all(addresses) and value.strip().decode() == "solo_app|portable|" + "|".join(addresses) + "|5432",
            "APPLICATION_DATABASE")


def health(container, delay):
    probe = ("import http.client; c=http.client.HTTPConnection('127.0.0.1',8080,timeout=2);"
             "c.request('GET','/health'); r=c.getresponse();"
             "raise SystemExit(int(r.status!=200 or r.read(16)!=b'ready'))")
    end = time.monotonic() + delay
    while True:
        try:
            run("docker", "exec", container, "python3", "-IBc", probe, timeout=8, failure="APPLICATION_HEALTH")
            return
        except Stop:
            if time.monotonic() >= end:
                raise
            time.sleep(1)


def started(container):
    return run("docker", "inspect", "-f", "{{.State.StartedAt}}", container,
               timeout=10, failure="SERVICE_UNAVAILABLE").strip()


def await_supervisor(container, previous):
    # Closing the gate makes PID 1 exit to remove detached children. During
    # Docker restart the old network namespace cannot answer an endpoint probe.
    until = time.monotonic() + 55
    while time.monotonic() < until:
        current = started(container)
        if current and current != previous and stopped(container):
            return
        time.sleep(0.4)
    raise Stop("SUPERVISOR_RESTART_REQUIRED")


def stopped(container):
    try:
        rows = run("docker", "top", container, "-eo", "pid,uid,comm", failure="APPLICATION_BUSY").decode().splitlines()
        return len(rows) == 2 and re.fullmatch(r"\s*\d+\s+10001\s+python3\S*\s*", rows[1]) is not None
    except Stop:
        return False
