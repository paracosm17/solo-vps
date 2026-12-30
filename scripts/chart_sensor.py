"""A dedicated sensor on an independent Linux machine. No server socket or cloud client."""
from contextlib import contextmanager
import fcntl
import grp
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile
import time

from metrics import series
from scripts import chart_probe
from scripts.chart_service import FILES, installed_binding, platform_release, protected, sync, write_file
from scripts.existing_common import Stop, decode, digest, encode, publish, read, require, save

NAME = "solo-vps-sensor"
BASE = Path("/opt") / NAME
UNIT = Path("/etc/systemd/system") / (NAME + ".service")
STATE = Path("/var/lib") / NAME
RUNTIME = Path("/run") / NAME
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent", "SYSTEMD_PAGER": ""}
FOREIGN = ("/etc/solo-vps-worker", "/var/lib/solo-vps/operation-guard", "/etc/solo-vps",
           "/data/coolify", "/run/docker.sock", "/usr/bin/docker", "/usr/local/bin/docker")


def unit(kit):
    return f"""[Unit]
Description=Solo VPS CPU / RAM
After=network-online.target
Wants=network-online.target

[Service]
Type=exec
DynamicUser=yes
User={NAME}
StateDirectory={NAME}
StateDirectoryMode=0700
RuntimeDirectory={NAME}
RuntimeDirectoryMode=0700
LoadCredential=ingest:{BASE}/private/ingest
ExecStart=/usr/bin/python3 -IBu {BASE}/sensor.py {kit['node']} {kit['site']}
Restart=on-failure
RestartSec=30
UMask=0077
NoNewPrivileges=yes
PrivateDevices=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
ProtectProc=invisible
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
RestrictNamespaces=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
LockPersonality=yes
MemoryMax=80M
TasksMax=6
CPUQuota=10%
SystemCallFilter=~@mount @reboot @swap @privileged

[Install]
WantedBy=multi-user.target
""".encode()


def system(*args):
    result = subprocess.run(["/usr/bin/systemctl", "--no-ask-password", *args], capture_output=True,
                            env=ENV, timeout=40)
    require(not result.returncode, "CHECK_SYSTEMD")
    return result.stdout.decode().strip()


def properties():
    fields = ("FragmentPath", "DropInPaths", "NeedDaemonReload", "LoadState", "ActiveState",
              "SubState", "UnitFileState", "MainPID", "NRestarts", "Id", "User", "DynamicUser", "InvocationID")
    raw = system("show", UNIT.name, "--property=" + ",".join(fields))
    values = dict(line.split("=", 1) for line in raw.splitlines())
    require(set(values) == set(fields) and values["Id"] == UNIT.name, "CHECK_SYSTEMD")
    return values


def independent():
    platform_release()
    require(not any(os.path.lexists(p) for p in FOREIGN), "INDEPENDENT_HOST_REQUIRED")
    protected(BASE.parent)
    protected(UNIT.parent)


def pristine():
    require(not any(os.path.lexists(p) for p in (BASE, STATE, STATE.parent / "private" / NAME, RUNTIME, UNIT,
            UNIT.with_suffix(".service.d"), UNIT.parent / "multi-user.target.wants" / UNIT.name)),
            "INSPECT_INSTALL")
    unassigned()
    row = properties()
    require(row["LoadState"] == "not-found" and not row["FragmentPath"] and not row["DropInPaths"]
            and row["ActiveState"] == "inactive", "SERVICE_DRIFT")


def unassigned():
    # DynamicUser would silently reuse a static account with the same name.
    for lookup in (pwd.getpwnam, grp.getgrnam):
        try:
            lookup(NAME)
        except KeyError:
            continue
        raise Stop("USER_CONFLICT")


def process(row):
    try:
        user = pwd.getpwnam(NAME)
        fields = Path("/proc", row["MainPID"], "status").read_text("ascii").splitlines()
        values = {key: value.split() for key, _, value in (line.partition(":") for line in fields)}
        require(user.pw_uid > 0 and user.pw_gid > 0 and values["Uid"] == [str(user.pw_uid)] * 4
                and values["Gid"] == [str(user.pw_gid)] * 4 and values["NoNewPrivs"] == ["1"]
                and int(values["CapEff"][0], 16) == 0, "CHECK_COLLECTOR")
    except (KeyError, OSError, IndexError):
        raise Stop("CHECK_COLLECTOR") from None


def fixed(path, data):
    try:
        st = path.lstat()
    except FileNotFoundError:
        raise Stop("INSPECT_UNIT" if path == UNIT else "SENSOR_FILES") from None
    require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o444
            and st.st_uid == st.st_gid == 0 and st.st_nlink == 1 and st.st_size == len(data)
            and path.read_bytes() == data, "SENSOR_FILES")


def payload():
    return {name: (FILES / name).read_bytes() for name in ("sensor.py", "series.py")}


