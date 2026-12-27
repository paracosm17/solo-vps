"""Create two private resources using the disposable owner's native Coolify API."""
import base64
import http.client
import json
from pathlib import Path
import sys

sys.path.insert(0, "/opt/solo-lab/nodes")
from nodes_guest import HERE, check_guest, cmd, need


def run():
    check_guest(sys.argv[1])
    side, slot = sys.argv[2:4]
    need(side in ("prod", "edge") and slot.isalpha() and slot.islower(), "test resource")
    source = (HERE / "resource.py").read_text().split('php = r"""')[1].split('"""')[0]
    token = cmd("docker", "exec", "-i", "coolify", "php", data=source)

    def api(method, path, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=45)
        try:
            conn.request(method, "/api/v1/" + path, None if data is None else json.dumps(data), {
                "Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json",
            })
            response = conn.getresponse()
            body = json.loads(response.read())
            if response.status not in (200, 201, 202):
                print(path.split("/")[0], response.status, list(body.get("errors", {}))[:5])
                raise RuntimeError("isolated panel refused")
            return body
        finally:
            conn.close()

    name = "portable-move"
    servers = api("GET", "servers")
    standalone = len(sys.argv) == 5 and sys.argv[4] == "standalone"
    need(len(servers) == (1 if standalone else 2), "unexpected panel inventory")
    selected, = [row for row in servers if (row["ip"] == "host.docker.internal") == (side == "prod")]
    need(selected["is_usable"], "server unavailable")
    existing = [r for r in api("GET", "projects") if r["name"] == name]
    project = existing[0] if existing else api("POST", "projects", {"name": name})
    name = "move-" + side + "-" + slot
    resources = [r for r in api("GET", "services") if r["name"] == name]
    if not resources:
        raw = Path("/opt/solo-lab/portable/templates/portable/compose.yaml").read_text()
        raw = raw.replace("registry.example.org/team/portable-app:1", 'solo-portable-demo:v14')
        raw = raw.replace("/app/server.py", "/demo.py").replace("/blog/", "/" + slot + "/")
        raw = raw.replace('    image: "solo-portable-demo:v14"', '    image: "solo-portable-demo:v14"\n    pull_policy: never')
        api("POST", "services", dict(project_uuid=project["uuid"], server_uuid=selected["uuid"],
                                     environment_name="production", name=name, instant_deploy=True,
                                     docker_compose_raw=base64.b64encode(raw.encode()).decode()))
        resources = [r for r in api("GET", "services") if r["name"] == name]
    row, = resources
    if len(sys.argv) == 5 and sys.argv[4] in ("restart", "stop"):
        api("POST", "services/" + row["uuid"] + "/" + sys.argv[4], {})
    print(json.dumps({"service": row["uuid"], "slot": slot}))


if __name__ == "__main__":
    run()
