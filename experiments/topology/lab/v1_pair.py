"""Bridge disposable QMP-verified guests to the published controller CLI."""
import hashlib
import shlex
import json
import sys

import pair as p

LAB = p.HOME
PROFILE = LAB / "profile.json"
HOSTS = {"prod": "10.66.7.2", "edge": "10.66.7.1"}


def run(role, script, data=b""):
    return p.invoke(role, "sudo -n /bin/bash -euc " + shlex.quote(
        "umask 077\n" + script), data=data).stdout


def credentials(role, schema=1):
    folder = p.lab.owned(p.work(role))
    extra = {}
    if schema == 2:
        identity = run(role, '. /etc/os-release; printf "%s-%s-%s" "$ID" "$VERSION_ID" "$(dpkg --print-architecture)"')
        extra["system"] = identity.decode("ascii")
    return dict(host="127.0.0.1", port=p.port(role), admin="ops", key=str(folder / "admin"), **extra,
                host_key=next(line.split()[2] for line in (folder / "pins").read_text().splitlines()
                              if not line.startswith("#") and line.split()[1] == "ssh-ed25519"), address=HOSTS[role],
                probe_port=p.port(role, True))


def prepare(schema=1):
    # Each VM generates and keeps its own WireGuard private key.
    assert not PROFILE.exists()
    public = {}
    for role in p.NODES:
        p.pin(role)
        p.login(role)
        run(role, """
export DEBIAN_FRONTEND=noninteractive
apt-get install -y --no-install-recommends wireguard-tools nftables
install -d -m 700 /etc/wireguard
if [ ! -f /etc/wireguard/v1.key ]; then wg genkey > /etc/wireguard/v1.key; fi
install -d -m 755 /etc/solo-vps
""")
        public[role] = run(role, "wg pubkey </etc/wireguard/v1.key").decode().strip()
    for role, peer, last in (("prod", "edge", 1), ("edge", "prod", 2)):
        run(role, f"""
test ! -e /etc/wireguard/wgsolo.conf
cat >/etc/wireguard/wgsolo.conf <<END
[Interface]
PrivateKey = $(cat /etc/wireguard/v1.key)
Address = {HOSTS[role]}/32
ListenPort = 51820
[Peer]
PublicKey = {public[peer]}
AllowedIPs = {HOSTS[peer]}/32
Endpoint = 192.168.247.{last}:51820
PersistentKeepalive = 20
END
device=$(ip -j route get 192.168.247.{last} | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["dev"])')
[[ "$device" =~ ^[a-zA-Z0-9._-]+$ ]]
ufw allow in on "$device" from 192.168.247.{last} to any port 51820 proto udp
systemctl enable --now wg-quick@wgsolo
""")
    print("PASS separate WireGuard keys and private addresses")
    ca = run("prod", "cat /opt/solo-lab/ca.crt")
    run("edge", "cat >/etc/solo-vps/origin-ca.pem", ca)
    # Separate server identities. Neither the origin key nor the edge key leaves its guest.
    run("edge", """
cd /etc/solo-vps
test ! -f ingress.pem
openssl req -x509 -newkey rsa:2048 -nodes -days 3 -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -subj '/CN=Disposable Ingress Authority' -keyout issuer.key -out client-ca.crt
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=app.solo.test' -keyout server.key -out server.csr
printf '%s\\n' subjectAltName=DNS:app.solo.test extendedKeyUsage=serverAuth > names
openssl x509 -req -in server.csr -CA client-ca.crt -CAkey issuer.key -CAcreateserial -days 2 -extfile names -out server.crt
cat server.crt server.key >ingress.pem
rm issuer.key server.key
curl --noproxy '*' --fail --silent --max-time 10 --resolve app.solo.test:443:10.66.7.2 --cacert origin-ca.pem https://app.solo.test/canary >/dev/null
""")
    root = LAB / "ingress-ca.pem"
    root.write_bytes(run("edge", "cat /etc/solo-vps/client-ca.crt"))
    (LAB / "prod-ca.pem").write_bytes(ca)
    marker = run("prod", "cat /opt/solo-lab/uploads/canary")
    profile = dict(schema=schema, policy="DEDICATED_ORIGIN_SSH_PANEL_EXTERNAL_RENEWAL",
                   domain="app.solo.test", panel="panel.solo.test", path="/canary",
                   marker=hashlib.sha256(marker).hexdigest(), interface="wgsolo",
                   ca=str(root), origin_ca=str(LAB / "prod-ca.pem"), prod=credentials("prod", schema),
                   ingress=credentials("edge", schema))
    with PROFILE.open("x") as output:
        json.dump(profile, output)
    print("PASS private HTTPS marker and independent issuer")


if __name__ == "__main__":
    p.lab.require(sys.argv[1:] in ([], ["--platforms"]), "unknown profile")
    prepare(2 if sys.argv[1:] else 1)
