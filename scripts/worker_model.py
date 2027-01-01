"""Worker membership, private transport and the explicit host transition graph."""
import ipaddress
import re

from scripts.existing_common import HEX, digest, encode, require
from scripts.node_inventory import ID, SUBNETS, pin, unique

STAGES = {"prepare": ("FRESH", "PREPARED"), "secure": ("PREPARED", "READY"),
          "pause": ("READY", "PAUSED"), "unpause": ("PAUSED", "READY"), "retire": ("READY", "RETIRED")}
KEYS = ("ssh_host_key", "admin_key", "human_key", "panel_key")
FIELDS = {"schema", "name", "cluster", "role", "connect_host", "connect_port", "interface",
          "ip", "peer", "port", *KEYS}
FORMAT = "solo-vps.worker.v1"
PROFILE = "solo-vps.worker.v2"
SYSTEMS = {
    "ubuntu-24.04-amd64": ("ubuntu", "24.04", "noble"),
    "ubuntu-26.04-amd64": ("ubuntu", "26.04", "resolute"),
    "debian-13-amd64": ("debian", "13", "trixie"),
}


def system(profile):
    # The original schema and its membership digest must stay byte compatible.
    if profile["schema"] == FORMAT:
        return "ubuntu-24.04-amd64"
    require(profile["schema"] == PROFILE and isinstance(profile.get("system"), str)
            and profile["system"] in SYSTEMS, "WORKER_PROFILE")
    return profile["system"]


def validate(data, lab=False):
    require(isinstance(data, dict)
            and set(data) == (FIELDS if data.get("schema") == FORMAT else FIELDS | {"system"}), "WORKER_PROFILE")
    system(data)
    require(data["role"] == "worker", "WORKER_ONLY")
    require(all(ID.fullmatch(data[k]) for k in ("name", "cluster")), "ALIAS")
    unique((pin(dict(role="worker", ssh_host_key=data[k])) for k in KEYS), "KEY_REUSED")
    require(re.fullmatch("[A-Za-z][A-Za-z0-9_.-]{0,14}", data["interface"])
            and data["interface"] != "lo" and not data["interface"].startswith(("br-", "docker")), "PRIVATE_LINK_REQUIRED")
    for k in ("ip", "peer", "connect_host"):
        address = ipaddress.IPv4Address(data[k])
        require(str(address) == data[k], "ADDRESS")
        if k == "connect_host":
            require((lab and data[k] == "127.0.0.1") or
                    (not lab and not (address.is_loopback or address.is_multicast or address.is_link_local
                                      or address.is_unspecified or address.is_reserved)), "ADDRESS")
        else:
            require(any(address in net for net in SUBNETS), "PRIVATE_LINK_REQUIRED")
    require(data["ip"] != data["peer"], "PRIVATE_LINK_REQUIRED")
    require(type(data["port"]) is int and 1024 <= data["port"] < 32768
            and type(data["connect_port"]) is int and 1 <= data["connect_port"] <= 65535
            and data["connect_port"] != data["port"], "ACCESS_PORT")
    return data


def record(ticket, membership, machine):
    if ticket is None:
        return "FRESH"
    require(isinstance(ticket, dict) and set(ticket) ==
            {"schema", "membership", "machine", "phase", "pending", "seal", "generation"}
            and ticket["schema"] == FORMAT and ticket["membership"] == membership
            and ticket["machine"] == machine, "MEMBERSHIP_DRIFT")
    phase = ticket["phase"]
    require(phase in ("FRESH", "PREPARED", "READY", "PAUSED", "RETIRED")
            and type(ticket["generation"]) is int and 0 <= ticket["generation"] < 2**63, "INVALID_RECEIPT")
    require(phase != "FRESH" or ticket["pending"] is not None, "INVALID_RECEIPT")
    # Until hardening completes the seal binds the actual bootstrap public key.
    # Afterwards it describes the managed policy and the access phase.
    require(isinstance(ticket["seal"], str) and HEX.fullmatch(ticket["seal"]), "INVALID_RECEIPT")
    pending = ticket["pending"]
    if pending is not None:
        require(isinstance(pending, dict) and set(pending) == {"stage", "boot", "owner", "code"}
                and pending["stage"] in STAGES and eligible(pending["stage"], phase)
                and all(HEX.fullmatch(pending[k]) for k in ("boot", "owner", "code")), "INVALID_RECEIPT")
    return phase


