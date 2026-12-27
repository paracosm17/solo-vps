"""Bind saved Coolify input, the resolved private Compose model and the running service."""
from pathlib import Path
import re
import stat
import subprocess

from scripts import portable_database as pg, rebuild_model as m, stable_host as host
from scripts.existing_common import Stop, decode, require

PATH = Path("/data/coolify/services")
TEMPLATE = m.ROOT / "templates/portable/compose.yaml"
REFERENCE = re.compile(r"[a-z0-9][a-z0-9._:/-]{0,256}(?:@sha256:[a-f0-9]{64})?")
PHP = r"""<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$service=App\Models\Service::where('uuid', '%s')->where('server_id', 0)->firstOrFail();
if ($service->connect_to_docker_network || $service->is_maintenance_enabled) exit(9);
echo json_encode([$service->docker_compose_raw, $service->docker_compose, $service->workdir()]);
"""


def document(raw):
    import yaml

    class Single(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            result = super().construct_mapping(node, deep)
            require(len(result) == len(node.value), "DUPLICATE_SETTING")
            return result

    require(0 < len(raw) <= 65536, "COMPOSE_SIZE")
    for event in yaml.parse(raw, Loader=Single):
        require(not getattr(event, "anchor", None), "COMPOSE_INDIRECTION")
    return yaml.load(raw, Loader=Single)


def profile(row, data):
    """The only customizable fields are the approved local binary and its command."""
    expected = document(TEMPLATE.read_text().replace("/blog/", "/" + row["slot"] + "/"))
    actual = document(data)
    app = actual["services"]["web"]
    ref = app["image"]
    args = app["command"]
    require(REFERENCE.fullmatch(ref) and not ref.endswith(":latest")
            and type(args) is list and args and all(isinstance(v, str) and v and "$" not in v for v in args),
            "UNSUPPORTED_COMPOSE")
    allowed = expected["services"]["web"]
    allowed.update(image=ref, command=args)
    if app.get("pull_policy") == "never":
        allowed.update(pull_policy="never")
    require(m.fingerprint(actual) == m.fingerprint(expected), "UNSUPPORTED_COMPOSE")
    return m.fingerprint(args), {k: v["image"] for k, v in actual["services"].items()}


def image_ids(row, refs):
    for part, kind in (("web", "image"), ("database", "postgres")):
        ref = refs[part]
        require(REFERENCE.fullmatch(ref) and host.docker(
            "image", "inspect", "-f", "{{.Id}}", ref) == row[kind], "SERVICE_IMAGE")


def saved(row):
    key = row["service"]
    require(m.UUID.fullmatch(key), "SERVICE_PROFILE")
    # This read boots Laravel. On a busy replacement its cost is much higher
    # than a local SQL query. Never retry a timed-out invocation in this call.
    try:
        data = pg.run("docker", "exec", "-i", "coolify", "php", data=(PHP % key).encode(),
                      timeout=120, failure="SERVICE_CONFIGURATION")
    except subprocess.TimeoutExpired:
        raise Stop("SERVICE_READ_TIMEOUT") from None
    raw, parsed, path = decode(data)
    folder = PATH / key
    require(str(folder) == path, "SERVICE_PATH")
    command, refs = profile(row, raw)
    image_ids(row, refs)
    rendered = document(parsed)
    require(set(rendered) <= {"services", "volumes", "networks", "configs", "name"}
            and not rendered.get("configs") and set(rendered["services"]) == {"web", "database"},
            "SAVED_COMPOSE")
    for k, item in rendered["services"].items():
        require(item["image"] == refs[k] and item.get("env_file", []) in ([], [".env"])
                and not {"build", "extends", "volumes_from",
                "privileged", "devices", "configs", "secrets", "post_start", "pre_stop",
                "provider"}.intersection(item), "SAVED_COMPOSE")
    return folder, parsed, command, refs, m.fingerprint([raw, parsed])


def witness(row, *, running):
    folder, parsed, command, refs, record = saved(row)
    compose = folder / "docker-compose.yml"
    env = folder / ".env"
    require(folder.resolve(strict=True) == folder, "SERVICE_PATH")
    for path in (compose, env):
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 65536, "SERVICE_PATH")
    require(compose.read_text().strip() == parsed.strip(), "SAVED_COMPOSE_CHANGED")
    # The panel writes this exact file and uses the service UUID for the project.
    key = row["service"]
    args = ("compose", "--project-directory", str(folder), "-f", str(compose),
            "--project-name", key, "--env-file", str(env), "config")
    resolved = decode(host.docker(*args, "--format", "json"))
    parts = resolved["services"]
    require(set(parts) == {"web", "database"} and resolved["name"] == key, "SERVICE_COMPOSE")
    hashes = dict(line.split() for line in host.docker(*args, "--hash", "*").splitlines())
    require(set(hashes) == set(parts) and all(m.HEX.fullmatch(h) for h in hashes.values()), "COMPOSE_HASH")
    require(m.fingerprint(parts["web"]["command"]) == command, "SERVICE_COMMAND")
    for name, item in parts.items():
        require(item["image"] == refs[name] and item["container_name"] == name + "-" + key
                and item.get("pull_policy", "missing") in ("never", "missing", "if_not_present"),
                "SERVICE_COMPOSE")
        if running:
            label = host.docker("inspect", "-f", '{{index .Config.Labels "com.docker.compose.config-hash"}}',
                                item["container_name"])
            require(label == hashes[name], "UNDEPLOYED_COMPOSE")
    return dict(command=command, config=m.fingerprint([record, hashes, resolved]))
