"""Guarded probes on the worker. The owner never uploads a private key here."""
import os
from pathlib import Path
import platform
import pwd
import re
import stat
import subprocess

from scripts import agent_guide as guide
from scripts import worker_filter
from scripts import worker_model as model
from scripts.existing_common import HEX, Stop, decode, digest, encode, require

RESERVATION = Path("/var/lib/solo-vps/operation-guard/reservation.json")
BASE = Path("/etc/solo-vps-worker")
UNITS = Path("/etc/systemd/system")
FILTER = "solo-worker-filter.service"
DEPLOY = "solo-worker-ssh.service"
DROPIN = UNITS / "docker.service.d/solo-worker.conf"
GUIDE = Path("/etc/solo-vps")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}


def run(*args, stdin=None, reason="PROBE_FAILED"):
    done = subprocess.run(args, input=stdin, capture_output=True, timeout=18, env=ENV)
    require(done.returncode == 0, reason)
    return done.stdout.decode().strip()


def regular(path, expected):
    with guide.directory(path.parent) as fd:
        handle = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(handle, "rb") as stream:
            info = os.fstat(handle)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                    and not info.st_mode & 0o022 and stream.read(262145) == expected, "CONFIG_DRIFT")


def locations(profile):
    for name, content in model.files(profile).items():
        base = UNITS if name.endswith(".service") else BASE
        yield DROPIN if name == DROPIN.name else base / name, content.encode()


def check_system(profile):
    release = platform.freedesktop_os_release()
    actual = tuple(release.get(key) for key in ("ID", "VERSION_ID", "VERSION_CODENAME"))
    require(os.geteuid() == 0 and platform.machine() == "x86_64"
            and actual == model.SYSTEMS[model.system(profile)], "UNSUPPORTED_HOST")
    require(run("/usr/bin/dpkg", "--print-architecture", reason="UNSUPPORTED_HOST") == "amd64",
            "UNSUPPORTED_HOST")


def identity(profile, connection):
    check_system(profile)
    machine = Path("/etc/machine-id").read_text().strip()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    require(re.fullmatch("[a-f0-9]{32}", machine) and int(machine, 16)
            and re.fullmatch("[a-f0-9-]{36}", boot), "HOST_IDENTITY")
    host_key = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()[:2]
    require(" ".join(host_key) == profile["ssh_host_key"], "WORKER_HOST_CHANGED")
    require(len(connection.split()) == 4 and connection.split()[-1] == "22"
            and listening(22), "ACCESS_PORT")
    require((Path("/sys/class/net") / profile["interface"] / "device").is_dir(), "PRIVATE_NIC_REQUIRED")
    links = decode(run("ip", "-j", "-4", "address", "show", "dev", profile["interface"],
                       reason="PRIVATE_LINK_REQUIRED"))
    route, = decode(run("ip", "-j", "-4", "route", "get", profile["peer"], reason="PRIVATE_LINK_REQUIRED"))
    require(len(links) == 1 and "UP" in links[0]["flags"]
            and any(addr["local"] == profile["ip"] for addr in links[0]["addr_info"])
            and route["dev"] == profile["interface"] and route["prefsrc"] == profile["ip"]
            and not route.get("gateway"), "PRIVATE_LINK_REQUIRED")
    return digest(machine.encode()), digest(boot.encode())


def listening(port):
    return run("ss", "-H", "-lnt", "sport", "=", ":" + str(port))


def ssh_layout():
    # Provider Match blocks may override global policy for a particular root
    # login. Reject unknown include trees instead of approximating the effect.
    root = Path("/etc/ssh")
    includes = []
    for path in [root / "sshd_config", *sorted((root / "sshd_config.d").glob("*.conf"))]:
        content = path.read_bytes()
        regular(path, content)
        for text in content.decode().splitlines():
            line = text.partition("#")[0].strip().replace("=", " ").split()
            if not line:
                continue
            require(line[0].lower() != "match", "UNSUPPORTED_SSH")
            if line[0].lower() == "include":
                includes.append((path, line[1:]))
    require(includes == [(root / "sshd_config", ["/etc/ssh/sshd_config.d/*.conf"])], "UNSUPPORTED_SSH")


def management(profile, connection):
    source, _, local, _ = connection.split()
    for account in ("root", "ops"):
        context = f"user={account},host={source},addr={source},laddr={local},lport=22"
        effective = set(run("/usr/sbin/sshd", "-T", "-C", context, reason="SSH_DRIFT").splitlines())
        require({"passwordauthentication no", "permitrootlogin no", "pubkeyauthentication yes",
                 "kbdinteractiveauthentication no"}.issubset(effective), "SSH_DRIFT")
    account_keys(profile, partial=False)


