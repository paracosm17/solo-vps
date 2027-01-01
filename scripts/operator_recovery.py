"""Offline re-registration of a moved, still healthy Stable panel. No platform writer."""
from contextlib import contextmanager, ExitStack
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import subprocess

from scripts import operator_installation, operator_release, operator_stable, stable_host as host
from scripts.stable_release import Blocked, fingerprint, require

stable = operator_stable.reservation
guard = stable.guard
setup = stable.setup
LOCK = "." + setup.PATH.name + ".lock"
MIGRATIONS = (
    "2026_08_18_120000_update_local_file_volumes_unique_index",
    "2026_12_01_202400_allow_unverified_email_sign_up_for_authentik",
    "2026_12_01_210553_add_unique_team_key_index_to_shared_environment_variables_table",
    "2026_12_05_095534_rename_default_personal_team_names",
)
SCHEMA = "solo-vps.recovery.v1"


def proof(document):
    return guard.sha256(guard.encode_json(document))[7:]


def archive(path, binding, manifest, owner):
    """Only an operator-authenticated, private snapshot. Never open the old log or load its code."""
    require(path.is_absolute() and ".." not in path.parts, "EVIDENCE_INVALID")
    operator_installation.owned_path(path, directory=True)
    with guard.directory(path, owner, require_mode=0o700) as fd:
        require(set(os.listdir(fd)) <= {setup.HISTORY, stable.ACTIVE, LOCK, "setup.log"},
                "EVIDENCE_CONFLICT")
        history = setup._history(fd, owner)
        receipt = guard.read_private_json(fd, stable.ACTIVE, owner)
    require(history and history["completed"] == "platform" and history["pending"] is None
            and (history["verification"] or {}).get("reason_code") == "OK", "EVIDENCE_INCOMPLETE")
    previous = history["session"]
    identity = previous["identity"]
    system = setup.recorded_system(identity)
    require(set(previous) == {"installation_id", "identity", "host", "domain", "admin", "fingerprint"}
            and guard._matches(setup.HEX, previous["installation_id"])
            and guard._matches(guard.PROXY_ADMIN, previous["admin"]) and previous["admin"] != "root"
            and host.setup_host.valid_domain(previous["domain"])
            and system and set(identity) == {*system, "machine", "manifest", "coolify", "source", "commit"}
            and identity["coolify"] == "4.7.10" and guard._matches(stable.PLAN, identity["source"])
            and (identity["commit"] is None or re.fullmatch("[0-9a-f]{40}", identity["commit"]))
            and identity["manifest"] == manifest and guard._matches(stable.PLAN, identity["machine"])
            and identity["machine"] != binding["machine"] and stable.on_system(identity), "SOURCE_MISMATCH")
    require(receipt and set(receipt) == {"schema", "installation", "plan_id", "version", "digest", "commit",
                                        "image_id", "checkpoint", "artifacts"}
            and all(receipt[key] == value for key, value in stable.ORIGIN.items())
            and receipt["image_id"] in stable.ORIGIN_IDS
            and re.fullmatch(r"coolify-[a-zA-Z0-9_-]{6,64}", receipt["checkpoint"]), "ORIGIN_MISMATCH")
    base = host.load_release(host.MANIFEST)
    stable.active_release(receipt, previous, base["version"], base["artifacts"])
    return {"admin": previous["admin"], "domain": previous["domain"],
            "identity": dict(binding, coolify=base["version"], manifest=manifest, **system),
            "origin": dict(stable.ORIGIN, image_id=receipt["image_id"], artifacts=base["artifacts"]),
            "archive": proof([history, receipt])}


def controller_status(admin, record):
    """Run the normal pinned read as the controller owner, never as root."""
    home = Path(admin.pw_dir)
    cli = Path(record["source"]) / "bin/solo-vps"
    require(admin.pw_uid > 0 and cli.is_relative_to(home) and ".." not in cli.parts, "CONTROLLER_INVALID")
    env = dict(host.CLEAN, HOME=str(home), USER=admin.pw_name, LOGNAME=admin.pw_name,
               SOLO_VPS_STATE_DIR=str(home / host.setup_host.DATA / "state-recovered"))
    result = subprocess.run(
        ["/usr/bin/python3", "-IB", str(cli), "status", "--json"], cwd="/", env=env,
        user=admin.pw_uid, group=admin.pw_gid, extra_groups=[], start_new_session=True,
        stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
    )
    try:
        doc = json.loads(result.stdout, object_pairs_hook=guard._unique_fields)
        expected = record["release"]
        require((result.returncode, doc["reason_code"]) in {(0, "OK"), (2, "VERSION_DRIFT")}
                and doc["source"] == {"verified": True, "commit": expected["commit"], "tag": expected["tag"]}
                and doc["freshness"] == "FRESH" and doc["reservation"] == "empty"
                and doc["pending_phase"] is None and not doc["checks"]["failed"]
                and doc["coolify"]["managed"] == doc["coolify"]["observed"] == stable.ORIGIN["version"]
                and doc["coolify"]["health"] == doc["traefik"]["health"] == "healthy", "CONTROLLER_UNAVAILABLE")
    except (ValueError, KeyError, TypeError):
        raise Blocked("CONTROLLER_UNAVAILABLE") from None


