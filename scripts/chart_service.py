"""Install the fixed viewer payload into a new, private directory on a guided host."""
from contextlib import contextmanager
import grp
import os
from pathlib import Path
import platform
import pwd
import re
import socket
import stat
import subprocess
import tempfile
import time

import yaml

from metrics import series
from scripts import chart_local as local, chart_probe, maintenance_host, setup_host
from scripts.existing_common import (HEX, Stop, decode, digest, encode, private_dir, publish, read, require, save)
from scripts.portable_init import protected, sync

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "metrics"
BASE = Path("/opt/solo-vps-charts")
HELD = Path("/opt/solo-vps-chart-holds")
BINARY = "python@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017"
PAYLOAD = ("series.py", "receiver.py", "view/index.html", "view/charts.css", "view/charts.js")
SEM = maintenance_host.reservation
IMAGE = "docker.io/library/" + BINARY
# Both published 2.1 tags shipped the same code. These identifiers allow
# readback of a complete Ubuntu pair only, never dispatch or reconciliation.
LEGACY_CODES = {"sensor": "52a197a481c76e0da13f7c03e8722817a0398cc496636b079b3257e674cf39c4",
                "viewer": "79ea05bdfbce8ed47369c4682fcca05488aae348bd4bb60522e7c3fc84455aa2"}


def workload(node, site, uid):
    require(series.NODE.fullmatch(node) and series.endpoint(site) and type(uid) is int
            and 60001 <= uid <= 60064, "BAD_PROFILE")
    name = "solo-charts-" + node
    base = BASE / node
    volumes = []
    for src, dest in (("app", "/app"), ("state", "/state"), ("keys", "/run/charts")):
        volumes.append(dict(type="bind", source=str(base / src), target=dest,
                            read_only=src != "state", bind={"create_host_path": False}))
    probe = ("import http.client as h,sys; c=h.HTTPConnection('127.0.0.1',8076,timeout=3); "
             "c.request('GET','/health'); sys.exit(0 if c.getresponse().status==204 else 1)")
    settings = dict(image=BINARY, entrypoint=["python3", "-IBu", "/app/receiver.py", node, site],
                    user=f"{uid}:{uid}", working_dir="/app", read_only=True, init=True,
                    cap_drop=["ALL"], security_opt=["no-new-privileges:true"], pids_limit=18, mem_limit="128m",
                    cpus=0.35, restart="unless-stopped", expose=["8076"],
                    healthcheck=dict(test=["CMD", "python3", "-IB", "-c", probe], interval="30s",
                                     timeout="5s", retries=3, start_period="20s"),
                    logging={"driver": "local", "options": {"max-size": "1m", "max-file": "2"}},
                    volumes=volumes)
    return yaml.safe_dump({"services": {name: settings}}, sort_keys=False, width=1024)


def docker(*args, data=None, timeout=120):
    r = subprocess.run([*local.DOCKER, *args], input=data, capture_output=True, env=local.ENV, timeout=timeout)
    require(not r.returncode and len(r.stdout) <= 1048576, "CHECK_PANEL")
    return r.stdout


def invoke(panel, spec, mode, pin=None):
    # All application inputs travel via stdin. Neither keys nor passwords enter PHP.
    php = (FILES / "service.php").read_text("utf-8")
    require(php.startswith("<?php\n"))
    result = decode(docker("exec", "-i", panel, "php", "-d", "display_errors=0", "-d", "log_errors=0",
                           "-r", php[6:], data=encode(dict(spec, mode=mode, pin=pin)), timeout=360))
    expected = {"pin"} if mode in ("plan", "absence") else {"pin", "uuid", "effective"}
    require(set(result) == expected and HEX.fullmatch(result["pin"]), "CHECK_PANEL")
    if mode == "absence":
        require(result["pin"] == pin, "INSPECT_DISPATCH")
    elif mode != "plan":
        require(re.fullmatch("[a-z0-9]{12,64}", result["uuid"]) and result["pin"] == pin
                and HEX.fullmatch(result["effective"]), "CHECK_SERVICE")
    return result


