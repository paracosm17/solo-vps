"""Pinned SSH endpoint. All guard and file operations execute on the target."""
from contextlib import ExitStack, contextmanager
import http.client
import ipaddress
import json
import os
import platform
from pathlib import Path
import pwd
import re
import signal
import socket
import ssl
import stat
import subprocess
import sys

from scripts import agent_guide as guide
from scripts import mini_model as m
from scripts.mini_model import Blocked, digest, need

STATE = Path("/var/lib/solo-vps/operation-guard/reservation.json")
PACKAGES = Path("/var/lib/solo-vps-maintenance/package.json")
ETC = Path("/etc/solo-vps")
UNITS = Path("/etc/systemd/system")
UNITS_BY_ROLE = {"ingress": "solo-ingress.service", "prod": "solo-origin.service"}


def run(*args, check=True, stdin=None):
    result = subprocess.run(args, input=stdin, capture_output=True, timeout=25,
                            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
    if check:
        need(result.returncode == 0, "PROBE_FAILED")
    return result.stdout.decode().strip()


def protected(path, *, private=False):
    with guide.directory(path.parent) as fd:
        handle = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(handle, "rb") as stream:
            info = os.fstat(handle)
            need(stat.S_ISREG(info.st_mode) and not info.st_uid and info.st_nlink == 1
                 and not info.st_mode & (0o077 if private else 0o022)
                 and 0 < info.st_size <= 262144, "FILE_CONFLICT")
            return stream.read(262145)


def link(data, role):
    node = data[role]
    interface = data["interface"]
    listen_port = int(run("wg", "show", interface, "listen-port"))
    need(0 < listen_port <= 65535 and listen_port != 443, "ACCESS_PORT")
    wg = run("wg", "show", interface, "public-key")
    peer, allowed = run("wg", "show", interface, "allowed-ips").split()
    other = data["prod" if role == "ingress" else "ingress"]
    addr = json.loads(run("ip", "-j", "-4", "addr", "show", "dev", interface))
    route = json.loads(run("ip", "-j", "-4", "route", "get", other["address"]))[0]
    need(m.WG.fullmatch(wg) and m.WG.fullmatch(peer) and allowed == other["address"] + "/32"
         and [a["local"] for a in addr[0]["addr_info"]] == [node["address"]]
         and route["dev"] == interface and route["prefsrc"] == node["address"]
         and run("systemctl", "is-enabled", "wg-quick@" + interface) == "enabled", "TRANSPORT")
    return wg, peer


def check_bindings(listeners, publications):
    """A port forwarded by Docker may have no process visible to ss."""
    for line in listeners:
        host, port = line.split()[3].rsplit(":", 1)
        if port not in ("22", "80", "443"):
            need(host != "*" and ipaddress.ip_address(host.strip("[]").split("%", 1)[0]).is_loopback, "EXTRA_LISTENER")
    proxy_seen = False
    for line in publications:
        name, configured, current = line.split("|")
        proxy = name == "/coolify-proxy"
        proxy_seen |= proxy
        for raw in (configured, current):
            ports = {key: value for key, value in (json.loads(raw) or {}).items() if value}
            if proxy:
                need(set(ports) == {"80/tcp", "443/tcp"}, "EXTRA_LISTENER")
            for key, sockets in ports.items():
                for binding in sockets:
                    ip = binding["HostIp"]
                    if proxy:
                        need(ip in ("", "0.0.0.0", "::") and key == binding["HostPort"] + "/tcp",
                             "EXTRA_LISTENER")
                    else:
                        need(ip and ipaddress.ip_address(ip).is_loopback, "EXTRA_LISTENER")
    need(proxy_seen, "PLATFORM_HEALTH")


def check_origin_ports(data):
    listeners = run("ss", "-Hlnpt").splitlines()
    if m.system(data, "prod") == "debian-13-amd64":
        listeners = [line for line in listeners if not resolver_listener(line)]
    ids = run("docker", "ps", "--quiet", "--no-trunc").splitlines()
    need(ids and len(ids) <= 256 and all(m.HEX.fullmatch(x) for x in ids), "HOST_POLICY")
    published = run("docker", "inspect", "--format",
                    "{{.Name}}|{{json .HostConfig.PortBindings}}|{{json .NetworkSettings.Ports}}",
                    *ids).splitlines()
    need(len(ids) == len(published), "HOST_POLICY")
    check_bindings(listeners, published)


def resolver_listener(line):
    """Only the distro's own resolved may hold the default wildcard LLMNR socket."""
    fields = line.split()
    if len(fields) != 6 or fields[3] not in ("0.0.0.0:5355", "[::]:5355"):
        return False
    owner = re.fullmatch(r'users:\(\("systemd-resolve",pid=([1-9][0-9]*),fd=[0-9]+\)\)', fields[5])
    return bool(owner and owner[1] == run("systemctl", "show", "-p", "MainPID", "--value",
                                          "systemd-resolved.service")
                and os.readlink(f"/proc/{owner[1]}/exe") == "/usr/lib/systemd/systemd-resolved")


def check_system(data, role):
    setup = sys.modules["solo_setup"]
    expected = m.system(data, role)
    arch = platform.machine()
    actual = setup.target_system(platform.freedesktop_os_release(), arch)
    need(arch == "x86_64" and actual and setup.amd64_profile(actual) == expected
         and ("ubuntu" not in actual or setup.debian_amd64()), "UNSUPPORTED_OS")
    return expected


def check_ingress_series(system):
    version = run("haproxy", "-v")
    need(re.match(r"HAProxy version " + re.escape(m.HAPROXY_SERIES[system]) + r"\.[0-9]+(?:[+~ -]|$)", version),
         "INGRESS_BASE")


def identity(data, role, fd, guard):
    node = data[role]
    system = check_system(data, role)
    need(not run("ip", "-6", "-o", "addr", "show", "scope", "global"), "UNQUALIFIED_IPV6")
    machine = Path("/etc/machine-id").read_text().strip()
    need(re.fullmatch("[0-9a-f]{32}", machine) and int(machine, 16)
         and protected(Path("/etc/ssh/ssh_host_ed25519_key.pub")).split()[1].decode() == node["host_key"]
         and os.getenv("SUDO_USER") == node["admin"], "NODE_IDENTITY")
    ssh = run("/usr/sbin/sshd", "-T").splitlines()
    need(all(x in ssh for x in ("permitrootlogin no", "passwordauthentication no",
                                "kbdinteractiveauthentication no")), "SSH_POLICY")
    need([line for line in ssh if line.startswith("port ")] == ["port 22"], "ACCESS_PORT")
    # Include systemd socket activation and any port forwarding outside the VM.
    listeners = run("ss", "-Hlnpt").splitlines()
    need(any('"sshd"' in row for row in listeners) and all(
        row.split()[3].endswith(":22") for row in listeners if '"sshd"' in row), "ACCESS_PORT")
    ufw = run("ufw", "status", "verbose")
    need(ufw.startswith("Status: active") and "deny (incoming)" in ufw
         and run("systemctl", "is-active", "apt-daily-upgrade.timer") == "active", "HOST_POLICY")
    wg, peer = link(data, role)
    alternate = None
    if role == "prod" and "standby" in data:
        alternate, reserve_peer = link(m.isolated_profile(data), role)
        need(alternate != wg and reserve_peer != peer and reserve_peer == data["standby"]["peer"],
             "TRANSPORT")
    evidence = [machine, node["host_key"], wg, peer]
    if alternate:
        evidence.append(alternate)
    leaf = None
    if role == "prod":
        check_origin_ports(data)
        need(fd is not None, "GUIDED_REQUIRED")
        setup = sys.modules["solo_setup"]._history(fd, 0)
        need(setup and setup["completed"] == "platform" and setup["pending"] is None
             and setup["session"]["identity"]["machine"] == digest(Path("/etc/machine-id").read_bytes())
             and sys.modules["solo_setup"].amd64_profile(setup["session"]["identity"]) == system
             and setup["session"]["identity"]["coolify"] == "4.7.10"
             and setup["verification"]["reason_code"] == "OK"
             and setup["session"]["admin"] == node["admin"] and setup["session"]["domain"] == data["panel"]
             and not any(guard._exists(fd, name) for name in ("stable-job.json", "stable.json"))
             and Path("/data/coolify/.solo-vps-managed").is_file()
             and not any(Path("/data/coolify", name).exists() for name in (".solo-vps-installing", ".solo-vps-upgrading")),
             "GUIDED_REQUIRED")
        evidence.append(digest(m.encode(setup)))
        for name in ("coolify", "coolify-proxy"):
            details = run("docker", "inspect", "--format", "{{.State.Health.Status}} {{.Config.Image}} {{.Image}}", name)
            need(details.startswith("healthy "), "PLATFORM_HEALTH")
            if name == "coolify":
                need(details.split()[1] == "docker.io/coollabsio/coolify:4.7.10" and details.split()[2] in (
                    "sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0",
                    "sha256:3d9b2915a6c211473451b87e5ba31b356ce314d2a53bb9ee86b6811394182463"), "PLATFORM_VERSION")
            else:
                pin = "sha256:c8a121e4bb1347e8fd52657fab12f2cb70b68f8a018895e2068f92c9e519b9c2"
                need(details.split()[1] == "traefik:v3.7.16@" + pin and details.split()[2] in (
                    pin, "sha256:3733df53e74cd0df7d1b839168e30d2bd7f5e77dd6214ef3d8056ee1f21392b7"), "PLATFORM_VERSION")
            evidence.append(details)
        run("curl", "-qfsS", "--noproxy", "*", "--max-time", "6", "--resolve",
            data["panel"] + ":443:127.0.0.1", "https://" + data["panel"] + "/api/health")
    else:
        need(not any(os.path.lexists(p) for p in ("/usr/bin/docker", "/run/docker.sock", "/data/coolify")),
             "INGRESS_BASE")
        check_ingress_series(system)
        pem = protected(ETC / "ingress.pem", private=True)
        ca = protected(ETC / "origin-ca.pem")
        need(digest(ca) == data["origin_ca"], "ORIGIN_TRUST")
        names = run("openssl", "x509", "-noout", "-ext", "subjectAltName", stdin=pem)
        need(names.splitlines()[1:] and names.splitlines()[-1].strip() == "DNS:" + data["domain"], "INGRESS_CERT")
        run("openssl", "x509", "-noout", "-checkend", "3600", stdin=pem)
        key = run("openssl", "x509", "-noout", "-pubkey", stdin=pem)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=str(ETC / "origin-ca.pem"))
        with socket.create_connection((data["prod"]["address"], 443), 5) as conn:
            with ctx.wrap_socket(conn, server_hostname=data["domain"]) as tls:
                origin = tls.getpeercert(binary_form=True)
                tls.sendall(("GET " + data["path"] + " HTTP/1.1\r\nHost: " + data["domain"] +
                             "\r\nConnection: close\r\n\r\n").encode())
                with http.client.HTTPResponse(tls) as response:
                    response.begin()
                    need(response.status == 200 and digest(response.read(65537)) == data["marker"],
                         "ORIGIN_TRUST")
        need(key != run("openssl", "x509", "-inform", "DER", "-noout", "-pubkey", stdin=origin),
             "SHARED_TLS_KEY")
        leaf = digest(ssl.PEM_cert_to_DER_cert(run("openssl", "x509", "-outform", "PEM", stdin=pem)))
        run("haproxy", "-c", "-f", "/dev/stdin", stdin=m.haproxy(data))
        evidence.append(digest(ca))
    return dict(identity=digest(m.encode(evidence)), machine=digest(machine.encode()), wg=wg, peer=peer,
                leaf=leaf, standby=alternate, policy=digest(ufw.encode()))


