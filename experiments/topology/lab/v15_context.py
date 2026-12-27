"""Check the standalone backup collector with a deliberately invalid shell context."""
import shlex
import subprocess
from v15_control import invoke, need, p


def run():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=p.ROOT, text=True).strip()
    script = r'''import json, os, sys, subprocess, tarfile, tempfile
from pathlib import Path
os.umask(0o077)
sys.path.insert(0, "/opt/solo-lab/tests")
from lab_guest import check_guest, need
check_guest(sys.argv[1])
root = Path("/root/solo-maintenance")
sys.path.insert(0, str(root))
from scripts.coolify_backup_collect import collect
names = ("coolify", "coolify-db", "coolify-proxy", "coolify-sentinel")
docker = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
before = subprocess.check_output([*docker, "inspect", "-f", "{{.Id}}", *names]).decode().splitlines()
with tempfile.TemporaryDirectory(dir="/run") as directory:
    dest = Path(directory)
    (dest / "config").mkdir()
    for name in ("config.yml", "hosts.yml"):
        (dest / "config" / name).write_text("fixture\n")
    os.environ.update(DOCKER_HOST="unix:///run/solo-unused.sock", DOCKER_CONTEXT="solo-unused",
                      GIT_DIR=str(dest / "unavailable"))
    need(subprocess.run(["/usr/bin/docker", "inspect", *names], capture_output=True).returncode != 0,
         "negative control")
    archive = collect(Path("/data/coolify"), dest, root, dest)
    with tarfile.open(archive) as tar:
        runtime = json.load(tar.extractfile("runtime.json"))
        manifest = json.load(tar.extractfile("manifest.json"))
        need([r["Id"] for r in runtime] == before and manifest["source_revision"] == sys.argv[2], "scope")
        need(tar.extractfile("control-plane/coolify-db.dump").read(5) == b"PGDMP", "dump")
need(not dest.exists(), "leftover")
print("PASS")
'''
    cmd = shlex.join(["sudo", "-n", "python3", "-IB", "-", p.token("prod"), revision])
    result = invoke(cmd, script.encode())
    need(result.stdout == b"PASS\n", "standalone collector")
    print("PASS mismatched context refused by plain Docker, backup includes the local containers and checkout")


if __name__ == "__main__":
    run()