def effective(kit, ticket, *, running):
    independent()
    protected(BASE)
    require(set(os.listdir(BASE)) == {"sensor.py", "series.py", "private"}
            and read(BASE / "private/intent") == encode(ticket)
            and read(BASE / "private/ingest") == bytes.fromhex(kit["ingest"]), "SENSOR_FILES")
    for name, data in payload().items():
        fixed(BASE / name, data)
    fixed(UNIT, unit(kit))
    row = properties()
    require(row["LoadState"] == "loaded" and row["FragmentPath"] == str(UNIT)
            and row["NeedDaemonReload"] == "no" and not row["DropInPaths"] and row["User"] == NAME
            and row["DynamicUser"] == "yes", "SERVICE_DRIFT")
    if running:
        require(row["UnitFileState"] == "enabled" and row["ActiveState"] == "active"
                and row["SubState"] == "running" and row["MainPID"].isdecimal()
                and int(row["MainPID"]) > 1, "CHECK_COLLECTOR")
        process(row)
    else:
        require(row["ActiveState"] == "inactive" and row["MainPID"] == "0", "SERVICE_DRIFT")
    return row


def install(kit, ticket, recheck):
    with tempfile.TemporaryDirectory(dir=BASE.parent) as temp:
        stage = Path(temp) / NAME
        stage.mkdir(mode=0o700)
        (stage / "private").mkdir(mode=0o700)
        save(stage / "private/intent", encode(ticket))
        save(stage / "private/ingest", bytes.fromhex(kit["ingest"]))
        for name, content in payload().items():
            write_file(stage / name, content)
        stage.chmod(0o755)
        sync(stage)
        recheck()
        independent()
        pristine()
        publish(stage, BASE)
        sync(BASE.parent)
    with tempfile.TemporaryDirectory(dir=UNIT.parent) as temp:
        path = Path(temp) / UNIT.name
        write_file(path, unit(kit))
        publish(path, UNIT)
        sync(UNIT.parent)
    system("daemon-reload")
    effective(kit, ticket, running=False)
    unassigned()
    system("enable", UNIT.name)
    recheck()
    require(effective(kit, ticket, running=False)["UnitFileState"] == "enabled", "CHECK_SYSTEMD")
    unassigned()
    system("start", UNIT.name)


@contextmanager
def host_lock():
    fd = os.open(BASE.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("OPERATION_ACTIVE") from None
        yield
    finally:
        os.close(fd)


def sample_id(row, after):
    uid = pwd.getpwnam(NAME).pw_uid
    require(uid > 0 and series.GENERATION.fullmatch(row["InvocationID"]), "CHECK_COLLECTOR")
    path = RUNTIME / "sample"
    try:
        folder = RUNTIME.lstat()
        require(stat.S_ISDIR(folder.st_mode) and folder.st_uid == uid and stat.S_IMODE(folder.st_mode) == 0o700,
                "SENSOR_FILES")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_size <= 256 and info.st_nlink in (0, 1), "SENSOR_FILES")
        sample = series.decode(stream.read(257))
    point = sample["point"]
    series.validate([point], series.now())
    require(point[3] == "proc" and sample["invocation"] == row["InvocationID"], "CHECK_COLLECTOR")
    return series.digest(series.encode(point)) if point[0] > after else None


def sensor(kit, binding, action, approval, recheck):
    with host_lock():
        independent()
        new = not os.path.lexists(BASE)
        if new:
            pristine()
            require(action != "status", "NOT_INSTALLED")
            ticket = dict(binding, unit=digest(unit(kit)))
        else:
            protected(BASE)
            require(os.path.lexists(BASE / "private/intent"), "INSPECT_INSTALL")
            ticket = decode(read(BASE / "private/intent"))
            expected = installed_binding(binding, ticket)
            require(encode(ticket) == encode(dict(expected, boot=ticket["boot"], unit=digest(unit(kit)))),
                    "INSPECT_INSTALL")
            effective(kit, ticket, running=True)
        key = digest(encode(ticket))
        require(action != "apply" or approval == key, "PLAN_CHANGED")
        chart_probe.probe(kit)
        start = series.now()
        recheck()
        if new:
            if action == "plan":
                return dict(reason_code="INSTALL_SENSOR", plan_id=key, changes=1,
                            node=kit["node"], site=kit["site"], inbound_ports=0, live_probe=True)
            require(action == "apply" and approval == key, "PLAN_CHANGED")
            install(kit, ticket, recheck)
        initial = effective(kit, ticket, running=True)
        deadline = time.monotonic() + (115 if new else 65)
        sample = None
        while True:
            sample = sample or sample_id(initial, start)
            if sample:
                latest = chart_probe.report(kit, sample)
                if latest[0] >= 3 and latest[2]:
                    break
            require(properties() == initial, "SENSOR_CHANGED")
            require(time.monotonic() < deadline, "CHECK_DELIVERY")
            time.sleep(6)
        require(effective(kit, ticket, running=True) == initial, "SENSOR_CHANGED")
        recheck()
        return dict(reason_code="SENSOR_READY" if new else ("SENDING" if action == "status" else "NO_OP"),
                    plan_id=key, node=kit["node"], recent=latest[0], latest_ms=latest[1], live_probe=True,
                    changes=int(new), inbound_ports=0, offsite="UNCHECKED")
