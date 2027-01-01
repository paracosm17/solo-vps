"""Second private transport. No keys shared between guests."""
import json
import pair as p
from v1_pair import credentials, HOSTS, LAB, PROFILE, run


def configure():
    p.NODES += ("probe",)
    profile = json.loads(PROFILE.read_bytes())
    p.lab.require("standby" not in profile, "already configured")
    HOSTS.update(prod="10.66.8.2", probe="10.66.8.1")
    public = {}
    for node in ("probe", "prod"):
        if node == "probe":
            p.pin(node)
        else:
            p.lab.require(credentials("prod")["host_key"] == profile["prod"]["host_key"], "changed pin")
        p.login(node)
        public[node] = run(node, """
cd /etc/wireguard
test ! -e wgspare.conf
if test ! -f reserve.key; then wg genkey >reserve.key; fi
wg pubkey <reserve.key
""").decode().strip()
    for node, peer, num in (("prod", "probe", 1), ("probe", "prod", 2)):
        run(node, f"""
cd /etc/wireguard
device=$(ip -br link | awk '/52:54:00:57:21:0{num}/ {{ print $1 }}')
test -n "$device"
printf '%s\\n' 'network:' '  version: 2' '  ethernets:' "    $device:"   '      addresses: [192.168.249.{num}/30]' >/etc/netplan/98-reserve.yaml
ip addr add 192.168.249.{num}/30 dev "$device"
ip link set "$device" up
cat >wgspare.conf <<END
[Interface]
PrivateKey = $(cat reserve.key)
Address = {HOSTS[node]}/32
ListenPort = 51821
[Peer]
PublicKey = {public[peer]}
AllowedIPs = {HOSTS[peer]}/32
Endpoint = 192.168.249.{3-num}:51821
PersistentKeepalive = 20
END
ufw allow in on "$device" from 192.168.249.{3-num} to any port 51821 proto udp
systemctl enable --now wg-quick@wgspare
""")
    run("probe", "cat >/etc/solo-vps/origin-ca.pem", (LAB / "prod-ca.pem").read_bytes())
    ca = run("probe", """
cd /etc/solo-vps
test ! -e ingress.pem
openssl req -x509 -newkey rsa:2048 -nodes -days 3 -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -subj '/CN=Temporary Spare Authority' -keyout issuer.key -out spare-ca.crt
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=app.solo.test' -keyout server.key -out server.csr
printf '%s\\n' subjectAltName=DNS:app.solo.test extendedKeyUsage=serverAuth > names
openssl x509 -req -in server.csr -CA spare-ca.crt -CAkey issuer.key -CAcreateserial -days 2 \
  -extfile names -out server.crt
cat server.crt server.key >ingress.pem
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=app.solo.test' -keyout second.key -out second.csr
openssl x509 -req -in second.csr -CA spare-ca.crt -CAkey issuer.key -days 2 -extfile names -out second.crt
cat second.crt second.key >second.pem
rm issuer.key server.key second.key
cat spare-ca.crt
""")
    dest = LAB / "spare-ca.pem"
    dest.write_bytes(ca)
    profile.update(standby=dict(ingress=credentials("probe", profile["schema"]), interface="wgspare",
                                origin=HOSTS["prod"], ca=str(dest), peer=public["probe"]))
    PROFILE.write_text(json.dumps(profile))
    run("probe", """curl -qfsS --retry 4 --retry-all-errors --max-time 7 --noproxy '*' \
--resolve app.solo.test:443:10.66.8.2 --cacert /etc/solo-vps/origin-ca.pem https://app.solo.test/canary""")
    print("PASS second dedicated WireGuard transport and independent spare TLS")


if __name__ == "__main__":
    configure()
