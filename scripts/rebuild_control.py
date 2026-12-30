"""Bind a rebuild to the local control database and the fresh machine's access."""
from pathlib import Path
import re
import stat
import subprocess
from types import SimpleNamespace

from scripts import coolify_instance_restore as instance, portable_database as pg
from scripts import rebuild_model as m, stable_host as host
from scripts.existing_common import HEX, decode, digest, encode, require

DOCKER = ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock")
CONTAINERS = {"coolify": "coolify", "postgres": "coolify-db", "redis": "coolify-redis"}
AUTH = Path("/home/ops/.ssh/authorized_keys")
PATH = "PATH=/usr/local/bin:/usr/bin:/bin"


def connection(row):
    ref = row["Id"]
    env = {}
    for item in row["Config"]["Env"]:
        key, sep, value = item.partition("=")
        require(sep and key not in env, "CONTROL_ENV")
        env[key] = value
    require(row["Name"] == "/coolify-db" and row["State"]["Running"] and HEX.fullmatch(ref)
            and {k for k in env if k.startswith("PG")} <= {"PGDATA", "PG_MAJOR", "PG_VERSION", "PG_SHA256"}
            and env.get("PGDATA") == "/var/lib/postgresql/data", "CONTROL_ENDPOINT")
    mount, = row["Mounts"]
    require(mount["Type"] == "volume" and mount["Name"] == "coolify-db"
            and mount["Destination"] == env["PGDATA"] and mount["RW"], "CONTROL_VOLUME")
    user, db = env["POSTGRES_USER"], env["POSTGRES_DB"]
    require(all(re.fullmatch("[A-Za-z0-9_]{1,63}", value) for value in (user, db)), "CONTROL_ENDPOINT")
    return ref, user, db


class LocalDatabase:
    def __init__(self):
        row, = decode(host.docker("inspect", "coolify-db"))
        self.ref, self.user, self.db = connection(row)
        self.command = (*DOCKER, "exec", "-i", self.ref, "/usr/bin/env", "-i", PATH, "LANG=C")
        self.args = ("-w", "-h", "/var/run/postgresql", "-p", "5432", "-U", self.user, "-d", self.db)
        value = self.sql("""SELECT system_identifier FROM pg_control_system()
            WHERE inet_server_addr() IS NULL AND current_setting('port')='5432'
            AND current_setting('data_directory')='/var/lib/postgresql/data'
            AND NOT pg_is_in_recovery() AND NOT EXISTS (SELECT FROM pg_subscription)
            AND NOT EXISTS (SELECT FROM pg_replication_slots)""")
        require(re.fullmatch("[0-9]{16,20}", value), "CONTROL_ENDPOINT")
        self.identity = m.fingerprint([self.ref, value, self.user, self.db])

    def sql(self, statement):
        # SQL, including the single encrypted key row, travels over stdin.
        return pg.run(*self.command, "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", *self.args,
                      data=statement.encode() + b"\n", failure="CONTROL_DATABASE").decode().strip()

    def check(self):
        require(LocalDatabase().identity == self.identity, "CONTROL_DATABASE_CHANGED")

    def quiet(self):
        self.check()
        require(self.sql(instance.QUIET) == "t", "CONTROL_DATABASE_BUSY")

    def inspect(self, raw):
        listing = pg.run(*self.command, "pg_restore", "--list", data=raw, limit=8 << 20,
                         timeout=120, failure="CONTROL_DUMP")
        require(raw.startswith(b"PGDMP") and b" TABLE DATA " in listing, "CONTROL_DUMP")

    def dump(self):
        self.quiet()
        data = pg.run(*self.command, "pg_dump", *self.args, "--format=custom", limit=24 << 20,
                      timeout=600, failure="CONTROL_DUMP")
        self.inspect(data)
        self.quiet()
        return data

    def import_data(self, raw):
        self.quiet()
        pg.run(*self.command, "pg_restore", *self.args, "--exit-on-error", "--clean", "--if-exists",
               "--no-acl", "--no-owner", "--single-transaction", data=raw, timeout=900,
               failure="CONTROL_IMPORT")
        self.quiet()


def database(statement):
    return LocalDatabase().sql(statement)