def spec(kit, uid, admin, version):
    return dict(node=kit["node"], site=kit["site"], admin=admin, version=version,
                compose=workload(kit["node"], kit["site"], uid))


def files():
    return {name: (FILES / name).read_bytes() for name in PAYLOAD}


def service_pin(payload):
    return digest(encode({name: digest(data) for name, data in payload.items()}))


def machine():
    raw = Path("/etc/machine-id").read_bytes()
    require(re.fullmatch(rb"[a-f0-9]{32}\n?", raw) and int(raw.strip(), 16), "HOST_IDENTITY")
    return digest(raw)


def dry_inventory(omit=None):
    ids = docker("ps", "--no-trunc", "-q").decode().splitlines()
    require(0 < len(ids) <= 256 and all(HEX.fullmatch(x) for x in ids), "INVENTORY")
    rows = docker("inspect", "--type=container", "--format",
                  "{{.Id}} {{.Name}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}} "
                  '{{.State.Running}} {{with index .State "Health"}}{{.Status}}{{else}}none{{end}}',
                  *sorted(ids)).decode().splitlines()
    require(len(rows) == len(ids) and all(r.endswith((" true none", " true healthy")) for r in rows), "CHECK_HEALTH")
    result = [r for r in rows if r.split()[1] != "/" + str(omit)]
    require(len(result) == len(rows) - int(omit is not None), "INVENTORY")
    return digest(encode(result))


@contextmanager
def guided(write):
    try:
        with SEM.lease(write=write) as lease:
            hist = lease.session
            names = set(os.listdir(lease.fd))
            require({"setup.log", "setup.json", ".reservation.json.lock"} <= names
                    and not names - {"setup.log", "setup.json", ".reservation.json.lock", SEM.ACTIVE}
                    and not lease.job and not lease.operation, "GUIDED_IDLE_REQUIRED")
            registered = hist["identity"]
            release = platform_release()
            require(registered["machine"] == machine() and SEM.setup.recorded_system(registered) == release
                    and registered["manifest"] == digest(maintenance_host.host.MANIFEST.read_bytes())
                    and hist["host"] in set(map(str, setup_host.local_addresses()))
                    and setup_host.valid_domain(hist["domain"]), "WRONG_HOST")
            current = registered["coolify"]
            if lease.active:
                actual = maintenance_host.host.load_release(maintenance_host.host.MANIFEST)
                current = SEM.active_release(lease.active, hist, actual["version"], actual["artifacts"])["version"]
            require(current in ("4.7.10", "4.7.13"), "PANEL_VERSION")
            maintenance_host.no_move()
            maintenance = maintenance_host.receipt()
            require(not maintenance or maintenance["state"] in ("VERIFIED", "CANCELLED"), "MAINTENANCE_PENDING")
            host = maintenance_host.host
            active = lease.active or {}
            row = host.runtime(hist, host.image(current, active.get("digest")), active.get("image_id"))
            host.inspect_image(row["Image"], active.get("commit", host.BASE_COMMIT),
                               active.get("digest", host.BASE_DIGEST))
            yield hist, current, row["Id"]
    except (SEM.guard.GuardError, SEM.guard.GuardBusy, maintenance_host.stable.Blocked, setup_host.Stop):
        raise Stop("GUIDED_IDLE_REQUIRED") from None


def platform_release():
    arch = platform.machine()
    system = SEM.setup.target_system(platform.freedesktop_os_release(), arch)
    require(system and arch == "x86_64" and ("ubuntu" not in system or SEM.setup.debian_amd64())
            and Path("/run/systemd/system").is_dir(), "UNSUPPORTED_HOST")
    return system


