"""Narrow Coolify 4.7.13 API. Loopback inside the pinned panel container, no redirects or retries."""
import re
import time
from pathlib import Path
import subprocess

from scripts.existing_common import Stop, decode, digest, encode, read, require
from scripts.node_inventory import UUID, pin, unique

MAX_BODY = 2 * 1024 * 1024


DOCKER = ["/usr/bin/docker", "--host=unix:///var/run/docker.sock"]
ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8"}

# No shell, token in argv, proxy environment, host listener or redirect. The trusted
# local Docker daemon addresses this exact running instance by immutable full ID.
REQUEST = r"""
[$path, $headers, $body, $limit, $timeout] = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
$ch = curl_init('http://127.0.0.1:8080/api/v1/'.$path);
$data = '';
$partial = false;
curl_setopt_array($ch, [
    CURLOPT_PROXY => '', CURLOPT_FOLLOWLOCATION => false, CURLOPT_TIMEOUT_MS => $timeout,
    CURLOPT_HTTPHEADER => $headers,
    CURLOPT_HEADERFUNCTION => function($ch, $line) use (&$partial) {
        if (preg_match('/^(Link|Content-Range):/i', $line)) $partial = true;
        return strlen($line);
    },
    CURLOPT_WRITEFUNCTION => function($ch, $chunk) use (&$data, $limit) {
        if (strlen($data) + strlen($chunk) > $limit) return 0;
        $data .= $chunk;
        return strlen($chunk);
    }
]);
if ($body !== null) curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
if (!curl_exec($ch)) exit(2);
echo curl_getinfo($ch, CURLINFO_RESPONSE_CODE), ' ', (int)$partial, "\n", $data;
"""


def panel_id():
    result = subprocess.run([*DOCKER, "inspect", "--type=container", "--format",
                             "{{.Id}} {{.Name}} {{.State.Running}} {{.HostConfig.NetworkMode}}",
                             "coolify"], capture_output=True, env=ENV, timeout=5)
    match = re.fullmatch(rb"([0-9a-f]{64}) /coolify true ([a-zA-Z0-9_.-]+)\n", result.stdout)
    require(not result.returncode and match and match[2] not in (b"host", b"none"), "PANEL_UNAVAILABLE")
    return match[1].decode()


class Panel:
    def __init__(self, state):
        raw = read(state / "api-token", 512)
        require(re.fullmatch(rb"[0-9]+\|[a-zA-Z0-9_-]{20,480}\n?", raw), "TOKEN_INVALID")
        self.headers = {"Authorization": "Bearer " + raw.decode().rstrip("\n"),
                        "Content-Type": "application/json", "Accept": "application/json"}
        self.container = panel_id()
        self.deadline = time.monotonic() + 60

    def request(self, path, body=None):
        wait = min(8, self.deadline - time.monotonic())
        require(wait > 0, "PANEL_TIMEOUT")
        write = body is not None
        require(not write or path == "servers" or
                (re.fullmatch(r"servers/[A-Za-z0-9_-]{12,64}/validate", path) and body == {"install": False}),
                "UNSUPPORTED_ACTION")
        headers = [f"{k}: {v}" for k, v in self.headers.items()]
        request = encode([path, headers, encode(body).decode() if write else None,
                          MAX_BODY, max(1, int(wait * 1000))])
        try:
            result = subprocess.run([*DOCKER, "exec", "-i", self.container, "php", "-r", REQUEST],
                                    input=request, capture_output=True, timeout=wait, env=ENV)
        except subprocess.TimeoutExpired:
            raise Stop("PANEL_TIMEOUT") from None
        except OSError:
            raise Stop("PANEL_UNAVAILABLE") from None
        require(not result.returncode, "PANEL_UNAVAILABLE")
        meta, _, raw = result.stdout.partition(b"\n")
        status, _, partial = meta.partition(b" ")
        require(status == (b"201" if write else b"200"), "PANEL_REFUSED")
        require(partial == b"0" and 0 < len(raw) <= MAX_BODY and time.monotonic() <= self.deadline,
                "INCOMPLETE_RESPONSE")
        if path == "version" and raw.strip() == b"4.7.13":
            return "4.7.13"
        return decode(raw)