def sensor_clock(db, *, started=None):
    """Read both clocks in one local query. Zero denotes no prior report."""
    constraint = ""
    if started is not None:
        require(isinstance(started, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z", started),
            "START_TIME_UNKNOWN")
        constraint = f""" AND sentinel_updated_at > '{started}'::timestamptz
             AND sentinel_updated_at > statement_timestamp() - interval '5 minutes'"""
    row = db.sql("""SELECT coalesce((extract(epoch FROM sentinel_updated_at)*1000000)::bigint,0),
             (extract(epoch FROM statement_timestamp())*1000000)::bigint FROM servers WHERE id=0""" + constraint)
    require(row, "SENTINEL_STALE")
    reported, now = row.split("|")
    require(re.fullmatch("[0-9]{1,18}", reported) and re.fullmatch("[1-9][0-9]{1,17}", now), "SENSOR_CLOCK")
    return int(reported), int(now)


def public_id(uuid):
    require(m.UUID.fullmatch(uuid), "KEY_HISTORY")
    path = instance.DEFAULT_LIVE_KEYS / ("ssh_key@" + uuid)
    info = path.lstat()
    require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode) and info.st_uid in (0, 9999)
            and info.st_nlink == 1 and info.st_size <= 65536 and not info.st_mode & 0o077, "PANEL_CREDENTIALS")
    fields = host.run("/usr/bin/ssh-keygen", "-y", "-P", "", "-f", str(path)).split()
    require(len(fields) >= 2 and fields[0] == "ssh-ed25519" and path.stat().st_ctime_ns == info.st_ctime_ns,
            "PANEL_CREDENTIALS")
    return digest(fields[1].encode())


def authorized(public, excluded=None):
    info = AUTH.lstat()
    require(AUTH.resolve(strict=True) == AUTH and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022
            and info.st_nlink == 1 and info.st_size <= 1 << 20, "ADMIN_ACCESS")
    data = AUTH.read_bytes()
    keys = []
    for line in data.splitlines():
        fields = line.strip().split()
        if not fields or fields[0].startswith(b"#"):
            continue
        # Only a plain Ed25519 entry is positive evidence. Treat an older
        # key anywhere on an active line as a conflict, even with options.
        require(excluded not in {digest(field) for field in fields}, "ADMIN_ACCESS")
        if len(fields) > 1 and fields[0] == b"ssh-ed25519":
            keys.append(digest(fields[1]))
    require(keys.count(public) == 1 and info.st_ctime_ns == AUTH.stat().st_ctime_ns,
            "ADMIN_ACCESS")
    return digest(data)


def key_ids(settings):
    pair = {}
    for name in ("APP_KEY", "APP_PREVIOUS_KEYS"):
        value = settings.get(name, "")
        require(re.fullmatch(r"base64:[A-Za-z0-9+/]{43}=", value), "KEY_HISTORY")
        pair[name] = digest(value.encode())
    require(len(set(pair.values())) == 2, "KEY_HISTORY")
    return pair


def history(expected, *, live=True):
    require(key_ids(instance.parse_env(instance.DEFAULT_LIVE_ENV)) == expected, "KEY_HISTORY")
    if live:
        values = decode(host.docker("inspect", "-f", "{{json .Config.Env}}", "coolify"))
        fields = {}
        for entry in values:
            name, _, value = entry.partition("=")
            require(name not in fields, "KEY_HISTORY")
            fields[name] = value
        require(key_ids(fields) == expected, "KEY_HISTORY")


def fresh_login(uuid, public):
    """Open an independent session from the panel with the sole active key."""
    require(m.UUID.fullmatch(uuid) and public_id(uuid) == public, "LOCAL_KEY_MISMATCH")
    key = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()[:2]
    require(len(key) == 2 and key[0] == "ssh-ed25519"
            and re.fullmatch(r"[A-Za-z0-9+/]{68}", key[1]), "SSH_PROFILE")
    result = host.docker("exec", "coolify", "ssh", "-F", "/dev/null",
                         "-oBatchMode=yes", "-oConnectTimeout=8", "-oControlMaster=no",
                         "-oPreferredAuthentications=publickey", "-oCertificateFile=none",
                         "-oControlPath=none", "-oIdentityAgent=none", "-oIdentitiesOnly=yes",
                         "-oHostKeyAlias=solo-rebuild", "-oStrictHostKeyChecking=yes",
                         "-oUserKnownHostsFile=/dev/null", "-oGlobalKnownHostsFile=/dev/null",
                         "-oKnownHostsCommand=/bin/echo solo-rebuild " + " ".join(key),
                         "-oHostKeyAlgorithms=ssh-ed25519", "-T", "-i",
                         "/var/www/html/storage/app/ssh/keys/ssh_key@" + uuid,
                         "ops@host.docker.internal", "id -un", timeout=20)
    require(result == "ops", "FRESH_PANEL_LOGIN")