def installed_binding(binding, ticket):
    require(type(ticket) is dict and isinstance(ticket.get("boot"), str), "INSPECT_INSTALL")
    if binding["schema"] == 2 and ticket.get("schema") == 1:
        require(binding["system"] in ("ubuntu-24.04-amd64", "ubuntu-26.04-amd64"), "INSPECT_INSTALL")
        previous = dict(binding, schema=1, code=LEGACY_CODES[binding["role"]])
        del previous["system"]
        return previous
    return binding


def available(uid):
    try:
        pwd.getpwuid(uid)
    except KeyError:
        try:
            grp.getgrgid(uid)
        except KeyError:
            return True
    return False


def free_uid():
    used = set()
    if os.path.lexists(BASE):
        protected(BASE)
        for node in BASE.iterdir():
            require(series.NODE.fullmatch(node.name), "INSPECT_INSTALL")
            protected(node)
            uid = (node / "state").lstat().st_uid
            require(uid not in used and 60001 <= uid <= 60064, "UID_CONFLICT")
            used.add(uid)
    for uid in range(60001, 60065):
        if uid not in used and available(uid):
            return uid
    raise Stop("UID_CONFLICT")


def write_file(path, content, mode=0o444, uid=0):
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fchown(stream.fileno(), uid, uid)
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def store(kit, user, ticket):
    # The new directory is also the durable single-dispatch marker. Never
    # recreate an application when the panel answer or the receipt goes missing.
    reviewed = files()
    require(service_pin(reviewed) == ticket["service"], "PLAN_CHANGED")
    if not os.path.lexists(BASE):
        BASE.mkdir(mode=0o755)
        BASE.chmod(0o755)
        sync(BASE.parent)
    protected(BASE)
    with tempfile.TemporaryDirectory(dir=BASE) as temp:
        slot = Path(temp) / kit["node"]
        slot.mkdir(mode=0o700)
        for name in ("app", "app/view", "keys", "state", "receipt"):
            (slot / name).mkdir(mode=0o700)
        for name, content in reviewed.items():
            write_file(slot / "app" / name, content)
        for name, value in private_files(kit).items():
            write_file(slot / "keys" / name, value, 0o400, user)
        os.chown(slot / "keys", 0, user)
        (slot / "keys").chmod(0o710)
        os.chown(slot / "state", user, user)
        save(slot / "receipt/intent", encode(ticket))
        for path in (slot / "app/view", slot / "app", slot):
            path.chmod(0o755)
        for name in ("app/view", "app", "keys", "state", "receipt", "."):
            sync(slot / name)
        publish(slot, BASE / kit["node"])
        sync(BASE)


def private_files(kit):
    return {"ingest": bytes.fromhex(kit["ingest"]), "reader.sha256": kit["reader_sha256"].encode()}


def matches(slot, kit, uid, ticket):
    protected(slot)
    protected(slot / "keys")
    keydir = (slot / "keys").lstat()
    require(keydir.st_gid == uid and stat.S_IMODE(keydir.st_mode) == 0o710, "CHECK_FILES")
    protected(slot / "app/view")
    require(read(slot / "receipt/intent") == encode(ticket)
            and set(os.listdir(slot)) == {"keys", "app", "state", "receipt"}
            and set(os.listdir(slot / "app")) == {"view", "series.py", "receiver.py"}
            and set(os.listdir(slot / "app/view")) == {"index.html", "charts.css", "charts.js"}
            and set(os.listdir(slot / "keys")) == set(private_files(kit)), "CHECK_FILES")
    state = (slot / "state").lstat()
    require(stat.S_ISDIR(state.st_mode) and stat.S_IMODE(state.st_mode) == 0o700
            and state.st_uid == state.st_gid == uid and available(uid), "UID_CONFLICT")
    reviewed = files()
    require(service_pin(reviewed) == ticket["service"], "CHECK_FILES")
    for directory, data, user, mode in (("app", reviewed, 0, 0o444), ("keys", private_files(kit), uid, 0o400)):
        for name, value in data.items():
            path = slot / directory / name
            st = path.lstat()
            require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size == len(value)
                    and st.st_uid == st.st_gid == user and stat.S_IMODE(st.st_mode) == mode
                    and path.read_bytes() == value, "CHECK_FILES")