def files(data, role):
    name = UNITS_BY_ROLE[role]
    if role == "ingress":
        service = m.PRIVATE_HAPROXY if data["policy"] == m.ISOLATED else m.HAPROXY
        return {ETC / "ingress.cfg": m.haproxy(data), UNITS / name: service}
    return {ETC / "origin.nft": m.firewall(data), UNITS / name: m.FILTER}


def reconcile_files(data, role, *, allow_missing=False, write=False):
    for path, content in files(data, role).items():
        with guide.directory(path.parent) as folder:
            current = guide.read(folder, path.name)
            if current is None and write:
                guide.create_new(folder, path.name, content)
                current = guide.read(folder, path.name)
            need(current == content or (allow_missing and current is None), "CONFIG_DRIFT")


def unit_status(role):
    unit = UNITS_BY_ROLE[role]
    info = dict(line.split("=", 1) for line in run("systemctl", "show", unit,
        "--property=ActiveState,UnitFileState,FragmentPath,DropInPaths,NeedDaemonReload,MainPID").splitlines())
    need(info["ActiveState"] == "active" and info["UnitFileState"] == "enabled"
         and info["FragmentPath"] == str(UNITS / unit) and not info["DropInPaths"]
         and info["NeedDaemonReload"] == "no", "UNIT_DRIFT")
    if role == "ingress":
        need(os.path.samefile("/proc/" + info["MainPID"] + "/exe", "/usr/sbin/haproxy"), "PROCESS_DRIFT")
    else:
        need(unit in run("systemctl", "show", "docker.service", "--value", "--property=Requires").split(),
             "DEPENDENCY_DRIFT")