def binding(db, exclude=None):
    row = decode(db.sql("""SELECT json_build_array(pk.uuid, pk.private_key, pk.fingerprint)
        FROM private_keys pk JOIN servers s ON pk.id=s.private_key_id
        WHERE s.id=0 AND pk.team_id=0 AND NOT pk.is_git_related AND (SELECT count(*) FROM private_keys)=1"""))
    uuid, ciphertext, fingerprint = row
    require(m.UUID.fullmatch(uuid) and re.fullmatch("[a-zA-Z0-9+/=]{64,65536}", ciphertext)
            and re.fullmatch("[a-zA-Z0-9+/=_:-]{16,128}", fingerprint), "KEY_HISTORY")
    public = public_id(uuid)
    return dict(uuid=digest(uuid.encode()), public=public, auth=authorized(public, exclude),
                record=m.fingerprint(row)), row


def bind_fresh(db, prior, original, expected):
    """Keep the destination localhost credentials. No source key enters authorized_keys."""
    uuid, ciphertext, fingerprint = prior
    require(m.UUID.fullmatch(original["uuid"]) and original["uuid"] != uuid
            and expected["record"] == m.fingerprint(prior), "FRESH_KEY_REQUIRED")
    # The old ID is the foreign key of the restored server. Retain the ID but
    # bind its one key to the already-authorized, encrypted replacement record.
    sql = f"""BEGIN;
    CREATE TEMP TABLE fresh (uuid text, cipher text, fingerprint text) ON COMMIT DROP;
    COPY fresh FROM STDIN;
{uuid}\t{ciphertext}\t{fingerprint}
\\.
    WITH changed AS (
        UPDATE private_keys pk SET uuid=f.uuid,private_key=f.cipher,fingerprint=f.fingerprint
        FROM fresh f, servers s WHERE s.id=0 AND s.private_key_id=pk.id AND pk.team_id=0
        AND pk.uuid='{original["uuid"]}' AND NOT pk.is_git_related
        AND (SELECT count(*) FROM private_keys)=1 RETURNING pk.id)
    SELECT 1 / count(*) FROM changed;
    COMMIT;"""
    require(db.sql(sql) == "1" and binding(db, original["key"])[0] == expected, "LOCAL_KEY_MISMATCH")


def compose_command():
    files = instance.COMPOSE_FILES
    args = [*DOCKER, "compose", "--env-file", str(instance.DEFAULT_LIVE_ENV)]
    for path in files:
        instance.require_regular(path, "guided Compose file")
        args += ["-f", str(path)]
    return args


def reference(item, name, expected):
    ref = item.get("image", "")
    require(item.get("container_name") == name and "build" not in item and not ref.startswith("-")
            and re.fullmatch(r"[a-z0-9./_-]+:[a-zA-Z0-9_.-]+(?:@sha256:[0-9a-f]{64})?", ref), "PANEL_COMPOSE")
    image_id, available = decode(host.docker("image", "inspect", "-f",
                                "[{{json .Id}},{{json .RepoDigests}}]", ref))
    require(image_id == expected, "CONTROL_IMAGE_DRIFT")
    tagged, _, pinned_digest = ref.partition("@")
    base = tagged.rsplit(":", 1)[0].removeprefix("docker.io/")
    if base.startswith("library/") and base.count("/") == 1:
        base = base.removeprefix("library/")
    # Docker can display familiar or fully qualified Docker Hub names.
    # Only official single-component names have a library/ alias.
    aliases = {base}
    if "/" not in base or "." not in base.partition("/")[0] and base.partition("/")[0] != "localhost":
        aliases.add("docker.io/" + base)
    if "/" not in base:
        aliases.update(("library/" + base, "docker.io/library/" + base))
    require(isinstance(available, list) and all(isinstance(v, str) for v in available), "CONTROL_IMAGE_DRIFT")
    choices = {value for repo, _, value in (v.partition("@") for v in available)
               if repo in aliases and re.fullmatch(r"sha256:[a-f0-9]{64}", value)}
    require(len(choices) == 1 and (not pinned_digest or pinned_digest in choices), "CONTROL_IMAGE_DRIFT")
    resolved = tagged + "@" + choices.pop()
    require(host.docker("image", "inspect", "-f", "{{.Id}}", resolved) == image_id,
            "CONTROL_IMAGE_DRIFT")
    return resolved