def instance(name, profile, uid):
    item, = decode(docker("inspect", "--type=container", name))
    cfg, host, state = item["Config"], item["HostConfig"], item["State"]
    desired = next(iter(yaml.safe_load(profile["compose"])["services"].values()))
    image, = decode(docker("image", "inspect", BINARY))
    require(any(d.endswith("@" + BINARY.partition("@")[2]) for d in image["RepoDigests"])
            and image["Architecture"] == "amd64" and item["Image"] == image["Id"]
            and item["Name"] == "/" + name and cfg["User"] == f"{uid}:{uid}"
            and cfg["Entrypoint"] == desired["entrypoint"] and not cfg["Cmd"]
            and cfg["Healthcheck"]["Test"] == desired["healthcheck"]["test"]
            and not host["Privileged"] and not host["PortBindings"] and not host["CapAdd"]
            and host["CapDrop"] == ["ALL"] and host["ReadonlyRootfs"] and host["Init"]
            and host["NetworkMode"] not in ("host", "none") and not host["PidMode"]
            and host["PidsLimit"] == 18 and host["Memory"] == (128 << 20)
            and host["NanoCpus"] == 350000000 and "no-new-privileges:true" in host["SecurityOpt"]
            and state["Running"] and not item["RestartCount"], "SERVICE_DRIFT")
    require(set(item["NetworkSettings"]["Networks"]) == {name.rsplit("-", 1)[1]}, "SERVICE_NETWORK")
    require(len(item["Mounts"]) == 3 and all(m["Type"] == "bind" for m in item["Mounts"])
            and {(m["Source"], m["Destination"], m["RW"]) for m in item["Mounts"]} ==
            {(m["source"], m["target"], not m["read_only"]) for m in desired["volumes"]}, "SERVICE_DRIFT")
    require(state["Health"]["Status"] == "healthy", "SERVICE_STARTING")
    return digest(encode([item["Id"], state["StartedAt"]]))

def panel_dns(kit, hist):
    require(kit["site"] != hist["domain"], "DEDICATED_NAME_REQUIRED")
    addresses = {r[4][0] for r in socket.getaddrinfo(kit["site"], 443, type=socket.SOCK_STREAM)}
    require(addresses == {hist["host"]}, "DNS_PENDING")


def held_path(kit):
    # Keep the byte pin for each consent, but never accept a retired ingest key
    # just because someone reserialized the JSON or renamed the sensor.
    return HELD / digest(bytes.fromhex(kit["ingest"]))


def prepare(kit, hist, current, panel, binding):
    if os.path.lexists(HELD):
        private_dir(HELD)
        require(not os.path.lexists(held_path(kit)), "REPLACE_HELD_PAIR")
    panel_dns(kit, hist)
    uid = free_uid()
    profile = spec(kit, uid, hist["admin"], current)
    pin = invoke(panel, profile, "plan")["pin"]
    require(not os.path.lexists(BASE / kit["node"]), "INSPECT_INSTALL")
    return dict(binding, panel=panel, service=service_pin(files()), uid=uid, pair=pin,
                installation=hist["installation_id"], profile=digest(encode(profile)),
                inventory=dry_inventory())


def ticket_at(slot, binding, hist):
    private_dir(slot / "receipt")
    ticket = decode(read(slot / "receipt/intent"))
    expected = installed_binding(binding, ticket)
    fields = {"panel", "service", "uid", "pair", "installation", "profile", "inventory"}
    require(set(ticket) == set(expected) | fields and type(ticket["uid"]) is int
            and 60001 <= ticket["uid"] <= 60064 and all(HEX.fullmatch(ticket[f])
            for f in ("panel", "pair", "profile", "inventory"))
            and ticket["service"] == service_pin(files()) and ticket["installation"] == hist["installation_id"]
            and encode({k: ticket[k] for k in expected}) == encode(dict(expected, boot=ticket["boot"])),
            "INSPECT_INSTALL")
    return ticket


