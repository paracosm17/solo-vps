"""Disposable guest ONLY. Create a dedicated panel key and exercise an isolated worker."""
import http.client
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, "/opt/solo-lab/tests")
from lab_guest import check_guest, cmd, need

HERE = Path("/opt/solo-lab/nodes")
sys.path.insert(0, str(HERE))
from scripts.coolify_nodes import Panel
from scripts.existing_common import decode, encode, read, save
from scripts.node_inventory import fingerprint
from scripts.operator_nodes import canonical_state


def bootstrap(state):
    # The disposable owner exists only in tests/lab_guest.py. No SQL or external tokens.
    source = (HERE / "resource.py").read_text().split('php = r"""')[1].split('"""')[0]
    source = source.replace("['read','write','deploy']", "['read','write']")
    token = cmd("docker", "exec", "-i", "coolify", "php", data=source)
    path = state / "api-token"
    save(path, token.encode(), previous=read(path) if path.exists() else None)
    return Panel(state)


def add_key(api, alias, key):
    # Only in this isolated lab, send the throwaway key to the local test panel.
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=10)
    try:
        conn.request("POST", "/api/v1/security/keys",
                     encode(dict(name="lab-worker-" + alias, private_key=key.read_text())), api.headers)
        response = conn.getresponse()
        need(response.status == 201, "fixture key")
        result = decode(response.read())
    finally:
        conn.close()
    return result["uuid"]


def setup(state, worker_pin, *, port=22, alias="apps", ttl=870):
    api = bootstrap(state)
    local, = api.request("servers")
    need(local["ip"] == "host.docker.internal", "localhost")
    key_id = add_key(api, alias, HERE / "worker")
    import base64
    public = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()[1]
    rows = [dict(name="primary", cluster="blue", role="controller",
                 host_fingerprint=fingerprint(base64.b64decode(public))),
            dict(name="front", cluster="blue", role="ingress", host_fingerprint=fingerprint(b"inventory-fixture")),
            dict(name=alias, cluster="blue", role="worker", ip="192.168.247.1", user="root",
                 port=port, ssh_host_key=worker_pin, private_key_uuid=key_id,
                 prepared_until=int(time.time()) + ttl),
            dict(name="future", cluster="green", role="planned")]
    registry = state / "registry.json"
    old = read(registry) if alias == "replacement" else None
    if old:
        need(decode(old)["controller_uuid"] == local["uuid"] and not decode(read(state / "registrations.json")),
             "previous enrollment still exists")
    save(registry, encode(dict(schema="solo-vps.inventory.v1", team=0,
                               controller_uuid=local["uuid"], nodes=rows)), previous=old)


def worker_alias(state):
    alias = decode(read(state / "registry.json"))["nodes"][2]["name"]
    need(alias in ("apps", "replacement"), "lab worker")
    return alias


def archived(state):
    # Reuse the short-lived lab grant from the explicit refresh before absence.
    # A failed check must never enable the API or mint another token.
    registry = decode(read(state / "registry.json"))
    need(registry["nodes"][2]["name"] == "apps" and not decode(read(state / "registrations.json"))
         and len(list(state.glob("absent-*.json"))) == 1, "old receipt still active")
    local, = Panel(state).request("servers")
    need(local["ip"] == "host.docker.internal" and local["uuid"] == registry["controller_uuid"],
         "unexpected membership")


def test(state):
    def cli(action, *args, status=0):
        proc = subprocess.run([HERE / "bin/solo-vps", "nodes", action, "--state", state, *args],
                              timeout=90, capture_output=True)
        result = decode(proc.stdout)
        print(action, result["reason_code"], flush=True)
        need(proc.returncode == status and result["exit_code"] == status, action)
        return result

    need(cli("list")["nodes"][1]["panel"] == "INVENTORY_ONLY", "edge")
    need(cli("plan", "--node", "front", status=2)["reason_code"] == "WORKER_ONLY", "role")
    target = ("--node", worker_alias(state), "--validate")
    cli("status")
    plan = cli("plan", *target)
    apply = (*target, "--exclusive", "--approve-plan")
    if plan["changes"]:
        need(cli("apply", *apply, "0"*64, status=2)["reason_code"] == "PLAN_CHANGED", "approval")
    done = cli("apply", *apply, plan["plan_id"])
    path = state / "registrations.json"
    before = (read(path), path.stat().st_ino)
    need(cli("apply", *apply, plan["plan_id"])["reason_code"] == "NO_OP", "replay")
    need(cli("plan", *target)["changes"] == 0 and before == (read(path), path.stat().st_ino), "changed")
    view = cli("status")
    need(view["nodes"][2]["panel"] == "REGISTERED", "unconfirmed")
    rows = Panel(state).request("servers")
    need(len(rows) == 2 and sum(r["name"] == worker_alias(state) for r in rows) == 1, "duplicate")
    print("PASS", done["reason_code"], "2 servers, immediate usable", view["nodes"][2]["usable"])
    for _ in range(24):
        server, = [r for r in Panel(state).request("servers") if r["name"] == worker_alias(state)]
        if server["is_reachable"] and server["is_usable"]:
            need(cli("status")["nodes"][2]["usable"], "status")
            print("PASS validation")
            break
        time.sleep(3)
    else:
        raise RuntimeError("worker pending")