def check_controller(spec):
    line = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()
    controller = next(n for n in spec["nodes"] if n["role"] == "controller")
    require(pin(dict(role="worker", ssh_host_key=" ".join(line[:2]))) == pin(controller),
            "CONTROLLER_HOST_CHANGED")


def check_worker(node):
    # Owner-approved private endpoint only. Never learn or replace a key here.
    result = subprocess.run(["/usr/bin/ssh-keyscan", "-4", "-T", "5", "-t", "ed25519",
                             "-p", str(node["port"]), node["ip"]], timeout=8, capture_output=True)
    lines = [line for line in result.stdout.decode().splitlines() if not line.startswith("#")]
    require(not result.returncode and len(lines) == 1 and
            " ".join(lines[0].split()[1:]) == node["ssh_host_key"], "WORKER_HOST_CHANGED")


def require_strict_mode(spec, api):
    """Read effective SSH policy from the same container that handles the request."""
    code = r"""<?php
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
if (config('constants.coolify.version') !== '4.7.13'
    || config('constants.ssh.host_key_checking') !== 'enforce') exit(2);
echo App\Models\Server::whereKey(0)->where('ip', 'host.docker.internal')->sole()->uuid;
"""
    result = subprocess.run([*DOCKER, "exec", "-i", api.container, "php"], input=code.encode(),
                            capture_output=True, timeout=10, env=ENV)
    require(not result.returncode and result.stdout == spec["controller_uuid"].encode(), "SSH_ENFORCEMENT_REQUIRED")


def observe(api, spec):
    require(api.request("version") == "4.7.13", "UNQUALIFIED_PANEL")
    team = api.request("teams/current")
    require(type(team["id"]) is int and team["id"] == spec["team"], "TEAM_MISMATCH")
    # This release uses a single unpaginated array, with no opaque cursor.
    rows = api.request("servers")
    require(type(rows) is list and 1 <= len(rows) <= 128, "INCOMPLETE_RESPONSE")
    for row in rows:
        require(UUID.fullmatch(row["uuid"]) and type(row["name"]) is str and row["name"]
                and type(row["ip"]) is str and row["ip"] and type(row["port"]) is int
                and type(row["is_usable"]) is bool and type(row["is_reachable"]) is bool, "PANEL_SCHEMA")
    for key in ("uuid", "name", "ip"):
        unique((r[key].casefold() for r in rows), "PANEL_CONFLICT")
    local = [r for r in rows if r["ip"] == "host.docker.internal"]
    require(len(local) == 1 and local[0]["uuid"] == spec["controller_uuid"], "CONTROLLER_MISMATCH")
    return rows


def key_identity(keys, node):
    require(type(keys) is list and all("private_key" not in k for k in keys), "USE_LIMITED_TOKEN")
    matches = [k for k in keys if k["uuid"] == node["private_key_uuid"]]
    require(len(matches) == 1 and matches[0]["is_weak"] is False, "KEY_REQUIRED")
    key = matches[0]
    require(type(key["id"]) is int and key["id"] > 0 and key["fingerprint"], "KEY_UNVERIFIED")
    require(sum(k.get("fingerprint") == key["fingerprint"] for k in keys) == 1, "KEY_REUSED")
    return key["id"], digest(encode(key["fingerprint"]))


def detail(api, row):
    doc = api.request("servers/" + row["uuid"])
    require(all(doc[k] == row[k] for k in ("uuid", "name", "ip", "port", "user", "description"))
            and type(doc["private_key_id"]) is int, "PANEL_CHANGED")
    return doc


def snapshot(rows):
    # Exclude changing health telemetry. Recheck controller readiness separately.
    return digest(encode(sorted([[r[k] for k in ("uuid", "name", "ip", "port", "user", "description")]
                                 for r in rows])))
