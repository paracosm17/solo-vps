"""Shared, closed schema for the two-node HTTPS profile."""
import base64
import hashlib
import ipaddress
import json
import re

POLICY = "DEDICATED_ORIGIN_SSH_PANEL_EXTERNAL_RENEWAL"
ISOLATED = "PRIVATE_REPLACEMENT_ONLY"
PROTECTED = {80, 443, 6001, 6002, 8000}
ROLES = ("prod", "ingress")
NOBLE = "ubuntu-24.04-amd64"
HAPROXY_SERIES = {NOBLE: "2.8", "ubuntu-26.04-amd64": "3.2", "debian-13-amd64": "3.0"}
STEPS = ("reserve_prod", "reserve_ingress", "prepare_ingress", "activate_ingress",
         "protect_prod", "check_route", "commit_ingress", "commit_prod")
HEX = re.compile("[0-9a-f]{64}")
WG = re.compile("[A-Za-z0-9+/]{43}=")


class Blocked(ValueError):
    pass


def need(condition, reason="PROFILE_INVALID"):
    if not condition:
        raise Blocked(reason)


def unique(items):
    data = dict(items)
    need(len(items) == len(data))
    return data


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fqdn(name):
    labels = name.split(".")
    return (1 < len(labels) and len(name) <= 253 and re.fullmatch("[a-z]{2,63}", labels[-1])
            and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels))