def deploy(state, *, extra=False):
    """Separate synthetic owner workflow, no deploy rights on the registry token."""
    source = (HERE / "resource.py").read_text().split('php = r"""')[1].split('"""')[0]
    token = cmd("docker", "exec", "-i", "coolify", "php", data=source)
    api = Panel(state)
    api.headers["Authorization"] = "Bearer " + token

    def post(path, body):
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=30)
        try:
            conn.request("POST", "/api/v1/" + path, encode(body), api.headers)
            result = conn.getresponse()
            doc = decode(result.read())
            if result.status not in (200, 201, 202):
                print(path, result.status, list(doc.get("errors", {}))[:4], flush=True)
                raise RuntimeError("refused lab action")
            return doc
        finally:
            conn.close()

    name = "extra-demo" if extra else "worker-demo"
    alias = "future" if extra else worker_alias(state)
    worker, = [s for s in api.request("servers") if s["name"] == alias and s["is_usable"]]
    projects = [s for s in api.request("projects") if s["name"] == name]
    project = projects[0] if projects else post("projects", dict(name=name))
    apps = [s for s in api.request("applications") if s["name"] == name]
    app = apps[0] if apps else post("applications/dockerimage", dict(
        name=name, project_uuid=project["uuid"], environment_name="production", server_uuid=worker["uuid"],
        docker_registry_image_name="nginx", docker_registry_image_tag="alpine",
        ports_exposes="80", autogenerate_domain=False, instant_deploy=False))
    job = post("deploy", dict(uuid=app["uuid"], force=True))["deployments"][0]["deployment_uuid"]
    for _ in range(120):
        api.deadline = time.monotonic() + 15
        record = api.request("deployments/" + job)
        if record["status"] == "finished":
            print("PASS deploy complete")
            return
        if record["status"] in ("failed", "cancelled"):
            logs = str(record.get("logs", "")).lower()
            print([key for key in ("permission", "helper", "timeout", "ssh", "refused", "not found",
                                   "failed to pull", "unauthorized", "rate limit") if key in logs])
            break
        time.sleep(3)
    raise RuntimeError("deployment did not finish")


if __name__ == "__main__":
    os.umask(0o077)
    check_guest(sys.argv[1])
    action = sys.argv[2]
    state = canonical_state()
    if action == "setup":
        state.mkdir()
        setup(state, sys.stdin.read().strip())
    elif action in ("worker", "replacement"):
        if action == "worker":
            state.mkdir()
        profile = decode(sys.stdin.buffer.read())
        alias = "apps" if action == "worker" else "replacement"
        need(profile["name"] == alias and profile["role"] == "worker" and profile["cluster"] == "blue"
             and profile["ip"] == "192.168.247.1" and profile["port"] == 2222, "host profile")
        setup(state, profile["ssh_host_key"], port=2222, alias=alias, ttl=180)
        row = decode(read(state / "registry.json"))["nodes"][2]
        need(all(row[k] == v for k, v in profile.items()), "registration must match the prepared host")
    elif action == "drain":
        from v13_drain import drain
        drain(state, HERE)
    elif action == "absent":
        from v13_drain import absent
        absent(state, HERE)
    elif action == "archived":
        archived(state)
    elif action == "refresh":
        bootstrap(state)
    elif action == "test":
        test(state)
    elif action == "deploy":
        deploy(state)
    elif action == "shape":
        api = Panel(state)
        for route in ("teams/current", "servers", "security/keys"):
            result = api.request(route)
            sample = result[0] if isinstance(result, list) else result
            print(route, sorted(sample))
            if route == "servers":
                print("server detail", sorted(api.request("servers/" + sample["uuid"])))
                print("settings", sorted(sample["settings"]))
