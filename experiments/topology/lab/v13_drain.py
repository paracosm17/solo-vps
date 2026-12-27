"""Lab-only native deletion of the synthetic app, lab server record and its test key."""
import http.client
import subprocess
import time

from lab_guest import cmd, need
from scripts.coolify_nodes import Panel
from scripts.existing_common import decode, read


def drain(state, here):
    source = (here / "resource.py").read_text().split('php = r"""')[1].split('"""')[0]
    source = source.replace("['read','write','deploy']", "['read','delete']")
    token = cmd("docker", "exec", "-i", "coolify", "php", data=source)
    api = Panel(state)
    api.headers["Authorization"] = "Bearer " + token

    def remove(resource, uuid):
        need(resource in ("applications", "servers", "security/keys") and uuid.isalnum(), "target")
        query = "?delete_from_provider=false&remove_ssh_key=false&remove_resources_from_server=false" if resource == "servers" else ""
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=60)
        try:
            conn.request("DELETE", "/api/v1/" + resource + "/" + uuid + query, headers=api.headers)
            response = conn.getresponse()
            print("DELETE synthetic", resource, response.status, flush=True)
            need(response.status in (200, 202, 204), "deletion not confirmed")
            response.read()
        finally:
            conn.close()
        for _ in range(50):
            api.deadline = time.monotonic() + 15
            if not any(item["uuid"] == uuid for item in api.request(resource)):
                return
            time.sleep(2)
        raise RuntimeError("still present")

    record = decode(read(state / "registrations.json"))["apps"]
    spec = decode(read(state / "registry.json"))["nodes"][2]
    need(spec["name"] == "apps" and spec["port"] == 2222 and spec["ip"] == "192.168.247.1", "fixture")
    managed = [r for r in api.request("servers") if r["uuid"] == record["uuid"]]
    if managed:
        host, = managed
        need(host["name"] == "apps" and host["ip"] == spec["ip"] and host["uuid"] != decode(read(state / "registry.json"))["controller_uuid"], "wrong guest")
        for item in api.request("applications"):
            if item["name"] == "worker-demo":
                detail = api.request("applications/" + item["uuid"])
                need(detail["docker_registry_image_name"] == "nginx" and
                     detail["docker_registry_image_tag"] == "alpine", "fixture app")
                remove("applications", item["uuid"])
        remove("servers", host["uuid"])
    if any(item["uuid"] == spec["private_key_uuid"] for item in api.request("security/keys")):
        key, = [k for k in api.request("security/keys") if k["uuid"] == spec["private_key_uuid"]]
        need(key["name"] == "lab-worker-apps", "wrong key")
        remove("security/keys", key["uuid"])
    local, = api.request("servers")
    need(local["ip"] == "host.docker.internal", "server inventory")
    print("PASS removal confirmed, primary remains")


def absent(state, here):
    def cli(action, *args):
        result = subprocess.run([here / "bin/solo-vps", "nodes", action, "--node", "apps",
                                 "--state", state, *args], capture_output=True, timeout=90)
        body = decode(result.stdout)
        print(action, body["reason_code"], flush=True)
        need(result.returncode == 0, "absence")
        return body
    plan = cli("absence-plan")
    need(plan["previously_registered"], "prior receipt")
    cli("resolve-absent", "--confirmed-absent", "--exclusive", "--approve-plan", plan["plan_id"])
    need(not decode(read(state / "registrations.json")) and len(list(state.glob("absent-*.json"))) == 1,
         "archive")
    print("PASS enrollment receipt archived")
