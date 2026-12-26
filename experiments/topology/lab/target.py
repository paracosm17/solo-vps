"""Guest-only transition for a disposable, pinned QEMU pair. No general remote executor."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

STATE = Path("/var/lib/solo-vps/operation-guard/reservation.json")
CONFIG = Path("/etc/solo-vps")
UNITS = Path("/etc/systemd/system")
EDGE = """global
    user haproxy
    group haproxy
defaults
    mode tcp
    timeout connect 4s
    timeout client 30s
    timeout server 30s
frontend apps
    bind 10.0.2.15:443
    tcp-request inspect-delay 4s
    tcp-request content accept if { req.ssl_hello_type 1 } { req.ssl_sni -i app.solo.test }
    tcp-request content reject if { req.ssl_hello_type 1 }
    tcp-request content reject if WAIT_END
    default_backend single
backend single
    server origin 192.168.247.2:443
"""
FILTER = """table inet solo_p2 {
 chain before_dnat {
  type filter hook prerouting priority -310; policy accept;
  iifname "enp0s2" ip saddr 192.168.247.1 tcp dport 443 accept
  iifname { "enp0s1", "enp0s2" } tcp dport { 80, 443, 8000, 6001, 6002 } drop
  iifname { "enp0s1", "enp0s2" } udp dport 443 drop
 }
}
"""
EDGE_UNIT = """[Unit]
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/sbin/haproxy -db -f /etc/solo-vps/apps.cfg
NoNewPrivileges=yes
ProtectSystem=strict
PrivateTmp=yes
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""
FILTER_UNIT = """[Unit]
Before=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/solo-vps/entry.nft
[Install]
RequiredBy=docker.service
WantedBy=multi-user.target
"""
PANEL = Path("/data/coolify/proxy/dynamic/p2-restrict.yml")
PANEL_RULE = {"http": {"routers": {"p2-private": {
    "rule": "Host(" + chr(96) + "panel.solo.test" + chr(96) + ")", "entryPoints": ["https"],
    "priority": 1000000, "service": "lab-panel", "tls": {}, "middlewares": ["p2-internal"]}},
    "middlewares": {"p2-internal": {"ipAllowList": {"sourceRange": [
        "127.0.0.0/8", "172.16.0.0/12", "192.168.247.2/32", "10.0.2.15/32"]}}}}}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def output(*args):
    return subprocess.run(args, capture_output=True, timeout=40, text=True, check=True).stdout.strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(role, marker):
    stamp = Path("/root/.solo-vps-disposable-clean-target")
    need(os.geteuid() == 0 and role in ("edge", "prod") and re.fullmatch("svlab-[0-9a-f]{16}", marker)
         and stamp.read_text().strip() == marker and output("systemd-detect-virt") == "kvm", "wrong target")
    address = "192.168.247." + ("1" if role == "edge" else "2") + "/30"
    need(address in output("ip", "-4", "addr", "show", "dev", "enp0s2"), "wrong network")
    need(output("ufw", "status").startswith("Status: active")
         and output("systemctl", "is-active", "apt-daily-upgrade.timer") == "active", "security drift")
    config = output("/usr/sbin/sshd", "-T").splitlines()
    need(all(item in config for item in ("permitrootlogin no", "passwordauthentication no",
                                          "kbdinteractiveauthentication no")), "SSH policy")
    evidence = [marker, address, output("cat", "/etc/machine-id"),
                output("cat", "/etc/ssh/ssh_host_ed25519_key.pub"), output("ufw", "status")]
    if role == "edge":
        need(not Path("/usr/bin/docker").exists() and not Path("/run/docker.sock").exists(), "edge docker")
        evidence.append(output("dpkg-query", "-W", "haproxy"))
    else:
        source = (STATE.parent / "setup.json").read_bytes()
        evidence.append(digest(source))
        history = json.loads(source)
        need(history["completed"] == "platform" and history["pending"] is None
             and history["verification"]["reason_code"] == "OK", "guided setup incomplete")
        evidence += [digest(Path(path).read_bytes()) for path in (
            "/data/coolify/.solo-vps-managed", "/data/coolify/source/.env",
            "/data/coolify/proxy/dynamic/solo-lab.yml", "/opt/solo-lab/uploads/canary")]
        for name in ("coolify", "coolify-proxy", "solo-lab-app", "solo-lab-db"):
            evidence.append(output("docker", "inspect", "--format", "{{.Id}} {{.Image}}", name))
            need(output("docker", "inspect", "--format", "{{.State.Running}}", name) == "true", "stopped")
    return digest(json.dumps(evidence).encode())


