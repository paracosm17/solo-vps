"""One-way telemetry. No SSH, deploy API, cloud keys or remote shell."""
import os
from pathlib import Path
import re
import secrets
import sqlite3

from metrics import series
from scripts import chart_local, chart_probe
from scripts.existing_common import (HEX, decode, digest, encode, lock, read, reply, require, same_directory,
                                     save, workspace)

ROOT = Path(__file__).resolve().parents[1]
VIEWER = "viewer.json"
SENSOR = "sensor.json"
PASSWORD = "reader-password"
OWNER_FILES = {VIEWER, SENSOR, PASSWORD}
VERSION = "solo-vps.chart-key.v1"


def parser(commands):
    cmd = commands.add_parser("charts", help="verify local charts or pair an independent Linux sensor")
    modes = cmd.add_subparsers(dest="action", required=True)
    for action, usage in (
        ("local", "compare Coolify CPU and RAM with the local Sentinel export"),
        ("init", "generate two private node files and the owner password offline"),
        ("plan", "inspect one host and plan the chart service or outbound sensor"),
        ("apply", "install the approved chart role on this host"),
        ("status", "check the installed role and recent samples"),
        ("check", "verify private access, assets and new CPU and RAM pairs as owner"),
        ("restore", "rebuild a separate sensor database from a private chart archive")):
        sub = modes.add_parser(action, help=usage, allow_abbrev=False)
        sub.add_argument("--json", action="store_true", help="results use JSON by default, argument errors go to stderr")
        if action != "local":
            sub.add_argument("--state", type=Path, required=True, help="private solo-charts directory for this role")
        if action == "init":
            sub.add_argument("--node", required=True, help="short lowercase node alias, for example edge")
            sub.add_argument("--site", required=True, help="dedicated DNS name for the HTTPS viewer")
        if action in ("plan", "apply", "status"):
            sub.add_argument("--role", choices=("viewer", "sensor"), required=True, help="role of this host")
        if action == "apply":
            sub.add_argument("--approve-plan", required=True, help="exact plan_id for this host")
            sub.add_argument("--exclusive", required=True, action="store_true",
                             help="owner reserves this host and dedicated DNS name for this change")
            sub.add_argument("--confirm-absent", action="store_true",
                             help="owner confirms no matching service, pending job or in-flight request")


def valid(kit, role):
    require(type(kit) is dict and role in ("viewer", "sensor") and kit["role"] == role
            and kit["schema"] == VERSION and series.NODE.fullmatch(kit["node"]) and series.endpoint(kit["site"])
            and HEX.fullmatch(kit["ingest"]) and int(kit["ingest"], 16), "BAD_PROFILE")
    names = {"schema", "role", "node", "site", "ingest"}
    if role == "viewer":
        require(HEX.fullmatch(kit["reader_sha256"]), "BAD_PROFILE")
        names.add("reader_sha256")
    require(set(kit) == names, "BAD_PROFILE")
    return kit


def init(folder, node, site):
    require(not os.listdir(folder), "DIRECTORY_NOT_EMPTY")
    credentials = dict(schema=VERSION, node=node, site=site, ingest=secrets.token_hex(32))
    password = secrets.token_hex(32).encode("ascii")
    viewer = valid(dict(credentials, role="viewer", reader_sha256=digest(password)), "viewer")
    sensor = valid(dict(credentials, role="sensor"), "sensor")
    for name, data in ((PASSWORD, password), (VIEWER, encode(viewer)), (SENSOR, encode(sensor))):
        save(folder / name, data)
        require(read(folder / name) == data, "CHECK_FILES")
    return dict(reason_code="PAIR_CREATED", node=node, site=site, live_probe=False, changes=3)


def restore(folder):
    # A private working copy only. Neither live SQLite file is an input or a target.
    files = list(folder.iterdir())
    require(len(files) == 1 and files[0].suffix == ".json" and series.NODE.fullmatch(files[0].stem),
            "ISOLATED_ARCHIVE_REQUIRED")
    alias = files[0].stem
    raw = read(files[0], 4 << 20)
    archive = series.validate_archive(raw, alias)
    target = folder / "history.sqlite"
    series.create(target, alias, archive["points"], archive["now_ms"])
    result = series.window(target, alias, archive["now_ms"], archive=True)
    require(series.encode(result) == raw == read(files[0], 4 << 20), "ARCHIVE_MISMATCH")
    return dict(reason_code="HISTORY_RESTORED", changes=1, live_probe=False, node=alias,
                pairs=len(result["points"]), latest_ms=result["points"][-1][0], live_replaced=False)


def fingerprint(role):
    files = ["scripts/operator_charts.py", "scripts/chart_probe.py", "scripts/existing_common.py",
             "scripts/chart_service.py", "metrics/series.py", "metrics/receiver.py",
             "ansible/module_utils/solo_vps_setup.py"]
    if role == "sensor":
        files += ["scripts/chart_sensor.py", "metrics/sensor.py"]
    else:
        files += ["metrics/service.php", "scripts/chart_local.py",
                  "metrics/view/index.html", "metrics/view/charts.css", "metrics/view/charts.js"]
    return digest(encode({name: digest((ROOT / name).read_bytes()) for name in files}))


def execute(args):
    if args.action == "local":
        return chart_local.local()
    folder = workspace(args.state, "solo-charts")
    with lock(folder) as fd:
        same_directory(folder, fd)
        if args.action == "init":
            return init(folder, args.node, args.site)
        if args.action == "restore":
            return restore(folder)
        if args.action == "check":
            require(set(os.listdir(fd)) == OWNER_FILES, "OWNER_FILES_REQUIRED")
            kit = valid(decode(read(folder / VIEWER)), "viewer")
            return chart_probe.inspect(kit, read(folder / PASSWORD, 64))
        require(os.geteuid() == os.getuid() == 0, "ROOT_REQUIRED")
        from scripts import chart_service
        chart_service.protected(ROOT)
        role = args.role
        path = folder / (SENSOR if role == "sensor" else VIEWER)
        content = read(path)
        kit = valid(decode(content), role)
        approval = None
        if args.action == "apply":
            require(args.exclusive and HEX.fullmatch(args.approve_plan), "APPROVAL_REQUIRED")
            approval = args.approve_plan
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        require(re.fullmatch("[a-f0-9-]{36}", boot), "CHECK_HOST")
        def system():
            return chart_service.SEM.setup.amd64_profile(chart_service.platform_release())

        binding = dict(schema=2, node=kit["node"], role=role, boot=boot, machine=chart_service.machine(),
                       code=fingerprint(role), kit=digest(content), system=system())

        def recheck():
            same_directory(folder, fd)
            require(set(os.listdir(fd)) == {path.name} and read(path) == content
                    and binding["code"] == fingerprint(role) and binding["machine"] == chart_service.machine()
                    and binding["system"] == system(),
                    "ROLE_FILES_CHANGED")

        recheck()
        if role == "sensor":
            require(not getattr(args, "confirm_absent", False), "PLAN_CHANGED")
            from scripts import chart_sensor
            return chart_sensor.sensor(kit, binding, args.action, approval, recheck)
        return chart_service.viewer(kit, binding, args.action, approval, recheck, getattr(args, "confirm_absent", False))


def command(args):
    def call():
        try:
            return execute(args)
        except sqlite3.Error:
            return dict(reason_code="CHECK_SQLITE", exit_code=2)
        except ModuleNotFoundError:
            return dict(reason_code="PREREQUISITES", exit_code=2)
    return reply("charts", call)
