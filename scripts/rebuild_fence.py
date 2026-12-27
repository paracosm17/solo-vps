"""Recovery quarantine. No traffic cutover or firewall removal operation lives here."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from scripts.existing_common import publish, require, save
from scripts import portable_init as slots
from scripts.stable_host import CLEAN as ENV

DIR = Path("/etc/systemd/system")
SERVICE = "solo-vps-rebuild.service"
REQUIRES = ("containerd.service", "docker.service", "docker.socket")
HOME = Path("/var/lib/solo-vps-rebuild")
TABLE = "solo_vps_rebuild"
POLICY = HOME / "quarantine.nft"
UNIT = DIR / SERVICE
# External access is SSH on the actual guest port. Preserve DHCPv4 address
# renewal, never general outbound UDP. Existing non-SSH sessions are included.
RULES = """table inet solo_vps_rebuild {
 chain inputs {
  type filter hook prerouting priority -315; policy drop;
  iifname "lo" accept
  iifname "docker0" accept
  iifname "br-*" accept
  meta nfproto ipv4 tcp dport 22 accept
  meta nfproto ipv4 udp sport 67 udp dport 68 accept
 }
 chain outputs {
  type filter hook output priority -150; policy drop;
  oifname "lo" accept
  oifname "docker0" accept
  oifname "br-*" accept
  meta nfproto ipv4 tcp sport 22 ct direction reply accept
  meta nfproto ipv4 udp sport 68 udp dport 67 accept
 }
 chain routed {
  type filter hook forward priority -150; policy drop;
  iifname "br-*" oifname "br-*" accept
  iifname "docker0" oifname "docker0" accept
 }
}
"""
NUMERIC = RULES.replace("meta nfproto ipv4", "meta nfproto 2").replace("ct direction reply", "ct direction 1")
CHECK = HOME / "verify.py"
CHECK_BODY = """import subprocess
import sys
active = subprocess.check_output(['/usr/sbin/nft', '-s', '-n', '-y', 'list', 'table', 'inet', 'solo_vps_rebuild'])
sys.exit(0 if active.split() == """ + repr(NUMERIC.encode().split()) + """ else 1)
"""
CONFIG = """[Unit]
Description=Solo VPS isolated recovery
DefaultDependencies=no
After=local-fs.target systemd-modules-load.service
Before=docker.service docker.socket containerd.service
After=nftables.service netfilter-persistent.service
RequiresMountsFor=/var/lib/solo-vps-rebuild
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /var/lib/solo-vps-rebuild/quarantine.nft
ExecStartPost=/usr/bin/python3 -IB /var/lib/solo-vps-rebuild/verify.py
[Install]
RequiredBy=docker.service docker.socket containerd.service
"""
SYSTEM = "/usr/bin/systemctl"
NFT = "/usr/sbin/nft"


def run(*cmd, data=None):
    p = subprocess.run(cmd, env=ENV, capture_output=True, input=data, timeout=45)
    require(p.returncode == 0, "QUARANTINE_COMMAND")
    return p.stdout.decode().strip()


def local_access():
    # The protected controller path must be the normal IPv4 OpenSSH service.
    listeners = run("/usr/bin/ss", "-H", "-4", "-lntp", "sport", "=", ":22")
    require(listeners and all('"sshd"' in line or '"systemd"' in line
                              for line in listeners.splitlines()), "SSH_PROFILE")
    require(run("/usr/bin/ss", "-H", "-4", "-nt", "state", "established", "sport", "=", ":22"),
            "SSH_22_REQUIRED")
    # Docker bridge prefixes are part of the trust boundary. An existing
    # externally connected bridge must never silently inherit their privileges.
    net = json.loads(run("/usr/sbin/ip", "-j", "link", "show"))
    ids = run("/usr/bin/docker", "--host", "unix:///var/run/docker.sock", "network", "ls",
              "--no-trunc", "-q", "--filter", "driver=bridge").splitlines()
    require(ids and all(re.fullmatch("[0-9a-f]{64}", s) for s in ids), "NETWORK_PROFILE")
    allowed = {"docker0", *("br-" + ref[:12] for ref in ids)}
    for link in net:
        name = link["ifname"]
        if name.startswith("br-") or name == "docker0":
            require(name in allowed, "FOREIGN_BRIDGE")
        if link.get("master") in allowed:
            require(re.fullmatch("veth[0-9a-f]+", name), "FOREIGN_BRIDGE")
    for route in json.loads(run("/usr/sbin/ip", "-j", "route", "show", "default")):
        require(route.get("dev") and route["dev"] not in allowed, "FOREIGN_BRIDGE")


def loaders():
    # A later flush of the inet ruleset would invalidate this service.
    # Restrict qualification to guided hosts without other ruleset loaders.
    for service in ("nftables", "netfilter-persistent", "firewalld"):
        facts = run(SYSTEM, "show", service + ".service", "-p", "LoadState,ActiveState,UnitFileState")
        values = dict(item.split("=", 1) for item in facts.splitlines())
        require(values["ActiveState"] == "inactive"
                and (values["LoadState"] in ("not-found", "masked")
                     or values.get("UnitFileState") == "disabled"), "FIREWALL_OWNER")


def clear():
    local_access()
    loaders()
    require(not any(os.path.lexists(p) for p in (UNIT, POLICY, CHECK, DIR / (SERVICE + ".d")))
            and not any(row.split()[0] == SERVICE for row in
                        run(SYSTEM, "list-unit-files", "--no-legend", "--no-pager").splitlines() if row.strip())
            and ("table inet " + TABLE) not in run(NFT, "list", "tables").splitlines(),
            "QUARANTINE_CONFLICT")
    run(NFT, "-c", "-f", "-", data=RULES.encode())


def verify_text(text):
    # nft --numeric prints NFPROTO_IPV4 and IP_CT_DIR_REPLY as 2 and 1.
    require(text.split() == NUMERIC.split(), "QUARANTINE_DRIFT")


def unit_state():
    facts = dict(line.split("=", 1) for line in run(SYSTEM, "show", SERVICE,
                 "-p", "FragmentPath,DropInPaths,NeedDaemonReload").splitlines())
    require(facts == {"FragmentPath": str(UNIT), "DropInPaths": "", "NeedDaemonReload": "no"},
            "QUARANTINE_UNIT")
    for name in REQUIRES:
        require(SERVICE in run(SYSTEM, "show", name, "-p", "Requires", "--value").split()
                and SERVICE in run(SYSTEM, "show", name, "-p", "After", "--value").split(),
                "QUARANTINE_DEPENDENCY")


def checked_file(path, content):
    st = path.lstat()
    require(st.st_uid == 0 and stat.S_ISREG(st.st_mode) and st.st_nlink == 1
            and stat.S_IMODE(st.st_mode) == 0o600 and path.read_bytes() == content.encode(),
            "QUARANTINE_FILE")


def verify():
    local_access()
    loaders()
    checked_file(CHECK, CHECK_BODY)
    checked_file(POLICY, RULES)
    checked_file(UNIT, CONFIG)
    run(SYSTEM, "is-active", "--quiet", SERVICE)
    unit_state()
    verify_text(run(NFT, "-s", "-n", "-y", "list", "table", "inet", TABLE))


def install():
    """Never silently adopt a similarly named filter or modify existing Docker units."""
    slots.protected(DIR)
    local_access()
    loaders()
    if not os.path.lexists(POLICY):
        clear()
        save(POLICY, RULES.encode())
    checked_file(POLICY, RULES)
    if not os.path.lexists(CHECK):
        require(not os.path.lexists(UNIT), "QUARANTINE_CONFLICT")
        save(CHECK, CHECK_BODY.encode())
    checked_file(CHECK, CHECK_BODY)
    if not os.path.lexists(UNIT):
        # /etc/systemd/system is readable. Publish the complete unit without replacement.
        with tempfile.TemporaryDirectory(dir=DIR, prefix=".solo-rebuild-") as temporary:
            stage = Path(temporary) / SERVICE
            save(stage, CONFIG.encode())
            publish(stage, UNIT, "QUARANTINE_CONFLICT")
    slots.sync(DIR)
    slots.sync(HOME)
    checked_file(UNIT, CONFIG)
    run(SYSTEM, "daemon-reload")
    run(SYSTEM, "enable", SERVICE)
    unit_state()
    state = run(SYSTEM, "show", SERVICE, "-p", "ActiveState", "--value")
    if state == "inactive":
        require(("table inet " + TABLE) not in run(NFT, "list", "tables").splitlines(), "QUARANTINE_CONFLICT")
        run(SYSTEM, "start", SERVICE)
    verify()