def controller_record(fd, uid):
    require(not any(guard._exists(fd, name) for name in ("operation-journal.json", "proxy-operation.json")),
            "CONTROLLER_PENDING")
    data = operator_installation.validate_registration(guard.read_private_json(fd, "installation.json", uid))
    require(data["registration_reported"] and data["pending_operation_id"] is None, "CONTROLLER_PENDING")
    return data


@contextmanager
def controllers(plan):
    """Lock both admin registrations. Never execute or follow paths from admin state as root."""
    admin = pwd.getpwnam(plan["admin"])
    uid = admin.pw_uid
    home = host.setup_host.HOMES / plan["admin"]
    require(uid > 0 and home == Path(admin.pw_dir), "CONTROLLER_INVALID")
    with ExitStack() as stack:
        parent = stack.enter_context(guard.directory(home.parent, os.geteuid()))
        for name in (home.name, ".local", "share", "solo-vps"):
            parent = stack.enter_context(guard.directory(name, uid, parent_fd=parent))
        descriptors = []
        for name in ("state", "state-recovered"):
            directory = stack.enter_context(guard.directory(name, uid, parent_fd=parent))
            fd = stack.enter_context(guard.directory("cli", uid, parent_fd=directory, require_mode=0o700))
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            descriptors.append(fd)

        def snapshot():
            return [controller_record(handle, uid) for handle in descriptors]

        records = snapshot()
        old, new = records
        release, pin = new["release"], new["ssh_host_pin"]
        if "ssh_host_pin" in old:
            require(old["ssh_host_pin"]["key"] != pin["key"], "HOST_KEY_REUSED")
        require(old["installation_id"] != new["installation_id"]
                and release["coolify_version"] == plan["identity"]["coolify"]
                and release["manifest_sha256"] == plan["identity"]["manifest"]
                and release["repository"] == operator_release.REPOSITORY
                and pin["host"] == "127.0.0.1" and pin["port"] == 22
                and host.setup_host.digest(pin["key"].encode()) == plan["identity"]["host_key"],
                "CONTROLLER_MISMATCH")
        operator_release.verify_checkout(host.ROOT, release["commit"])
        controller_status(admin, new)
        yield lambda: proof(records) if snapshot() == records else None


def idle():
    units = ("solo-vps-platform-*.service", "solo-vps-setup-*.service", "solo-vps-proxy-*.service")
    groups = Path("/sys/fs/cgroup/system.slice")
    require(groups.is_dir() and not any(any(groups.glob(pattern)) for pattern in units)
            and not host.run("/usr/bin/systemctl", "list-units", "--no-legend", "--plain",
                             "--no-pager", "--all", *units), "OPERATION_ACTIVE")
    require(not os.path.lexists(host.PENDING) and not os.path.lexists(host.DATA / ".solo-vps-installing")
            and not any(host.SOURCE.glob(".solo-vps-upgrade-*")), "TRANSACTION_PENDING")


def inspect_origin(plan):
    """Use the same prerequisites as a Stable update, plus cold-move provenance."""
    # This transient comparison has no installation authority. An ID is issued only on commit.
    session = dict(plan, recovery=True, installation_id=None)
    origin = plan["origin"]
    observed = host.inspect(session, dict(origin, installation=None))
    ref = host.image(origin["version"], origin["digest"])
    require(host.inspect_image(ref, origin["commit"], origin["digest"]) == origin["image_id"], "IMAGE_DRIFT")
    host.validate_compose(ref)
    row = host.panel()
    labels = row["Config"]["Labels"]
    files = ("docker-compose.yml", "docker-compose.prod.yml", host.OVERRIDE)
    require(row["Id"] == observed["container_id"] and row["Image"] == origin["image_id"]
            and labels.get("com.docker.compose.project.working_dir") == str(host.SOURCE)
            and labels.get("com.docker.compose.project.config_files") ==
            ",".join(str(host.SOURCE / file) for file in files), "COMPOSE_DRIFT")
    host.check_migrations({"required_migrations": MIGRATIONS})
    return observed