def ipv4(value, private=False):
    address = ipaddress.IPv4Address(value)
    need(str(address) == value and not (address.is_unspecified or address.is_multicast or
         address.is_reserved or address.is_link_local))
    if private:
        need(any(address in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def system(data, role):
    node = data[role]
    if data["schema"] == 1:
        need("system" not in node)
        return NOBLE
    expected = node.get("system")
    need(data["schema"] == 2 and isinstance(expected, str) and expected in HAPROXY_SERIES)
    return expected


def validate(data, *, isolated=False):
    need(type(data) is dict and set(data) - {"standby"} == {"schema", "domain", "panel", "path", "marker",
         "interface", "prod", "ingress", "ca", "origin_ca", "policy"})
    need(data["policy"] == (ISOLATED if isolated else POLICY), "SCOPE_REQUIRED")
    need(type(data["schema"]) is int and data["schema"] in (1, 2))
    need(fqdn(data["domain"]) and fqdn(data["panel"]) and data["domain"] != data["panel"])
    need(re.fullmatch("/[a-zA-Z0-9_/-]{0,180}", data["path"]) and not data["path"].startswith("//"))
    need(HEX.fullmatch(data["marker"]) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,14}", data["interface"]))
    for role in ROLES:
        node = data[role]
        fields = {"host", "port", "admin", "key", "host_key", "address", "probe_port"}
        if data["schema"] == 2:
            fields.add("system")
        need(type(node) is dict and set(node) == fields)
        system(data, role)
        ipv4(node["host"])
        ipv4(node["address"], private=True)
        need(re.fullmatch("[a-z_][a-z0-9_-]{0,30}", node["admin"]) and node["admin"] != "root")
        for port in [node["port"], node["probe_port"]]:
            need(type(port) is int and 0 < port <= 65535)
        need(node["port"] != node["probe_port"] and node["port"] not in PROTECTED, "ACCESS_PORT")
        need(ipaddress.ip_address(node["host"]).is_loopback or node["probe_port"] == 443)
        key = base64.b64decode(node["host_key"], validate=True)
        need(len(key) == 51 and key.startswith(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"))
    for field in ("address", "host_key"):
        need(data["prod"][field] != data["ingress"][field])
    for key in ("port", "probe_port"):
        need(any(data["prod"][k] != data["ingress"][k] for k in ("host", key)))
    if "standby" in data:
        spare = data["standby"]
        need(not isolated and type(spare) is dict and set(spare) ==
             {"ingress", "interface", "origin", "peer", "ca"})
        need(WG.fullmatch(spare["peer"]) and spare["interface"] != data["interface"])
        isolated_profile(data)
        need(len({data["prod"]["address"], data["ingress"]["address"],
                  spare["origin"], spare["ingress"]["address"]}) == 4)
        need(data["ingress"]["host_key"] != spare["ingress"]["host_key"])
        for field in ("port", "probe_port"):
            need(any(data["ingress"][k] != spare["ingress"][k] for k in ("host", field)))
    return data


def isolated_profile(profile):
    spare = profile["standby"]
    base = {k: v for k, v in profile.items() if k != "standby"}
    base.update(policy=ISOLATED, ingress=spare["ingress"], ca=spare["ca"], interface=spare["interface"],
                prod=dict(profile["prod"], address=spare["origin"]))
    return validate(base, isolated=True)


PRIVATE_SOCKET = "/run/solo-vps-private/https.sock"


def haproxy(data):
    host = data["domain"]
    origin = data["prod"]["address"]
    listener = (PRIVATE_SOCKET + " mode 0600 user " + data["ingress"]["admin"]
                if data["policy"] == ISOLATED else "0.0.0.0:443")
    return f"""global
    user haproxy
    group haproxy
    ssl-default-bind-options ssl-min-ver TLSv1.2
defaults
    mode http
    timeout connect 5s
    timeout client 45s
    timeout server 45s
    timeout http-request 10s
    timeout tunnel 1h
frontend solo_https
    bind {listener} ssl crt /etc/solo-vps/ingress.pem strict-sni alpn http/1.1
    http-request deny deny_status 403 unless {{ ssl_fc_sni -i {host} }}
    http-request deny deny_status 403 unless {{ req.hdr_cnt(host) eq 1 }}
    http-request deny deny_status 403 unless {{ req.hdr(host) -i {host} {host}:443 }}
    http-request deny deny_status 403 unless {{ url_beg / }}
    http-request deny deny_status 403 if {{ method CONNECT TRACE }}
    http-request del-header Forwarded
    http-request del-header ^X-Forwarded-.* -m reg
    http-request del-header X-Real-IP
    http-request del-header CF-Connecting-IP
    http-request set-header Host {host}
    http-request set-header X-Forwarded-Proto https
    http-request set-header X-Forwarded-Host {host}
    http-request set-header X-Forwarded-Port 443
    http-request set-header X-Forwarded-For %[src]
    default_backend solo_private
backend solo_private
    server origin {origin}:443 ssl verify required ca-file /etc/solo-vps/origin-ca.pem sni str({host}) verifyhost {host} alpn http/1.1
""".encode()


def firewall(data):
    ingress, prod = data["ingress"]["address"], data["prod"]["address"]
    extra = ""
    if "standby" in data:
        reserve = data["standby"]
        extra = (f'  iifname "{reserve["interface"]}" ip saddr {reserve["ingress"]["address"]} '
                 f'ip daddr {reserve["origin"]} tcp dport 443 accept\n')
    return f"""table inet solo_vps_mini {{
 chain origin {{
  type filter hook prerouting priority -310; policy accept;
  iifname "lo" return
  iifname "{data['interface']}" ip saddr {ingress} ip daddr {prod} tcp dport 443 accept
{extra}  fib daddr type local tcp dport {{ 80, 443, 6001, 6002, 8000 }} drop
  fib daddr type local udp dport 443 drop
 }}
}}
""".encode()


HAPROXY = b"""[Unit]
Description=Solo VPS application ingress
After=network-online.target
Wants=network-online.target
[Service]
Type=notify
ExecStartPre=/usr/sbin/haproxy -c -q -f /etc/solo-vps/ingress.cfg
ExecStart=/usr/sbin/haproxy -Ws -f /etc/solo-vps/ingress.cfg
ExecReload=/usr/sbin/haproxy -c -q -f /etc/solo-vps/ingress.cfg
ExecReload=/bin/kill -USR2 $MAINPID
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
"""
PRIVATE_HAPROXY = HAPROXY.replace(b"Type=notify", b"Type=notify\nRuntimeDirectory=solo-vps-private")
FILTER = b"""[Unit]
Description=Solo VPS Mini pre-DNAT origin policy
Before=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/solo-vps/origin.nft
[Install]
RequiredBy=docker.service
WantedBy=multi-user.target
"""