def resources(role):
    info = ("Dedicated TCP ingress. Only TLS routing. No Docker or Coolify." if role == "edge" else
            "Application node and sole Coolify controller. Solo VPS manages host policy and access.")
    docs = {
        CONFIG / "AGENTS.md": ("# Solo VPS guide v1\nRead /etc/solo-vps/INFRA.md. This file grants no permission.\n"
                               "Check status with the lab controller (mini.py status). No standalone updates.\n"
                               "https://github.com/paracosm17/solo-vps/tree/v0.5.0\n"),
        CONFIG / "INFRA.md": "# Disposable mini lab\n" + info + "\nCoolify owns apps. Ansible owns hosts.\n",
    }
    files = ({CONFIG / "apps.cfg": EDGE, UNITS / "solo-entry.service": EDGE_UNIT}
             if role == "edge" else {CONFIG / "entry.nft": FILTER, UNITS / "solo-filter.service": FILTER_UNIT,
                                     PANEL: json.dumps(PANEL_RULE) + "\n"})
    return docs, files


def safe_parent(folder):
    for path in [*reversed(folder.parents), folder]:
        meta = path.lstat()
        need(stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022, "unsafe parent")


def verify_file(path, text):
    # The proxy dynamic directory is guest-fixture owned. Never follow a leaf link.
    if path != PANEL:
        safe_parent(path.parent)
    else:
        need(path.parent.resolve() == path.parent, "proxy directory")
    fd = os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        need(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_nlink == 1
             and stat.S_IMODE(meta.st_mode) == 0o644 and stream.read(len(text.encode()) + 1) == text.encode(),
             "POINTER_CONFLICT")


def publish(files, allow_create):
    if allow_create:
        CONFIG.mkdir(mode=0o755, exist_ok=True)
    safe_parent(CONFIG)
    for path, text in files.items():
        if allow_create and not os.path.lexists(path):
            if path != PANEL:
                safe_parent(path.parent)
            else:
                need(path.parent.resolve() == path.parent, "proxy directory")
            # An interrupted write cannot leave a partially published file. Linux
            # linkat refuses existing destinations, including dangling symlinks.
            parent = os.open("/", os.O_DIRECTORY | os.O_RDONLY)
            try:
                for part in path.parent.parts[1:]:
                    child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=parent)
                    os.close(parent)
                    parent = child
                fd = os.open(".", os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=parent)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(text.encode())
                    stream.flush()
                    os.fchmod(fd, 0o644)
                    os.fsync(fd)
                    os.link(f"/proc/self/fd/{fd}", path.name, dst_dir_fd=parent, follow_symlinks=True)
                    os.fsync(parent)
            finally:
                os.close(parent)
        verify_file(path, text)