def rules(data):
    active = run("nft", "-s", "list", "table", "inet", "solo_vps_mini")
    def normalize(text):
        return re.sub(r"\s+", " ", text.replace("priority raw - 10", "priority -310")).strip()
    need(normalize(active) == normalize(m.firewall(data).decode()), "FIREWALL_DRIFT")


def verify(data, role):
    reconcile_files(data, role)
    isolated = data["policy"] == m.ISOLATED
    need(guide.inspect().get("role") == ("standby" if isolated else role), "GUIDE_CONFLICT")
    if isolated:
        path = Path(m.PRIVATE_SOCKET)
        parent = path.parent.lstat()
        need(stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0 and not parent.st_mode & 0o022, "HOST_POLICY")
        info = path.lstat()
        need(path.resolve(strict=True) == path and stat.S_ISSOCK(info.st_mode)
             and stat.S_IMODE(info.st_mode) == 0o600 and info.st_uid == pwd.getpwnam(data[role]["admin"]).pw_uid
             and not run("ss", "-Hln", "sport = :443"), "HOST_POLICY")
    unit_status(role)
    if role == "prod":
        rules(data)
        check_origin_ports(data)


def configure(data, role, activate):
    unit = UNITS_BY_ROLE[role]
    if role == "prod":
        check_origin_ports(data)
    guide.publish("standby" if data["policy"] == m.ISOLATED else role, data[role]["admin"])
    reconcile_files(data, role, write=True)
    if role == "ingress":
        run("haproxy", "-c", "-f", str(ETC / "ingress.cfg"))
        if not activate:
            return
    else:
        run("nft", "--check", "-f", str(ETC / "origin.nft"))
    run("systemctl", "daemon-reload")
    props = run("systemctl", "show", unit, "--property=FragmentPath,DropInPaths").splitlines()
    need(set(props) == {"FragmentPath=" + str(UNITS / unit), "DropInPaths="}, "UNIT_DRIFT")
    run("systemctl", "enable", "--now", unit)
    verify(data, role)


