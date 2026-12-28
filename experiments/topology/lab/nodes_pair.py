"""Single panel + dedicated worker. The edge guest here is a NEW worker, no gateway installed."""
import subprocess
import sys

import pair as p

need = p.lab.require
BASE = "/opt/solo-lab/nodes"


def copy():
    files = subprocess.check_output(["git", "archive", "HEAD", "scripts", "bin/solo-vps"], cwd=p.ROOT)
    p.invoke("prod", f"sudo -n install -d -m700 {BASE} && sudo -n tar -xf - -C {BASE}", files)
    for name in ("nodes_guest.py", "resource.py"):
        p.invoke("prod", f"sudo -n tee {BASE}/{name} >/dev/null", (p.HERE / name).read_bytes())


def note():
    p.fixture("probe")
    need(p.invoke("prod", "sudo -n docker exec -i coolify php",
                  (p.HERE / "nodes_note.php").read_bytes()).stdout.endswith(b"PASS description preview, change and restore\n"),
         "native description")
    p.fixture("probe")
    print("PASS native form and restore with API disabled")


def outage():
    """Disposable host only. No real credentials, just detect a stray TCP connection."""
    p.fixture("probe")
    try:
        p.invoke("prod", """set -eu
sudo -n docker stop coolify >/dev/null
sudo -n /usr/bin/python3 -IB - <<'PY'
import socket
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, "/opt/solo-lab/nodes")
from scripts.coolify_nodes import Panel
from scripts.existing_common import Stop, save
with socket.socket() as listener, tempfile.TemporaryDirectory() as temp:
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 8000))
    listener.listen()
    listener.settimeout(0.5)
    state = Path(temp)
    save(state / "api-token", b"11|" + b"q"*32)
    try:
        Panel(state).request("version")
    except Stop as error:
        if str(error) != "PANEL_UNAVAILABLE":
            raise
    else:
        raise RuntimeError("stopped panel accepted")
    try:
        listener.accept()
    except TimeoutError:
        pass
    else:
        raise RuntimeError("unexpected host connection")
PY""")
    finally:
        p.invoke("prod", """set -eu
sudo -n docker start coolify >/dev/null
for i in $(seq 1 90); do
    if test "$(sudo -n docker inspect -f '{{.State.Health.Status}}' coolify)" = healthy; then exit 0; fi
    sleep 2
done
exit 1""")
    p.fixture("probe")
    print("PASS stopped panel, zero connections to substitute listener, original probe")


def strict():
    # Disposable pair only. Preserve the private .env and the installed image.
    p.fixture("probe")
    p.invoke("prod", """sudo -n bash -eu <<'END'
cd /data/coolify/source
test "$(docker inspect -f '{{.Config.Image}}' coolify | cut -d @ -f1)" = docker.io/coollabsio/coolify:4.7.13
test ! -e /opt/solo-lab/nodes/strict.yml
umask 077
echo 'services: {coolify: {environment: {SSH_HOST_KEY_CHECKING: enforce}}}' >/opt/solo-lab/nodes/strict.yml
docker compose --env-file .env -f docker-compose.yml -f docker-compose.prod.yml \
    -f docker-compose.solo-vps.yml -f /opt/solo-lab/nodes/strict.yml \
    up -d --no-deps --pull never --wait --wait-timeout 300 coolify
END""")
    p.fixture("probe")


def guest(action, data=b""):
    cmd = f"sudo -n /usr/bin/python3 -IBu {BASE}/nodes_guest.py {p.token('prod')} {action}"
    result = p.invoke("prod", cmd, data, check=False)
    print(result.stdout.decode()[:3400], flush=True)
    if result.returncode:
        (p.lab.owned(p.work("prod")) / "nodes.error").write_bytes(result.stderr)
        raise RuntimeError("guest test failed")


def setup():
    p.fixture("probe")
    pub = p.invoke("prod", f"""set -eu
sudo -n test ! -e {BASE}/worker
sudo -n ssh-keygen -q -t ed25519 -N '' -C lab-worker -f {BASE}/worker
sudo -n cat {BASE}/worker.pub""").stdout
    need(pub.startswith(b"ssh-ed25519 ") and len(pub.splitlines()) == 1, "fixture key")
    pin = p.invoke("edge", """set -eu
test "$(systemd-detect-virt)" = kvm || test "$(systemd-detect-virt)" = qemu
ip -4 -o addr show | grep -q '192.168.247.1/30 '
systemctl is-active --quiet docker
docker compose version >/dev/null
! grep -q lab-worker /root/.ssh/authorized_keys || exit 2
printf 'from="192.168.247.2" ' >> /root/.ssh/authorized_keys
cat >> /root/.ssh/authorized_keys
cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub""", pub, root=True).stdout
    need(pin.startswith(b"ssh-ed25519 ") and len(pin.splitlines()) == 1, "worker host key")
    guest("setup", pin)


def workload():
    p.fixture("probe")
    guest("deploy")
    p.invoke("edge", """set -eu
id=$(docker ps -q --filter ancestor=nginx:alpine)
test -n "$id"
test "$(echo "$id" | wc -l)" = 1
published=$(docker port "$id")
test -z "$published"
docker exec "$id" wget -qO- http://127.0.0.1 | grep -q 'Welcome to nginx'
panel=$(docker ps -q --filter name=^/coolify$)
test -z "$panel"
""", root=True)
    p.invoke("prod", 'set -e; web=$(sudo -n docker ps -q --filter ancestor=nginx:alpine); test -z "$web"')
    p.fixture("probe")
    print("PASS worker HTTP content, no published ports, primary probe")


def mismatch():
    # New, short-lived listener on the private guest NIC only. Leave admin SSH on 22.
    p.invoke("edge", """set -eu
umask 077
mkdir /run/nodes-mismatch
ssh-keygen -q -t ed25519 -N '' -f /run/nodes-mismatch/host
systemd-run --quiet --unit=nodes-mismatch --property=RuntimeMaxSec=90 /usr/sbin/sshd -D -e -f /dev/null \
    -p 2222 -h /run/nodes-mismatch/host -o ListenAddress=192.168.247.1 \
    -o PidFile=/run/nodes-mismatch/pid -o PasswordAuthentication=no -o PermitRootLogin=no \
    -o DisableForwarding=yes -o LogLevel=VERBOSE
""", root=True)
    try:
        out = p.invoke("prod", "sudo -n docker exec -i coolify php",
                       (p.HERE / "nodes_mismatch.php").read_bytes())
        need(out.stdout == b"PASS native mismatch\n", "wrong rejection")
        p.invoke("edge", """set -eu
events=$(journalctl -u nodes-mismatch --no-pager -o cat)
echo "$events" | grep -q 'Connection from 192.168.247.2 '
if echo "$events" | grep -Eq 'Accepted |Failed (password|publickey)|Starting session'; then exit 1; fi
""", root=True)
        print("PASS alternate listener contacted, native host-key refusal, no session")
    finally:
        p.invoke("edge", "systemctl stop nodes-mismatch", root=True)


if __name__ == "__main__":
    for task in sys.argv[1:]:
        if task in ("test", "shape", "refresh"):
            guest(task)
        else:
            {"copy": copy, "note": note, "outage": outage, "strict": strict, "setup": setup, "workload": workload, "mismatch": mismatch}[task]()