def account_keys(profile, *, partial):
    try:
        account = pwd.getpwnam("ops")
    except KeyError:
        require(partial and not os.path.lexists("/home/ops"), "ADMIN_DRIFT")
        return
    home = Path("/home/ops")
    require(account.pw_uid >= 1000 and account.pw_dir == str(home)
            and not home.is_symlink() and home.stat().st_uid == account.pw_uid, "ADMIN_DRIFT")
    folder = home / ".ssh"
    keys = folder / "authorized_keys"
    if partial and not os.path.lexists(keys):
        require(not folder.is_symlink(), "ADMIN_DRIFT")
        return
    for path in (folder, keys):
        info = path.lstat()
        require(info.st_uid == account.pw_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode),
                "ADMIN_DRIFT")
    require(keys.is_file() and keys.stat().st_size <= 4096 and keys.stat().st_nlink == 1, "ADMIN_DRIFT")
    actual = set(keys.read_text().splitlines())
    expected = {profile["admin_key"], profile["human_key"]}
    require(actual <= expected if partial else actual == expected, "ADMIN_DRIFT")


def check_listeners(profile):
    """Only Debian's stock resolver may own a wildcard LLMNR socket."""
    for proto, ports in (("-lntp", (":22",)), ("-lnup", (":68", ":546"))):
        for line in run("ss", "-H", proto).splitlines():
            fields = line.split()
            require(len(fields) >= 5, "EXTRA_LISTENER")
            addr = fields[3]
            if addr.endswith(ports) or addr.startswith(("127.", "[::1]:")):
                continue
            require(model.system(profile) == "debian-13-amd64"
                    and addr in ("0.0.0.0:5355", "[::]:5355") and len(fields) == 6, "EXTRA_LISTENER")
            owner = re.fullmatch(r'users:\(\("systemd-resolve",pid=([1-9][0-9]*),fd=[0-9]+\)\)', fields[5])
            require(owner and owner[1] == run("systemctl", "show", "-p", "MainPID", "--value",
                                               "systemd-resolved.service", reason="EXTRA_LISTENER")
                    and os.readlink(f"/proc/{owner[1]}/exe") == "/usr/lib/systemd/systemd-resolved",
                    "EXTRA_LISTENER")


def clean(profile, stage, resume):
    require(worker_filter.exclusive_filter(), "EXISTING_FILTER")
    require(not any(os.path.lexists(path) for path in
                    ("/data/coolify", "/usr/bin/podman", "/usr/sbin/haproxy", "/etc/caddy", "/etc/kubernetes")),
            "DEDICATED_HOST_REQUIRED")
    if stage == "prepare" and not resume:
        require(not os.path.lexists("/home/ops") and not os.path.lexists("/etc/sudoers.d/90-solo-vps-ops"),
                "DEDICATED_HOST_REQUIRED")
        try:
            pwd.getpwnam("ops")
        except KeyError:
            pass
        else:
            raise Stop("DEDICATED_HOST_REQUIRED")
    else:
        account_keys(profile, partial=stage == "prepare")
    for name in os.listdir("/sys/class/net"):
        if name == "docker0" or name.startswith("br-"):
            require(stage == "secure" and resume and (Path("/sys/class/net") / name / "bridge").is_dir(),
                    "FOREIGN_INTERFACE")
    if stage == "secure" and resume:
        for path, content in locations(profile):
            if os.path.lexists(path):
                regular(path, content)
        if BASE.exists():
            with guide.directory(BASE) as fd:
                require(set(os.listdir(fd)) <= {"sshd_config", "inbound.nft", "panel.pub"}, "CONFIG_DRIFT")
        if Path("/usr/bin/docker").exists():
            # No daemon means that emptiness cannot be proved. Keep the claim.
            require(run("systemctl", "is-active", "docker", reason="CHECK_DOCKER_INSTALL") == "active",
                    "CHECK_DOCKER_INSTALL")
            empty(profile)
        if Path("/usr/sbin/nft").exists() and "table inet solo_worker" in run("nft", "list", "tables").splitlines():
            policy(profile)
        return
    require(not any(os.path.lexists(path) for path in
                    (BASE, GUIDE, DROPIN, UNITS / FILTER, UNITS / DEPLOY, "/var/lib/docker", "/var/lib/containerd",
                     "/usr/bin/docker", "/etc/docker", "/run/docker.sock", "/snap/bin/docker",
                     "/etc/ssh/sshd_config.d/00-solo-vps-hardening.conf")), "DEDICATED_HOST_REQUIRED")
    require(not listening(profile["port"]), "ACCESS_PORT")
    check_listeners(profile)
    if Path("/usr/sbin/nft").is_file():
        require(not run("nft", "list", "tables"), "EXISTING_FILTER")


def policy(profile):
    require(worker_filter.exclusive_filter(), "EXISTING_FILTER")
    require(worker_filter.matches(model.filter_rules(profile).encode()), "FILTER_DRIFT")