def check_writers(fd, role, guard):
    """Do not turn an interrupted standalone transaction into a Mini membership."""
    names = set(os.listdir(fd)) if fd is not None else set()
    initial = {"setup.json", "setup.log", "." + STATE.name + ".lock"} if role == "prod" else set()
    need(initial <= names <= initial | {STATE.name, "." + STATE.name + ".lock"}, "GUARD_CONFLICT")
    if not os.path.lexists(PACKAGES.parent):
        return
    need(role == "prod", "GUARD_CONFLICT")
    with guide.directory(PACKAGES.parent) as directory:
        need(not os.fstat(directory).st_mode & 0o077 and set(os.listdir(directory)) == {PACKAGES.name},
             "GUARD_CONFLICT")
    raw = protected(PACKAGES, private=True)
    try:
        job = json.loads(raw, object_pairs_hook=m.unique)
        need(type(job) is dict and type(job.get("schema")) is int and job["schema"] == 1
             and type(job.get("plan")) is dict and job.get("key") == digest(m.encode(job["plan"]) + b"\n")
             and (job.get("state"), job.get("installer")) in
             (("CANCELLED", "NOT_STARTED"), ("VERIFIED", "SUCCESS"))
             and raw == m.encode(job) + b"\n", "GUARD_CONFLICT")
        need(guard.delegation_settled(job, lambda path: protected(path, private=True)), "GUARD_CONFLICT")
    except (ValueError, TypeError) as exc:
        raise Blocked("GUARD_CONFLICT") from exc


