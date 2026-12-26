"""Test the official cloudflared rule engine without network, credentials or a running tunnel."""
import json
from pathlib import Path
import subprocess
import tempfile

from routing import provider as model

IMAGE = "cloudflare/cloudflared@sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4"


def check():
    fixture = model.Fixture()
    with tempfile.TemporaryDirectory() as private:
        path = Path(private) / "rules.yml"
        command = ["docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
                   "--cap-drop=ALL", "--security-opt=no-new-privileges",
                   "--mount", f"type=bind,source={path},target=/rules.yml,readonly", IMAGE,
                   "tunnel", "--config", "/rules.yml", "ingress"]
        for moved in (False, True):
            if moved:
                fixture.switch(model.ZONE, model.MOVE, 1)
            fixture.verify(moved)
            for uid in (model.EDGE, model.PROD):
                config = fixture.get(model.TUNNEL_URL + uid + "/configurations")["result"]["config"]
                path.write_text(json.dumps(config))
                path.chmod(0o644)  # synthetic config in a private directory, read by container uid
                subprocess.run(command + ["validate"], capture_output=True, timeout=30, check=True)
                for name in (model.VIA, model.MOVE, model.PANEL, model.HOOK, model.DIRECT, "other.p3.test"):
                    url = f"https://{name}/events"
                    result = subprocess.run(command + ["rule", url], capture_output=True,
                                            timeout=30, check=True, text=True)
                    ingress = name == model.VIA or (name == model.MOVE and not moved)
                    prod = name in (model.PANEL, model.HOOK) or (name == model.MOVE and moved)
                    expected = "http_status:404"
                    if uid == model.EDGE and ingress:
                        expected = "https://127.0.0.1:443"
                    if uid == model.PROD and prod:
                        expected = "https://127.0.0.1:9446"
                    if "service: " + expected not in {s.strip() for s in result.stdout.splitlines()}:
                        raise ValueError("unexpected tunnel rule")
    print("PASS cloudflared offline: 4 configs, 24 route selections")


if __name__ == "__main__":
    check()