def unit(name, active=None):
    try:
        state = worker_filter.unit_state(name)
    except subprocess.SubprocessError:
        raise Stop("SERVICE_DRIFT") from None
    require(worker_filter.approved(name, state), "SERVICE_DRIFT")
    if active is not None:
        require(state.get("UnitFileState") == ("enabled" if active else "disabled")
                and state.get("ActiveState") == ("active" if active else "inactive"), "SERVICE_DRIFT")


def empty(profile):
    require(not run("docker", "ps", "-aq") and not run("docker", "volume", "ls", "-q"), "WORKER_BUSY")
    quiet(profile)


def quiet(profile):
    require(not run("ss", "-Hnt", "sport", "=", ":" + str(profile["port"])), "DEPLOY_SESSION_ACTIVE")


def managed(profile, phase, connection):
    retired = phase == "RETIRED"
    enabled = phase == "READY"
    for path, expected in locations(profile):
        if retired and path == BASE / "panel.pub":
            require(not os.path.lexists(path), "DEPLOY_KEY_PRESENT")
        else:
            regular(path, expected)
    unit(FILTER, True)
    unit(DEPLOY, enabled)
    policy(profile)
    require(run("systemctl", "is-active", "docker") == "active"
            and FILTER in run("systemctl", "show", "-p", "Requires", "--value", "docker").split()
            and FILTER in run("systemctl", "show", "-p", "After", "--value", "docker").split()
            and run("systemctl", "show", "-p", "NeedDaemonReload", "--value", "docker") == "no",
            "SERVICE_DRIFT")
    management(profile, connection)
    endpoints = [line.split()[3] for line in listening(profile["port"]).splitlines()]
    require(endpoints == ([] if not enabled else [profile["ip"] + ":" + str(profile["port"])]), "LISTENER_DRIFT")
    if retired:
        empty(profile)
    elif not enabled:
        quiet(profile)
    require(guide.inspect().get("role") == "worker", "GUIDE_CONFLICT")
    docker = run("docker", "version", "--format", "{{.Server.Version}}")
    compose = run("docker", "compose", "version", "--short")
    require(all(re.fullmatch(r"[v0-9][a-zA-Z0-9.+~-]{0,63}", s) for s in (docker, compose)), "DOCKER_VERSION")
    return {"docker": docker, "compose": compose, "panel_access": "REVOKED" if retired else "PRIVATE_LISTENER" if enabled else "PAUSED",
            "panel_registration": "UNKNOWN", "backup": "UNKNOWN",
            "containers": len(run("docker", "ps", "-aq").splitlines()),
            "reboot_required": Path("/var/run/reboot-required").exists(),
            "pointer_warning": guide.pointer_conflict("ops")}


def orphan(fd, guard, membership, machine):
    # A crash in the very short link->rename interval can leave a complete
    # candidate. It never authorizes an effect. Bind it to the prior receipt
    # and validate it before allowing a new approved writer to discard it.
    extras = set(os.listdir(fd)) - {RESERVATION.name, "." + RESERVATION.name + ".lock"}
    if not extras:
        return None
    require(len(extras) == 1, "OPERATION_CONFLICT")
    name, = extras
    require(re.fullmatch(r"\.worker-[a-f0-9]{64}\.next", name), "OPERATION_CONFLICT")
    old = guard.read_private(fd, RESERVATION.name, 0)
    raw = guard.read_private(fd, name, 0)
    require(old and raw and name == ".worker-" + digest(old + b"\0" + raw) + ".next", "OPERATION_CONFLICT")
    model.record(decode(raw), membership, machine)
    return name