@contextmanager
def lease(guard, role, write):
    with ExitStack() as stack:
        try:
            _, fd = stack.enter_context(guard._reservation_directory(STATE, 0, create=write and role == "ingress"))
        except FileNotFoundError:
            need(not write and role == "ingress", "GUIDED_REQUIRED")
            check_writers(None, role, guard)
            yield None, None
            return
        try:
            stack.enter_context(guard._reservation_lock(fd, STATE.name, 0, exclusive=write,
                                                      create=write and role == "ingress"))
        except FileNotFoundError:
            need(not write and role == "ingress" and not guard._exists(fd, STATE.name), "GUARD_CONFLICT")
        check_writers(fd, role, guard)
        record = guard.read_private_json(fd, STATE.name, 0)
        need((record is None and not guard._exists(fd, STATE.name)) or
             (isinstance(record, dict) and record.get("kind") == "mini"), "GUARD_CONFLICT")
        yield fd, record


def reply(data):
    print(m.encode(data).decode(), flush=True)


def serve(guard):
    request = json.loads(sys.stdin.buffer.readline(65536), object_pairs_hook=m.unique)
    role, write = request["role"], request["write"]
    isolated = request["profile"]["policy"] == m.ISOLATED
    need(not isolated or role == "ingress", "PROFILE_INVALID")
    data = m.validate(request["profile"], isolated=isolated)
    need(os.geteuid() == 0 and role in m.ROLES and type(write) is bool, "NODE_IDENTITY")
    with lease(guard, role, write) as (fd, record):
        observed = identity(data, role, fd, guard)
        if record is None:
            if isolated:
                need(not os.path.lexists(Path(m.PRIVATE_SOCKET).parent), "FILE_CONFLICT")
            for path in files(data, role):
                need(not os.path.lexists(path), "FILE_CONFLICT")
            if role == "prod":
                need("table inet solo_vps_mini" not in run("nft", "list", "tables"), "FILE_CONFLICT")
            else:
                need(not run("ss", "-Hln", "sport = :443"), "PORT_BUSY")
            if os.path.lexists(ETC):
                with guide.directory(ETC) as f:
                    guide.reconcile(f, "standby" if isolated else role, False)
        reply(dict(observed, record=record, pointer_conflict=guide.pointer_conflict(data[role]["admin"])))
        while raw := sys.stdin.buffer.readline(65536):
            cmd = json.loads(raw, object_pairs_hook=m.unique)
            action = cmd["action"]
            need(action == "verify" or write, "READ_ONLY")
            if action == "verify":
                verify(data, role)
            elif action == "record":
                need(cmd["before"] == record and cmd["after"]["kind"] == "mini", "GUARD_CONFLICT")
                if role == "prod" and cmd["after"]["cursor"] == len(m.STEPS):
                    verify(data, role)
                guard.write_private(fd, STATE.name, 0, m.encode(cmd["after"]))
                record = guard.read_private_json(fd, STATE.name, 0)
                need(record == cmd["after"], "GUARD_CONFLICT")
            elif action in ("prepare", "activate"):
                need(record and record["operation"] and record["role"] == role, "GUARD_CONFLICT")
                configure(data, role, action == "activate")
            else:
                raise Blocked("COMMAND")
            reply({"ok": True})


def endpoint(guard):
    signal.alarm(360)
    try:
        serve(guard)
    except Blocked as exc:
        reply({"error": str(exc)})
    except guard.GuardError:
        reply({"error": "GUARD_CONFLICT"})
    except (FileNotFoundError, KeyError, OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        reason = "GUIDE_CONFLICT" if isinstance(exc, guide.Conflict) else "TARGET_UNAVAILABLE"
        reply({"error": reason})