@contextmanager
def slot(path, owner, create):
    """Read an absent slot without creating anything. Serialize all commits on the normal guard."""
    with ExitStack() as stack:
        if not os.path.lexists(path.parent.parent) and not create:
            yield None, None
            return
        with guard.directory(path.parent.parent.parent, owner) as parent:
            if guard._exists(parent, path.parent.parent.name):
                with guard.directory(path.parent.parent.name, owner, parent_fd=parent) as root:
                    require(set(os.listdir(root)) <= {path.parent.name}, "TARGET_CONFLICT")
                    if not create and not guard._exists(root, path.parent.name):
                        yield None, None
                        return
        root, fd = stack.enter_context(guard._reservation_directory(path, owner, create=create))
        entries = set(os.listdir(fd))
        require(entries <= {LOCK, stable.RECOVERED} and (not entries or LOCK in entries), "TARGET_CONFLICT")
        if create or entries:
            stack.enter_context(guard._reservation_lock(fd, path.name, owner, exclusive=create, create=create))
        require(set(os.listdir(root)) == {path.parent.name}
                and set(os.listdir(fd)) <= {LOCK, stable.RECOVERED}, "TARGET_CONFLICT")
        record = guard.read_private_json(fd, stable.RECOVERED, owner)
        if guard._exists(fd, stable.RECOVERED):
            stable.recovery_session(record)
        yield fd, record


def recover(args, *, path=setup.PATH, owner=0):
    require(os.geteuid() == owner, "ON_VPS_ROOT_REQUIRED")
    require(args.plan or guard._matches(stable.PLAN, args.approve_plan or args.rollback), "INVALID_PLAN")
    require(args.edge == "direct" and args.connector is None or args.edge == "cloudflare-tunnel"
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,126}", args.connector or ""), "TUNNEL_DRIFT")
    binding = stable.local_binding()
    manifest = host.setup_host.digest(host.MANIFEST.read_bytes())
    try:
        plan = archive(args.evidence, binding, manifest, owner)
    except (OSError, ValueError, TypeError, KeyError):
        raise Blocked("EVIDENCE_INVALID") from None
    plan.update(host=args.host, edge=args.edge, connector=args.connector,
                source=host.setup_host.source_digest(host.ROOT, owner))
    with controllers(plan) as controller:
        plan["controller"] = controller()
        require(plan["controller"], "CONTROLLER_MISMATCH")
        with slot(path, owner, False) as (_, previous):
            idle()
            observed = inspect_origin(plan)
            plan["runtime"] = fingerprint(observed)
            key = proof(plan)
            if previous is not None:
                require(previous["plan"] == plan, "RECOVERY_CHANGED")
            summary = dict(plan_id=key, installed=observed["version"], edge=plan["edge"],
                           traefik=observed["components"]["proxy"], sentinel=observed["components"]["sentinel"])
            if args.edge == "cloudflare-tunnel":
                summary.update(route_confirmation="OPERATOR_REQUIRED")
            if previous:
                summary.update(rollback_id=proof(previous))
            if args.plan:
                return dict(summary, reason_code="REGISTERED" if previous else "RECOVERY_PLAN")
            if args.rollback:
                require(previous is not None, "NOT_REGISTERED")
                require(args.rollback == summary["rollback_id"], "PLAN_CHANGED")
            else:
                require(key == args.approve_plan, "PLAN_CHANGED")
                if previous:
                    return dict(summary, reason_code="REGISTERED")
        with slot(path, owner, True) as (fd, current):
            require(previous == current, "TARGET_CONFLICT")
            idle()
            require(inspect_origin(plan) == observed and stable.local_binding() == binding
                    and archive(args.evidence, binding, manifest, owner)["archive"] == plan["archive"]
                    and host.setup_host.source_digest(host.ROOT, owner) == plan["source"], "PLAN_CHANGED")
            idle()
            require(controller() == plan["controller"], "CONTROLLER_MISMATCH")
            if args.rollback:
                os.unlink(stable.RECOVERED, dir_fd=fd)
                os.fsync(fd)
                return dict(summary, reason_code="ROLLED_BACK")
            record = dict(schema=stable.recovery_version(plan["identity"]), installation_id=secrets.token_hex(16),
                          plan=plan, plan_id=key)
            stable.recovery_session(record)
            guard.write_private(fd, stable.RECOVERED, owner, guard.encode_json(record))
            return dict(summary, reason_code="RECOVERED", rollback_id=proof(record))


def command(args):
    result = dict(schema=SCHEMA, request_ok=False, exit_code=2)
    try:
        result.update(recover(args), request_ok=True, exit_code=0)
    except (Blocked, host.setup_host.Stop) as exc:
        result.update(reason_code=str(exc))
    except (guard.GuardBusy, BlockingIOError):
        result.update(reason_code="OPERATION_ACTIVE")
    except (operator_release.ReleaseError, operator_installation.InstallationError):
        result.update(reason_code="CONTROLLER_INVALID")
    except Exception:
        # Missing/malformed private files and subprocess output must never cross the CLI boundary.
        result.update(reason_code="RECOVERY_INVALID")
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(result["reason_code"])
        if result["request_ok"]:
            print("Coolify", result["installed"], "·", result["edge"], "· metadata only")
            if args.plan and result.get("route_confirmation"):
                print("Confirm the public hostname routes to this connector and TLS origin before approval.")
            print("Plan", result["plan_id"])
            if result.get("rollback_id") and result["reason_code"] != "ROLLED_BACK":
                print("Rollback", result["rollback_id"])
    return result["exit_code"]
