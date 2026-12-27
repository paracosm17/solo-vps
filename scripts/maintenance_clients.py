"""Reconcile the two qualified Docker socket bind mounts on a guided host."""
import json
import os
from pathlib import Path
import re
import stat
import time

from scripts import stable_host as host
from scripts.existing_common import HEX, Stop, digest, encode, require

PROXY = "coolify-proxy"
SENSOR = "coolify-sentinel"
SERVICES = (PROXY, SENSOR)
BOOT = Path("/proc/sys/kernel/random/boot_id")
SOCKET = "/run/docker.sock"
BIND = "/var/run/docker.sock"


def socket_id(info):
    require(stat.S_ISSOCK(info.st_mode), "SOCKET_TYPE")
    return [info.st_dev, info.st_ino]


def mounted(pid):
    # Do not resolve a container-controlled absolute symlink such as /var/run
    # relative to the host root. Only accept the actual /run mount in the guest.
    proc = Path("/proc") / str(pid)
    require(sum(line.split()[4] == SOCKET for line in (proc / "mountinfo").read_text().splitlines()) == 1,
            "SOCKET_TARGET")
    fd = os.open(proc / "root/run", os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return socket_id(os.stat("docker.sock", dir_fd=fd, follow_symlinks=False))
    finally:
        os.close(fd)


def daemon():
    value = host.run("/usr/bin/systemctl", "show", "docker.service", "-p", "InvocationID", "--value")
    require(re.fullmatch("[a-f0-9]{32}", value) and int(value, 16), "DOCKER_GENERATION")
    sock = socket_id(os.lstat(SOCKET))
    require(os.path.realpath(BIND) == SOCKET and sock == socket_id(os.stat(BIND)), "SOCKET_TARGET")
    return dict(invocation=value, socket=sock, boot=BOOT.read_text().strip())


def consumer(row, current):
    mounts = []
    for item in row["mounts"]:
        if item["Type"] != "bind":
            continue
        source = item["Source"]
        require(source.startswith("/"), "CHECK_BINDS")
        path = Path(source).resolve(strict=True)
        if path in Path(SOCKET).parents:
            raise Stop("UNSUPPORTED_SOCKET_CLIENT")
        info = path.stat()
        if (path == Path(SOCKET) or (stat.S_ISSOCK(info.st_mode) and socket_id(info) == current)
                or item["Destination"] in (BIND, SOCKET)):
            mounts.append((source, item["Destination"], item["RW"]))
    if row["name"] not in SERVICES:
        require(not mounts, "UNSUPPORTED_SOCKET_CLIENT")
        return None
    require(mounts == [(BIND, BIND, row["name"] == SENSOR)], "SOCKET_TARGET")
    return dict(id=row["id"], image=row["image"], pid=row["pid"], started=row["started"],
                socket=mounted(row["pid"]))


def rows():
    ids = sorted(host.docker("ps", "-q", "--no-trunc").splitlines())
    require(0 < len(ids) <= 256 and all(HEX.fullmatch(k) for k in ids), "CHECK_WORKLOADS")
    fmt = "{{.Id}}|{{.Name}}|{{.Image}}|{{.State.Pid}}|{{.State.StartedAt}}|{{json .Mounts}}"
    values = host.docker("container", "inspect", "-f", fmt, *ids).splitlines()
    require(len(values) == len(ids), "CHECK_WORKLOADS")
    records = []
    for key, line in zip(ids, values):
        ref, name, image, pid, started, mounts = line.split("|", 5)
        require(ref == key and name.startswith("/") and re.fullmatch("sha256:[a-f0-9]{64}", image)
                and pid.isdigit() and int(pid) > 1 and re.fullmatch("[0-9:.TZ-]+", started), "CHECK_WORKLOADS")
        records.append(dict(id=ref, name=name[1:], image=image, pid=int(pid),
                            started=started, mounts=sorted(json.loads(mounts) or [], key=lambda item: item["Destination"])))
    return records


def observe():
    epoch = daemon()
    seen = rows()
    clients, others = {}, []
    for row in seen:
        client = consumer(row, epoch["socket"])
        if client is None:
            others.append(row)
        else:
            require(row["name"] not in clients, "CHECK_WORKLOADS")
            clients[row["name"]] = client
    require(set(clients) == set(SERVICES) and seen == rows() and epoch == daemon(), "WORKLOAD_DRIFT")
    return dict(daemon=epoch, clients=clients, others=digest(encode(others)))


def aligned(view):
    require(all(row["socket"] == view["daemon"]["socket"] for row in view["clients"].values()),
            "STALE_DOCKER_SOCKET")
    return view


def database(sql):
    return host.docker("exec", "coolify-db", "sh", "-ec",
                       'exec psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
                       "maintenance", sql)


def timestamp():
    raw = database("SELECT (extract(epoch FROM clock_timestamp())*1000000)::bigint")
    require(re.fullmatch("[0-9]{16,17}", raw), "CHECK_SERVER_CLOCK")
    return int(raw)


def quiet():
    try:
        host.check_queue()
    except host.Blocked as problem:
        # check_queue verifies channel and deployment queue before heartbeat.
        if str(problem) != "SENTINEL_STALE":
            raise


def confirm_proxy(session):
    host.setup_host.check_dashboard(session["domain"], session["host"])


def sensor_floor():
    values = database("SELECT (extract(epoch FROM clock_timestamp())*1000000)::bigint, "
                      "(extract(epoch FROM sentinel_updated_at)*1000000)::bigint "
                      "FROM servers WHERE id=0").split("|")
    require(len(values) == 2 and all(re.fullmatch("[0-9]{16,17}", v) for v in values),
            "CHECK_SERVER_CLOCK")
    clock, previous = map(int, values)
    require(previous <= clock, "CHECK_SERVER_CLOCK")
    return dict(clock=clock, previous=previous)


def confirm_sensor(since):
    require(type(since) is int and 10**15 <= since < 10**17, "CHECK_SERVER_CLOCK")
    require(host.docker("exec", SENSOR, "curl", "-qfsS", "--max-time", "5", "--noproxy", "*",
                        "--unix-socket", BIND, "http://localhost/_ping") == "OK", "STALE_DOCKER_SOCKET")
    count = database("SELECT count(*) FROM servers WHERE id=0 AND sentinel_updated_at <= clock_timestamp() "
                     "AND (extract(epoch FROM sentinel_updated_at)*1000000)::bigint > " + str(since))
    require(count == "1", "SENTINEL_STALE")


def check_state(state):
    require(isinstance(state, dict) and set(state) == {"daemon", "attempts", "observed", "seen"}
            and isinstance(state["attempts"], dict) and set(state["attempts"]).issubset(SERVICES)
            and all(type(v) is int and 10**15 <= v < 10**17
                    for v in (state["observed"], *state["attempts"].values())), "JOURNAL_INVALID")
    seen = state["seen"]
    require(isinstance(seen, dict) and set(seen) in (set(), {PROXY}, set(SERVICES)), "JOURNAL_INVALID")
    for name, witness in seen.items():
        require(isinstance(witness, dict) and set(witness) == {"pid", "started", "floor"}
                and type(witness["pid"]) is int and witness["pid"] > 1 and witness["started"], "JOURNAL_INVALID")
        floor = witness["floor"]
        if name == SENSOR:
            require(isinstance(floor, dict) and set(floor) == {"clock", "previous"}
                    and type(floor["clock"]) is int and type(floor["previous"]) is int
                    and 10**15 <= floor["previous"] <= floor["clock"] < 10**17, "JOURNAL_INVALID")
        else:
            require(floor is None, "JOURNAL_INVALID")
    data = state["daemon"]
    require(isinstance(data, dict) and set(data) == {"boot", "invocation", "socket"}
            and re.fullmatch("[a-f0-9-]{36}", data["boot"]) and re.fullmatch("[a-f0-9]{32}", data["invocation"])
            and isinstance(data["socket"], list) and len(data["socket"]) == 2
            and all(type(v) is int and v > 0 for v in data["socket"]), "JOURNAL_INVALID")


def validate(original, state, current):
    """Accept a new socket only on this boot, in this exact set of containers."""
    check_state(state)
    epoch = state["daemon"]
    require(epoch == current["daemon"] and epoch["boot"] == original["daemon"]["boot"]
            and original["others"] == current["others"], "WORKLOAD_DRIFT")
    for name in SERVICES:
        old = original["clients"][name]
        row = current["clients"][name]
        require(row["id"] == old["id"] and row["image"] == old["image"], "WORKLOAD_DRIFT")
        if name in state["seen"]:
            witness = state["seen"][name]
            require(row["pid"] == witness["pid"] and row["started"] == witness["started"]
                    and row["socket"] == epoch["socket"], "CLIENT_DRIFT")
        if name in state["attempts"]:
            require(row["started"] != old["started"] and row["socket"] == epoch["socket"],
                    "RECONNECT_UNCERTAIN")
        else:
            require(row == old, "WORKLOAD_DRIFT")


def verify(origin, state):
    check_state(state)
    require(set(state["seen"]) == set(SERVICES), "RECONNECT_UNCERTAIN")
    validate(origin, state, aligned(observe()))
    confirm_sensor(state["seen"][SENSOR]["floor"]["clock"])
    validate(origin, state, aligned(observe()))


def restart(identifier):
    require(HEX.fullmatch(identifier), "CHECK_WORKLOADS")
    require(host.docker("restart", identifier, timeout=90) == identifier, "RECONNECT_UNCERTAIN")


def ready(action):
    for count in range(31):
        try:
            action()
            return
        except (Stop, host.Blocked, host.setup_host.Stop) as failure:
            if count == 30 or str(failure) not in ("SENTINEL_STALE", "HTTPS_PENDING", "HOST_COMMAND_FAILED"):
                raise
            time.sleep(4)


def reconcile(session, origin, state, persist):
    """Only the package transaction may call this, after checking installed versions."""
    now = observe()
    if state is None:
        state = dict(daemon=now["daemon"], attempts={}, seen={}, observed=timestamp())
        validate(origin, state, now)
        persist(state)
    validate(origin, state, now)
    for name in SERVICES:
        view = observe()
        validate(origin, state, view)
        client = view["clients"][name]
        if client["socket"] != state["daemon"]["socket"]:
            require(name not in state["attempts"], "RECONNECT_UNCERTAIN")
            quiet()
            if name == SENSOR:
                confirm_proxy(session)
            before = timestamp()
            state = dict(state, attempts=dict(state["attempts"], **{name: before}))
            persist(state)
            # A crash or a lost reply from this point permits observation only
            # for this ID. Never submit another restart on its behalf.
            quiet()
            require(observe() == view, "WORKLOAD_DRIFT")
            restart(client["id"])
            validate(origin, state, observe())
        if name not in state["seen"]:
            latest = observe()
            validate(origin, state, latest)
            row = latest["clients"][name]
            require(row["socket"] == state["daemon"]["socket"], "RECONNECT_UNCERTAIN")
            # Take the heartbeat floor AFTER observing the attached process,
            # including when the controller missed the restart reply.
            floor = sensor_floor() if name == SENSOR else None
            witness = dict(pid=row["pid"], started=row["started"], floor=floor)
            state = dict(state, seen=dict(state["seen"], **{name: witness}))
            validate(origin, state, observe())
            persist(state)
        if name == PROXY:
            ready(lambda: confirm_proxy(session))
        else:
            ready(lambda: confirm_sensor(state["seen"][SENSOR]["floor"]["clock"]))
    verify(origin, state)