def dispatch(kit, hist, panel, profile, ticket, recheck):
    slot = BASE / kit["node"]
    store(kit, ticket["uid"], ticket)
    matches(slot, kit, ticket["uid"], ticket)
    panel_dns(kit, hist)
    require(invoke(panel, profile, "plan")["pin"] == ticket["pair"]
            and dry_inventory() == ticket["inventory"] and not any((slot / "state").iterdir())
            and set(os.listdir(slot / "receipt")) == {"intent"}, "PLAN_CHANGED")
    recheck()
    # A lost answer must never cause another create/start on this path.
    try:
        saved = invoke(panel, profile, "create", ticket["pair"])
        save(slot / "receipt/created", encode(saved))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        raise Stop("INSPECT_DISPATCH") from None
    return saved


def original_profile(kit, hist, version, ticket):
    # A reader can follow an approved Stable upgrade. Retain the original
    # profile for the identity check, including the initial version.
    for allowed in ([version, "4.7.10"] if version == "4.7.13" else [version]):
        profile = spec(kit, ticket["uid"], hist["admin"], allowed)
        if digest(encode(profile)) == ticket["profile"]:
            return profile
    raise Stop("PROFILE_CHANGED")


def ready(slot, kit, hist, version, panel, ticket, saved, wait, *, pending=False):
    uid = ticket["uid"]
    profile = original_profile(kit, hist, version, ticket)
    name = "solo-charts-" + kit["node"] + "-" + saved["uuid"]
    deadline = time.monotonic() + wait
    while True:
        try:
            marker = instance(name, profile, uid)
            recent, latest = chart_probe.probe(kit)
            break
        except Stop as err:
            if str(err) not in ("CHECK_PANEL", "SERVICE_STARTING", "CHECK_HTTPS", "CHECK_ROUTE") or time.monotonic() >= deadline:
                raise
            time.sleep(4)
    panel_dns(kit, hist)
    require(invoke(panel, profile, "check", ticket["pair"]) == saved, "PANEL_CHANGED")
    matches(slot, kit, uid, ticket)
    if pending:
        require(set(os.listdir(slot / "receipt")) == {"intent"}, "INSPECT_DISPATCH")
    else:
        require(read(slot / "receipt/created") == encode(saved), "INSPECT_DISPATCH")
    require(instance(name, profile, uid) == marker, "SERVICE_DRIFT")
    return name, recent, latest, marker


def unused(slot, kit, panel, profile, ticket):
    # A failed query is never evidence of absence. Require the same positive
    # pre-create validation, no matching Docker object, and no database.
    require(invoke(panel, profile, "absence", ticket["pair"])["pin"] == ticket["pair"], "INSPECT_DISPATCH")
    prefix = "solo-charts-" + kit["node"] + "-"
    instances = docker("ps", "-a", "--no-trunc", "--format", "{{.Names}}").decode().splitlines()
    require(instances and not any(n.startswith(prefix) for n in instances)
            and not os.listdir(slot / "state") and set(os.listdir(slot / "receipt")) == {"intent"},
            "INSPECT_DISPATCH")
    return dry_inventory()