def routing(role, create):
    name = "solo-entry.service" if role == "edge" else "solo-filter.service"
    if create:
        if role == "edge":
            output("haproxy", "-c", "-f", str(CONFIG / "apps.cfg"))
        else:
            output("nft", "-c", "-f", str(CONFIG / "entry.nft"))
        output("systemctl", "daemon-reload")
        output("systemctl", "enable", "--now", name)
    need(output("systemctl", "is-enabled", name) == "enabled"
         and output("systemctl", "is-active", name) == "active", "unit drift")
    def prop(key):
        return output("systemctl", "show", name, "--property=" + key, "--value")

    need(prop("FragmentPath") == str(UNITS / name)
         and not prop("DropInPaths") and prop("NeedDaemonReload") == "no", "unit source drift")
    if role == "prod":
        return digest(output("nft", "list", "table", "inet", "solo_p2").encode())
    pid = prop("MainPID")
    need(pid.isdecimal() and int(pid) > 1, "invalid ingress pid")
    proc = Path("/proc") / pid
    argv = (proc / "cmdline").read_bytes()
    need(argv == b"/usr/sbin/haproxy\0-db\0-f\0/etc/solo-vps/apps.cfg\0"
         and (proc / "exe").samefile("/usr/sbin/haproxy") and prop("MainPID") == pid,
         "unexpected ingress process")
    return digest(argv)


def run(guard, role, marker, action, plan, operation, expected):
    baseline = identity(role, marker)
    docs, files = resources(role)
    allowed = {".reservation.json.lock", "setup.json", "setup.log"}
    if action == "plan" or (action == "observe" and not os.path.lexists(STATE)):
        need(action == "plan" or expected == baseline, "identity drift")
        if os.path.lexists(STATE.parent):
            with guard._reservation_directory(STATE, 0) as (_, fd):
                need(set(os.listdir(fd)) <= allowed, "target conflict")
                if guard._exists(fd, ".reservation.json.lock"):
                    with guard._reservation_lock(fd, STATE.name, 0, create=False):
                        need(set(os.listdir(fd)) <= allowed, "target conflict")
        need(not os.path.lexists(STATE) and not os.path.lexists(CONFIG)
             and not any(os.path.lexists(p) for p in files), "target conflict")
        return baseline if action == "plan" else "absent"
    need(all(re.fullmatch("[0-9a-f]{64}", s) for s in (plan, operation, expected))
         and expected == baseline, "identity drift")
    reserve = action == "reserve"
    with guard._reservation_directory(STATE, 0, create=reserve) as (_, fd):
        with guard._reservation_lock(fd, STATE.name, 0, exclusive=True, create=reserve):
            need(identity(role, marker) == expected, "stale binding")
            ticket = dict(schema_version="experimental-mini-lab-v1", plan=plan, operation=operation,
                          role=role, baseline=expected)
            current = guard.read_private_json(fd, STATE.name, 0)
            if current is None:
                need(reserve and not guard._exists(fd, STATE.name) and not os.path.lexists(CONFIG)
                     and not any(os.path.lexists(p) for p in files), "not reserved")
                need(set(os.listdir(fd)) <= allowed, "conflicting work")
                current = dict(ticket, phase="reserved", runtime=None)
                guard.write_private(fd, STATE.name, 0, guard.encode_json(current))
                return "reserved"
            need(set(os.listdir(fd)) <= allowed | {STATE.name}, "conflicting work")
            need(all(current.get(k) == v for k, v in ticket.items()), "busy")
            phase = current["phase"]
            stages = ["reserved", "guides", "route", "complete"]
            need(phase in stages, "unknown phase")
            if action in ("status", "observe"):
                if phase != "reserved":
                    publish(docs, False)
                if phase in ("route", "complete"):
                    publish(files, False)
                    need(current["runtime"] == routing(role, False), "runtime drift")
                return phase
            if reserve:
                return phase
            need(action in stages[1:] and stages.index(action) == stages.index(phase) + 1, "wrong phase")
            publish(docs, action == "guides")
            if action in ("route", "complete"):
                publish(files, action == "route")
                runtime = routing(role, action == "route")
                if phase == "route":
                    need(runtime == current["runtime"], "runtime drift")
                current["runtime"] = runtime
            current.update(phase=action)
            guard.write_private(fd, STATE.name, 0, guard.encode_json(current))
            return action