def persist(fd, guard, ticket):
    name = RESERVATION.name
    old = guard.read_private(fd, name, 0)
    previous = orphan(fd, guard, ticket["membership"], ticket["machine"])
    if previous:
        os.unlink(previous, dir_fd=fd)
        os.fsync(fd)
    raw = guard.encode_json(ticket)
    with os.fdopen(os.open(".", os.O_WRONLY | os.O_TMPFILE, 0o600, dir_fd=fd), "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fchmod(stream.fileno(), 0o600)
        os.fsync(stream.fileno())
        link = ".worker-" + digest(old + b"\0" + raw) + ".next" if old else name
        os.link("/proc/self/fd/" + str(stream.fileno()), link, dst_dir_fd=fd, follow_symlinks=True)
        if old:
            os.replace(link, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)


def dispatch(req, connection, guard):
    profile = model.validate(req["profile"], req["lab"])
    membership = digest(encode(profile))
    machine, boot = identity(profile, connection)
    ssh_layout()
    action, stage, code = req["action"], req["stage"], req["code"]
    require(action in ("show", "claim", "finish") and HEX.fullmatch(code))
    path = RESERVATION

    def handle(fd, ticket):
        phase = model.record(ticket, membership, machine)
        pending = ticket and ticket["pending"]
        result = {"phase": phase, "pending": pending and pending["stage"],
                  "node": profile["name"], "cluster": profile["cluster"], "live_probe": True,
                  **guide.reference()}
        bootstrap = None
        if stage in ("prepare", "secure") and phase in ("FRESH", "PREPARED"):
            bootstrap = req.get("bootstrap")
            require(isinstance(bootstrap, str) and HEX.fullmatch(bootstrap)
                    and (ticket is None or bootstrap == ticket["seal"]), "BOOTSTRAP_KEY")
        if action == "finish":
            require(pending == {"stage": stage, "code": code, "boot": boot, "owner": req["owner"]},
                    "CLAIM_MISMATCH")
            after = model.STAGES[stage][1]
            if after == "PREPARED":
                account_keys(profile, partial=False)
            if after in ("READY", "PAUSED", "RETIRED"):
                if stage == "secure":
                    guide.publish("worker", "ops")
                result.update(managed(profile, after, connection))
                ticket["seal"] = digest(encode([model.files(profile), after]))
            ticket.update(phase=after, pending=None, generation=ticket["generation"] + 1)
            persist(fd, guard, ticket)
            return dict(result, phase=after, reason_code=after, pending=None, changes=1)
        if stage == "status" and pending:
            return dict(result, reason_code="OPERATION_PENDING", exit_code=2, restart_needed=boot == pending["boot"])
        if not pending and phase == "PREPARED":
            account_keys(profile, partial=False)
        if not pending and phase in ("READY", "PAUSED", "RETIRED"):
            require(ticket["seal"] == digest(encode([model.files(profile), phase])), "PROFILE_CHANGED")
            result.update(managed(profile, phase, connection))
        if stage == "status":
            return dict(result, reason_code=phase, changes=0)
        op = model.transition(stage, phase, pending, boot, code)
        plan = model.approval(profile, stage, machine, boot, ticket, code, bootstrap)
        if op == "NO_OP":
            return dict(result, reason_code=op, changes=0, plan_id=plan)
        if stage in ("prepare", "secure"):
            clean(profile, stage, bool(pending))
        if stage == "retire":
            empty(profile)
        if stage == "pause":
            quiet(profile)
        if pending and stage in ("pause", "unpause", "retire"):
            # A retry may complete a service transition, never replace its inputs.
            for path_item, content in locations(profile):
                if stage != "retire" or path_item != BASE / "panel.pub" or os.path.lexists(path_item):
                    regular(path_item, content)
            unit(FILTER, True)
            unit(DEPLOY)
            policy(profile)
            management(profile, connection)
        guide.preflight("worker")
        if action == "show":
            return dict(result, reason_code=op, changes=1, plan_id=plan)
        require(plan == req["approval"], "PLAN_CHANGED")
        require(HEX.fullmatch(req["owner"]), "CLAIM_MISMATCH")
        item = ticket or dict(schema=model.FORMAT, membership=membership, machine=machine, phase=phase, seal=bootstrap, generation=0)
        item["pending"] = dict(stage=stage, boot=boot, code=code, owner=req["owner"])
        persist(fd, guard, item)
        return dict(result, reason_code="CLAIMED", changes=1)

    if action == "show":
        # Before the first durable claim an interrupted mkdir is harmless.
        # Reading a plan must never create a lock or repair prior state.
        root_path = path.parent.parent
        if not os.path.lexists(root_path):
            return handle(None, None)
        with guard.directory(root_path, 0) as root:
            if not os.listdir(root):
                return handle(None, None)
            if set(os.listdir(root)) == {path.parent.name}:
                with guard.directory(path.parent.name, 0, parent_fd=root, require_mode=0o700) as fd:
                    if not os.listdir(fd):
                        return handle(None, None)
    create = action == "claim" and stage == "prepare"
    with guard._reservation_directory(path, 0, create=create) as (root, fd):
        with guard._reservation_lock(fd, path.name, 0, exclusive=action != "show", create=create):
            orphan(fd, guard, membership, machine)
            ticket = guard.read_private_json(fd, path.name, 0)
            if not ticket:
                require(ticket is None and not guard._exists(fd, path.name)
                        and set(os.listdir(root)) == {path.parent.name}, "OPERATION_CONFLICT")
            return handle(fd, ticket)


def main(req, connection, guard):
    try:
        result = dispatch(req, connection, guard)
    except guard.GuardError:
        result = dict(reason_code="OPERATION_CONFLICT", exit_code=2)
    except guide.Conflict:
        result = dict(reason_code="GUIDE_CONFLICT", exit_code=2)
    except Stop as error:
        result = dict(reason_code=str(error), exit_code=2)
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError, subprocess.SubprocessError):
        result = dict(reason_code="UNVERIFIED_WORKER", exit_code=2)
    print(encode(result).decode(), end="")