def resolve(slot, kit, binding, hist, version, panel, ticket, action, approval, recheck, absent):
    """Separate approval. No call to create, start, stop or delete on either path."""
    require(action in ("plan", "apply"), "INSPECT_DISPATCH")
    profile = original_profile(kit, hist, version, ticket)
    panel_dns(kit, hist)
    try:
        saved = invoke(panel, profile, "check", ticket["pair"])
    except Stop as err:
        if str(err) != "CHECK_PANEL":
            raise
        try:
            marker = unused(slot, kit, panel, profile, ticket)
        except Stop:
            raise Stop("INSPECT_DISPATCH") from None
        saved = None
    if saved:
        marker = ready(slot, kit, hist, version, panel, ticket, saved, 0, pending=True)[3]
    key = digest(encode(["resolve", binding, ticket, panel, version, saved, marker]))
    recheck()
    if action == "plan":
        return dict(reason_code="RECORD_VIEWER" if saved else "HOLD_UNUSED_SLOT", changes=1,
                    plan_id=key, node=kit["node"], deploy=False, live_probe=True)
    require(approval == key, "PLAN_CHANGED")
    if saved:
        require(not absent, "PLAN_CHANGED")
        require(ready(slot, kit, hist, version, panel, ticket, saved, 0, pending=True)[3] == marker,
                "SERVICE_DRIFT")
        recheck()
        save(slot / "receipt/created", encode(saved))
        require(ready(slot, kit, hist, version, panel, ticket, saved, 0)[3] == marker, "SERVICE_DRIFT")
        code = "VIEWER_RECORDED"
    else:
        require(absent, "CONFIRM_ABSENCE")
        if not os.path.lexists(HELD):
            HELD.mkdir(mode=0o700)
            sync(HELD.parent)
        private_dir(HELD)
        matches(slot, kit, ticket["uid"], ticket)
        require(unused(slot, kit, panel, profile, ticket) == marker, "PLAN_CHANGED")
        recheck()
        held = held_path(kit)
        publish(slot, held)
        sync(HELD)
        sync(BASE)
        require(not os.path.lexists(slot) and read(held / "receipt/intent") == encode(ticket),
                "INSPECT_DISPATCH")
        code = "SLOT_HELD"
    return dict(reason_code=code, changes=1, node=kit["node"], deploy=False, live_probe=True)


def viewer(kit, binding, action, approval, recheck, absent=False):
    node = kit["node"]
    slot = BASE / node
    with guided(action == "apply") as (hist, version, panel):
        initial = not os.path.lexists(slot)
        if initial:
            require(not absent, "PLAN_CHANGED")
            require(action != "status", "NOT_INSTALLED")
            ticket = prepare(kit, hist, version, panel, binding)
            key = digest(encode(ticket))
            if action == "plan":
                return dict(reason_code="CREATE_VIEWER", changes=1, plan_id=key, project="solo-charts-" + node,
                            site=kit["site"], publish_https=True, image=IMAGE, live_probe=True)
            require(action == "apply" and approval == key, "PLAN_CHANGED")
            profile = spec(kit, ticket["uid"], hist["admin"], version)
            recheck()
            saved = dispatch(kit, hist, panel, profile, ticket, recheck)
        else:
            protected(slot)
            ticket = ticket_at(slot, binding, hist)
            key = digest(encode(ticket))
            matches(slot, kit, ticket["uid"], ticket)
            if set(os.listdir(slot / "receipt")) == {"intent"}:
                require(ticket["schema"] == binding["schema"], "INSPECT_DISPATCH")
                return resolve(slot, kit, binding, hist, version, panel, ticket,
                               action, approval, recheck, absent)
            require(not absent and (action != "apply" or approval == key), "PLAN_CHANGED")
            require(set(os.listdir(slot / "receipt")) == {"intent", "created"}, "INSPECT_DISPATCH")
            saved = decode(read(slot / "receipt/created"))
            require(saved["pin"] == ticket["pair"] and re.fullmatch("[a-z0-9]{12,64}", saved["uuid"]),
                    "INSPECT_DISPATCH")
        name, recent, latest, _ = ready(slot, kit, hist, version, panel, ticket, saved, 240 if initial else 0)
        if initial:
            require(dry_inventory(name) == ticket["inventory"], "CHECK_NEIGHBORS")
        recheck()
        if action == "status":
            require(recent >= 3, "WAIT_FOR_SAMPLES")
        return dict(reason_code="VIEWER_READY" if initial else ("RECEIVING" if action == "status" else "NO_OP"),
                    plan_id=key, changes=int(initial), node=node, live_probe=True, recent=recent,
                    latest_ms=latest, starred=True, offsite="UNCHECKED")