def pinned(platform):
    args = compose_command()
    config = decode(pg.run(*args, "config", "--format", "json", failure="PANEL_COMPOSE"))
    services = config["services"]
    require(config["name"] == "source" and set(services) == set(CONTAINERS) | {"soketi"}
            and services["soketi"].get("deploy", {}).get("replicas") == 0, "PANEL_COMPOSE")
    hashes = dict(line.split() for line in pg.run(*args, "config", "--hash", "*").decode().splitlines())
    override = {}
    for key, name in CONTAINERS.items():
        label = host.docker("inspect", "-f", '{{index .Config.Labels "com.docker.compose.config-hash"}}', name)
        require(HEX.fullmatch(label) and hashes[key] == label, "CONTROL_COMPOSE_DRIFT")
        override[key] = dict(image=reference(services[key], name, platform["images"][name]))
    body = encode({"services": override})
    bound = decode(pg.run(*args, "-f", "-", "config", "--format", "json", data=body, failure="PANEL_COMPOSE"))
    for key, change in override.items():
        services[key]["image"] = change["image"]
    require(config == bound, "CONTROL_COMPOSE_DRIFT")
    return body


def target(platform):
    db = LocalDatabase()
    env = instance.parse_env(instance.DEFAULT_LIVE_ENV)
    require(re.fullmatch(r"base64:[A-Za-z0-9+/]{43}=", env.get("APP_KEY", ""))
            and not env.get("APP_PREVIOUS_KEYS"), "FRESH_KEY_REQUIRED")
    return dict(database=db.identity, access=binding(db)[0], pins=digest(pinned(platform)),
                current=digest(env["APP_KEY"].encode()))


def activate(doc, previous, local, start, recheck):
    """Keep the fresh SSH relationship. No named copy of the source key, env or dump."""
    original = doc["panel"]
    platform = doc["info"]["platform"]
    db = LocalDatabase()
    require(db.identity == local["database"], "CONTROL_DATABASE_CHANGED")
    expected, row = binding(db, original["key"])
    require(expected == local["access"] and original["uuid"] != row[0], "FRESH_KEY_REQUIRED")
    raw = m.binary(original["dump"], 24 << 20)
    db.inspect(raw)
    override = pinned(platform)
    require(digest(override) == local["pins"], "CONTROL_COMPOSE_DRIFT")
    recheck()
    start("IMPORTING_PANEL")
    args = SimpleNamespace(db_user=db.user, db_name=db.db)
    stopped = instance._stop_control(args, instance._replacement_runner(subprocess.run))
    require(stopped == db.ref and binding(db, original["key"])[0] == expected, "CONTROL_DATABASE_CHANGED")
    db.import_data(raw)
    imported, _ = sensor_clock(db)
    bind_fresh(db, row, original, expected)
    keys = dict(APP_KEY=local["current"], APP_PREVIOUS_KEYS=digest(previous.encode()))
    instance.update_previous_keys(instance.DEFAULT_LIVE_ENV, previous)
    history(keys, live=False)
    # Only restart the three checked services. The generated override contains
    # immutable references. It has no credentials and is supplied through stdin.
    pg.run(*compose_command(), "-f", "-", "up", "-d", "--pull", "never", "--no-build", "--no-deps",
           "--force-recreate", *CONTAINERS, data=override, timeout=480, failure="PANEL_START")
    history(keys)
    start("PANEL_IMPORTED", sensor_imported=imported)
