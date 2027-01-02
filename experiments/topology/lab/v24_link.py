"""Private, disposable reverse SSH exercise. No host publications or Docker mounts."""
import json
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v23_link import cmd, sh, need
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.mcp_host import AUTHENTICATE


def test(image):
    prefix = "solo-ssh-" + secrets.token_hex(6)
    networks, nodes = [], []
    try:
        for role in ("control", "origin"):
            networks.append(cmd("network", "create", "--internal", prefix + "-" + role).stdout.decode().strip())
        for role in ("gateway", "worker", "panel", "wrong"):
            flags = ("--cap-add", "NET_ADMIN") if role == "gateway" else ()
            cid = cmd("run", "-d", "--rm", "--network", networks[int(role == "worker")],
                      "--label", "net.smisla.solo-qa="+prefix, "--pull=never", *flags,
                      image, "sleep", "240").stdout.decode().strip()
            nodes.append(cid)
            sh(cid, "mkdir -m 700 /link")
        gate, worker, panel, wrong = nodes
        cmd("network", "connect", "--alias", "gateway.solo.test", networks[1], gate)

        def ip(host):
            meta, = json.loads(cmd("inspect", host).stdout)
            return meta["NetworkSettings"]["Networks"][prefix + "-control"]["IPAddress"]

        for host in (gate, worker):
            cmd("cp", str(Path(__file__).resolve().parents[3] / "scripts/nat_link.py"), host+":/link/tool.py")
            sh(host, "ssh-keygen -q -N '' -t ed25519 -f /link/host")
        sh(worker, "ssh-keygen -q -N '' -t ed25519 -f /link/identity")
        sh(panel, "ssh-keygen -q -N '' -t ed25519 -f /link/auth")
        def key(host, path="host"):
            return sh(host, f"cut -d' ' -f1-2 /link/{path}.pub").stdout

        profile = dict(gateway="gateway.solo.test", login="solo-peer-demo", ssh_port=2255, listen=27021,
                       target=22, bind=ip(gate), panel_ip=ip(panel), interface="eth0")
        for host in (gate, worker):
            for file, data in {"link.json": json.dumps(profile).encode(), "known_hosts": b"solo-entry "+key(gate),
                               "worker.pub": key(worker), "client.pub": key(worker, "identity")}.items():
                sh(host, "cat >/link/"+file, data=data)
        cli = "python3 -IB /link/tool.py "
        args = " /link --expect " + json.loads(sh(gate, cli+"plan /link").stdout)["plan"]
        sh(gate, "printf 'Port 2255\\nHostKey /link/host\\nPidFile /link/daemon\\n' >/link/config; "
           +cli+"policy"+args+" >>/link/config; "+cli+"key"+args+" >/etc/ssh/solo-peer-demo.pub; "
           +cli+"firewall"+args+" >/link/acl; nft -f /link/acl; "
           "/usr/sbin/sshd -t -f /link/config; /usr/sbin/sshd -f /link/config -E /link/log")
        verify = "cd /link; python3 -B -c 'import tool,json; tool.verify_firewall(json.load(open(\"link.json\")))'"
        sh(gate, verify)
        sh(gate, "useradd -M -s /usr/sbin/nologin solo-relay; chmod 711 /link; "
           "chmod 644 /link/tool.py /link/*.pub /link/link.json /link/known_hosts; "
           "runuser -u solo-relay -- "+cli+"relay"+args+" >/link/relay 2>&1 & echo $! >/link/relay-pid")
        sh(worker, "cat >/link/auth; printf 'ListenAddress 127.0.0.1\\nHostKey /link/host\\n"
           "PermitRootLogin prohibit-password\\nPasswordAuthentication no\\nAuthorizedKeysFile /link/auth\\n"
           "PidFile /link/daemon\\n' >/link/config; /usr/sbin/sshd -f /link/config -E /link/log", data=key(panel,"auth"))
        sh(panel, "cat >/link/known", data=b"solo-worker "+key(worker))
        ssh = ("ssh -F /dev/null -T -o BatchMode=yes -o HostKeyAlias=solo-worker -o StrictHostKeyChecking=yes "
               "-o ConnectTimeout=2 -o UserKnownHostsFile=/link/known -i /link/auth -p 27021 root@"+ip(gate)+" true")
        def start():
            sh(worker, cli+"run"+args+" >/link/out 2>&1 & echo $! >/link/pid")
            for _ in range(20):
                time.sleep(.2)
                if sh(panel, ssh, check=False).returncode == 0:
                    return
            raise RuntimeError("no pinned session")
        def stop():
            sh(worker, "kill $(cat /link/pid)")
            for _ in range(20):
                time.sleep(.15)
                if not sh(gate, "ss -H -ltn 'src 127.0.0.1 and sport = :27021'").stdout:
                    return
            raise RuntimeError("listener still active")
        start()
        sh(panel, "mkdir -p /var/www/html/storage/app/ssh/keys; "
                  "cp /link/auth /var/www/html/storage/app/ssh/keys/ssh_key@demo")
        for host in (worker, gate):
            result = cmd("exec", panel, "sh", "-ec", AUTHENTICATE, "probe", key(host).decode().strip(),
                         "demo", "27021", "root", ip(gate), check=False)
            need((result.returncode == 0) == (host == worker))
        sh(wrong, "python3 -c \"import socket; s=socket.socket(); s.settimeout(1); "
           f"assert s.connect_ex(('{ip(gate)}',27021)) != 0\"")
        sh(panel, "cat >/link/bad", data=b"solo-worker "+key(gate))
        need(b"Host key verification failed" in sh(panel, ssh.replace("/link/known","/link/bad"),check=False).stderr)
        stop()
        need(sh(panel, ssh, check=False).returncode != 0)
        start()
        sh(gate, "nft delete table inet solo_peer_demo")
        need(sh(gate, verify, check=False).returncode != 0)
        sh(wrong, "python3 -c \"import socket; s=socket.create_connection(('"+ip(gate)+"',27021),2); "
                  "assert not s.recv(64)\"")
        sh(gate, "nft -f /link/acl")
        sh(gate, verify)
        stop()
        # Model a second INPUT chain with default deny for the exact listener.
        # An accept in the earlier chain must never bypass this one.
        start()
        sh(gate, "nft 'add table inet downstream'; "
           "nft 'add chain inet downstream input { type filter hook input priority 0; policy accept; }'; "
           "nft add rule inet downstream input ip daddr "+ip(gate)+" tcp dport 27021 drop")
        need(sh(panel, ssh, check=False).returncode != 0)
        sh(gate, "nft insert rule inet downstream input iifname eth0 ip saddr "+ip(panel)+
           " ip daddr "+ip(gate)+" tcp dport 27021 accept")
        need(sh(panel, ssh, check=False).returncode == 0)
        stop()
        sh(gate, "mv /etc/ssh/solo-peer-demo.pub /link/revoked")
        need(sh(worker, cli+"run"+args, check=False, timeout=6).returncode != 0)
        sh(gate, "nft delete table inet solo_peer_demo")
        need(sh(gate, verify, check=False).returncode != 0)
        print("PASS pinned SSH, private ACL, wrong-source and wrong-host denial, disconnect, reconnect, revoke")
    finally:
        for cid in nodes:
            cmd("rm", "-f", cid, check=False)
        for network in networks:
            cmd("network", "rm", network)


if __name__ == "__main__":
    test(sys.argv[1])
