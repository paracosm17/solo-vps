"""Two disposable, unexposed network namespaces and a third observer. No host SSH."""
import json
from pathlib import Path
import secrets
import subprocess as sp
import sys
import time


def cmd(*args, check=True, data=None, timeout=15):
    p = sp.run(["docker", *args], input=data, capture_output=True, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f"{args[0]} failed: {p.stderr[-570:]!r}")
    return p


def sh(node, script, **kw):
    return cmd("exec", "-i", node, "sh", "-ec", script, **kw)


def need(ok):
    if not ok:
        raise RuntimeError("unexpected link outcome")


def test(image):
    name = "solo-link-" + secrets.token_hex(6)
    network = cmd("network", "create", "--internal", name).stdout.decode().strip()
    owned = []
    cli = "python3 -IB /tmp/nat_link.py "
    try:
        for host in ("gateway", "origin", "other"):
            owned.append(cmd("run", "-d", "--rm", "--network", network, "--network-alias",
                             host + ".solo.test", "--label", "net.smisla.solo-qa=" + name,
                             "--pull=never", image, "sleep", "300").stdout.decode().strip())
            cmd("cp", str(Path(__file__).resolve().parents[3] / "scripts/nat_link.py"),
                owned[-1] + ":/tmp/nat_link.py")
            sh(owned[-1], "mkdir -m 700 /link")
        gate, node, other = owned
        sh(gate, "ssh-keygen -q -t ed25519 -N '' -f /link/host")
        sh(node, "cd /link; ssh-keygen -q -t ed25519 -N '' -f identity; "
           "openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes "
           "-keyout key -out service.pem -days 1 -subj /CN=service.solo.test "
           "-addext subjectAltName=DNS:service.solo.test")
        profile = json.dumps(dict(gateway="gateway.solo.test", ssh_port=2255, login="solo-link-demo",
                                  listen=12003, target=12004, tls_name="service.solo.test")).encode()
        host = sh(gate, "cut -d' ' -f1-2 /link/host.pub").stdout
        for where in (gate, node):
            for file, data in {"link.json": profile, "known_hosts": b"solo-entry "+host,
                               "service.pem": sh(node, "cat /link/service.pem").stdout,
                               "client.pub": sh(node, "cat /link/identity.pub").stdout}.items():
                sh(where, f"cat >/link/{file}", data=data)
        pin = json.loads(sh(gate, cli+"plan /link").stdout)["plan"]
        opts = " /link --expect " + pin
        # A global helper would still authorize the revoked key unless overridden.
        sh(gate, "cp /link/client.pub /link/global.pub; "
           "printf 'Port 2255\\nHostKey /link/host\\nPidFile /link/daemon\\n"
           "AuthorizedKeysCommand /bin/cat /link/global.pub\\nAuthorizedKeysCommandUser root\\n"
           "TrustedUserCAKeys /link/global.pub\\n' > /link/config\n" +
           cli+"policy"+opts+" >>/link/config\n"+cli+"key"+opts+" >/etc/ssh/solo-link-demo.pub\n"
           "/usr/sbin/sshd -t -f /link/config; "
           "/usr/sbin/sshd -T -f /link/config -C user=solo-link-demo,host=origin.solo.test,addr=192.0.2.1 >/link/effective; "
           "grep -qx 'authorizedkeyscommand none' /link/effective; "
           "grep -qx 'trustedusercakeys none' /link/effective; "
           "grep -qx 'pubkeyacceptedalgorithms ssh-ed25519' /link/effective; "
           "/usr/sbin/sshd -f /link/config -E /link/log")
        sh(node, "openssl s_server -accept 127.0.0.1:12004 -cert /link/service.pem "
           "-key /link/key -www -tls1_3 >/dev/null 2>&1 & echo $! >/link/tls")
        def status():
            return json.loads(sh(gate, cli+"check"+opts, check=False).stdout)["reason_code"]

        def launch():
            sh(node, cli+"run"+opts+" >/link/log 2>&1 & echo $! >/link/pid")
            for _ in range(20):
                if status() == "TLS_VERIFIED":
                    return
                time.sleep(.25)
            raise RuntimeError("handshake failed")

        def stop():
            sh(node, "kill $(cat /link/pid)")
            for _ in range(25):
                if status() == "CHECK_LINK":
                    return
                time.sleep(.2)
            raise RuntimeError("listener still present")

        need(status() == "CHECK_LINK")
        launch()
        base = ("ssh -F /dev/null -oBatchMode=yes -oConnectTimeout=3 -oExitOnForwardFailure=yes "
                "-oHostKeyAlias=solo-entry -oStrictHostKeyChecking=yes -oUserKnownHostsFile=/link/known_hosts "
                "-i /link/identity -p 2255 ")
        for option in ("", "-R 127.0.0.1:12006:127.0.0.1:12004 ", "-W 127.0.0.1:2255 "):
            end = "" if option.startswith("-W") else " true"
            response = sh(node, base+option+"solo-link-demo@gateway.solo.test"+end, check=False)
            need(response.returncode != 0)
            if option.startswith("-R"):
                need(b"forwarding failed" in response.stderr)
        sh(other, """python3 - <<'PY'
import socket
for host,port in [('gateway.solo.test',12003),('origin.solo.test',12004)]:
    with socket.socket() as s:
        s.settimeout(2)
        assert s.connect_ex((host,port)) != 0
PY""")
        need(sh(node, cli+"run /link --expect "+("0"*64), check=False).returncode == 2)
        sh(node, "ssh-keygen -q -t ed25519 -N '' -f /link/wrong; "
           "echo solo-entry $(cut -d' ' -f1-2 /link/wrong.pub) >/link/wrong_hosts")
        bad = base.replace("/link/known_hosts", "/link/wrong_hosts")
        need(b"Host key verification failed" in sh(node, bad+"solo-link-demo@gateway.solo.test true",
                                                  check=False).stderr)
        need(b"Permission denied" in sh(node, base.replace("/link/identity","/link/wrong")+
                                         "solo-link-demo@gateway.solo.test true", check=False).stderr)
        need(status() == "TLS_VERIFIED")
        stop()
        launch()
        sh(node, "kill $(cat /link/tls); openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=wrong -out /link/bad.pem -keyout /link/bad.key 2>/dev/null; sleep .4; openssl s_server -accept 127.0.0.1:12004 "
           "-cert /link/bad.pem -key /link/bad.key "
           "-www >/dev/null 2>&1 &")
        time.sleep(.5)
        need(status() == "TLS_MISMATCH")
        stop()
        sh(gate, "mv /etc/ssh/solo-link-demo.pub /link/revoked")
        need(b"Permission denied" in sh(node, base+"solo-link-demo@gateway.solo.test true",
                                         check=False).stderr)
        need(status() == "CHECK_LINK")
        print("PASS private TLS, ports, session, pins, interruption, reconnect and revoke")
    finally:
        for cid in owned:
            cmd("rm", "-f", cid, check=False)
        cmd("network", "rm", network)


if __name__ == "__main__":
    test(sys.argv[1])