def eligible(stage, phase):
    return STAGES[stage][0] == phase or (stage == "retire" and phase == "PAUSED")


def transition(stage, phase, pending, boot, code):
    _, after = STAGES[stage]
    if pending:
        require(pending["stage"] == stage and pending["code"] == code, "OPERATION_PENDING")
        require(boot != pending["boot"], "REBOOT_REQUIRED")
        return "RESUME"
    if phase == after:
        return "NO_OP"
    require(eligible(stage, phase), "WRONG_PHASE")
    return stage.upper()


def approval(profile, stage, machine, boot, ticket, code, bootstrap=None):
    return digest(encode([FORMAT, profile, stage, machine, boot, ticket, code, bootstrap]))


def filter_rules(data):
    # Run after conntrack and before Docker DNAT. A second hook rejects port
    # translations even for a publication attempting to reuse an allowed port.
    # LLMNR also receives multicast queries, which do not match fib type local.
    llmnr = "        udp dport 5355 drop\n" if system(data) == "debian-13-amd64" else ""
    return f"""table inet solo_worker {{
    chain incoming {{
        type filter hook prerouting priority -110; policy accept;
        iifname "lo" accept
        ct state established,related accept
{llmnr}        fib daddr type local tcp dport 22 accept
        iifname "{data['interface']}" ip saddr {data['peer']} ip daddr {data['ip']} tcp dport {data['port']} accept
        ip protocol icmp accept
        meta l4proto ipv6-icmp accept
        udp sport 67 udp dport 68 accept
        udp sport 547 udp dport 546 accept
        fib daddr type local drop
    }}
    chain published {{
        type filter hook forward priority -10; policy drop;
        ct status dnat ct direction original drop
        ct state established,related accept
        iifname "docker0" accept
        iifname "br-*" accept
    }}
}}
"""


def listener(data):
    return f"""AddressFamily inet
ListenAddress {data['ip']}:{data['port']}
HostKey /etc/ssh/ssh_host_ed25519_key
PidFile /run/solo-worker.pid
UsePAM yes
AllowUsers root@{data['peer']}
StrictModes yes
AuthorizedKeysFile /etc/solo-vps-worker/panel.pub
AuthenticationMethods publickey
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
PermitUserEnvironment no
DisableForwarding yes
PermitTunnel no
PermitTTY no
PermitUserRC no
Subsystem sftp internal-sftp
"""


def panel_key(data):
    return f'from="{data["peer"]}",restrict {data["panel_key"]}\n'


FILTER_UNIT = """[Unit]
Description=Solo VPS dedicated worker inbound policy
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target docker.service solo-worker-ssh.service shutdown.target
Wants=network-pre.target
Conflicts=shutdown.target

[Service]
Type=oneshot
ExecStart=/usr/sbin/nft -f /etc/solo-vps-worker/inbound.nft
RemainAfterExit=yes

[Install]
WantedBy=sysinit.target
"""
SSH_UNIT = """[Unit]
Description=Solo VPS private deployment SSH
Requires=solo-worker-filter.service ssh.service
After=network-online.target solo-worker-filter.service ssh.service
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/usr/sbin/sshd -t -f /etc/solo-vps-worker/sshd_config
ExecStart=/usr/sbin/sshd -D -e -f /etc/solo-vps-worker/sshd_config
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
"""
DOCKER_DROPIN = """[Unit]
Requires=solo-worker-filter.service
After=solo-worker-filter.service
"""


def files(data):
    return {"inbound.nft": filter_rules(data), "sshd_config": listener(data),
            "panel.pub": panel_key(data), "solo-worker-filter.service": FILTER_UNIT,
            "solo-worker-ssh.service": SSH_UNIT, "solo-worker.conf": DOCKER_DROPIN}
