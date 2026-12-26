"""Offline custody of a recovered controller. Never restore to a live location."""
import base64
import os
from pathlib import Path
import hashlib
import re
import yaml
import stat
import subprocess
import tempfile

from scripts.existing_common import decode, digest, encode, private_dir, publish, read, reply, require, save
from scripts.operator_installation import _ed25519_fingerprint, target_bytes, validate_registration
from scripts.operator_stable import reservation as stable
from scripts.operator_release import REPOSITORY
from scripts.coolify_release import ARTIFACT_NAMES

LIMIT = 48 * 1024 * 1024
FORMAT = "solo-vps.custody.v1"
PART = re.compile(r"[a-zA-Z0-9_.@+-]{1,150}")
GUARD = "host/operation-guard/"
REGISTRATIONS = ("state/cli/installation.json", "state-recovered/cli/installation.json")
ROOTS = {"state", "state-recovered", "host", "config", "sources", "toolchain.json"}


def safe_name(name):
    parts = name.split("/")
    require(1 <= len(parts) <= 16 and parts[0] in ROOTS
            and all(PART.fullmatch(p) and p not in (".", "..") for p in parts), "UNSAFE_ENTRY")


def scan(tree):
    files = {}
    size = 0
    private_dir(tree)

    def visit(folder):
        nonlocal size
        for path in sorted(folder.iterdir()):
            name = str(path.relative_to(tree))
            safe_name(name)
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                visit(private_dir(path))
                continue
            require(len(files) < 4096 and stat.S_ISREG(info.st_mode), "UNSAFE_ENTRY")
            size += info.st_size
            require(size <= LIMIT, "SIZE_LIMIT")
            files[name] = read(path, LIMIT)
    visit(tree)
    return files


def proof(files):
    return digest(encode({name: digest(data) for name, data in files.items()}))


def bounds(files):
    require(len(files) <= 4096 and sum(map(len, files.values())) <= LIMIT, "SIZE_LIMIT")


def workspace(path):
    """Only private, dedicated staging outside installed sources and managed data."""
    private_dir(path)
    require(path.name == "solo-custody" and not {"solo-vps", "operation-guard", ".git", "coolify",
            "state", "state-recovered", "cli"}.intersection(path.parts)
            and not path.is_relative_to(Path(__file__).resolve().parents[1])
            and not any(os.path.lexists(parent / ".git") for parent in (path, *path.parents)), "STAGING_REQUIRED")
    return path


def coverage(files):
    """Check the chain in the copied records. Never follow paths inside them."""
    bounds(files)
    required = {GUARD + name for name in ("recovered.json", "stable.json", ".reservation.json.lock")}
    require(required | set(REGISTRATIONS) | {"toolchain.json"} <= files.keys(), "INCOMPLETE_SET")
    require({n for n in files if n.startswith(GUARD)} <= required, "REVIEW_GUARD")
    require(not any(n.endswith(("/operation-journal.json", "/proxy-operation.json")) for n in files),
            "REVIEW_OPERATION")
    require(files[GUARD + ".reservation.json.lock"] == b"", "REVIEW_GUARD")
    history = [validate_registration(decode(files[k])) for k in REGISTRATIONS]
    old, active = history
    require(all(d["registration_reported"] and d["pending_operation_id"] is None for d in history)
            and old["installation_id"] != active["installation_id"], "REVIEW_REGISTRATION")
    recovered, receipt = [decode(files[GUARD + n + ".json"]) for n in ("recovered", "stable")]
    plan = recovered["plan"]
    try:
        session, origin = stable.recovery_evidence(recovered)
        artifacts = origin["artifacts"]
        stable.active_release(receipt, session, "4.7.10", artifacts)
        require(set(artifacts) == set(ARTIFACT_NAMES)
                and all(stable.guard.DIGEST.fullmatch(v) for v in artifacts.values())
                and set(receipt) == {"schema", "version", "installation", "plan_id", "checkpoint", "artifacts",
                                     "digest", "image_id", "commit"}
                and re.fullmatch(r"coolify-[a-zA-Z0-9_-]{6,64}", receipt["checkpoint"]), "REVIEW_RECEIPT")
    except (stable.guard.GuardError, KeyError, TypeError, ValueError, IndexError):
        require(False, "REVIEW_RECEIPT")
    pin = active["ssh_host_pin"]
    require("ssh_host_pin" not in old or old["ssh_host_pin"]["key"] != pin["key"], "HOST_KEY_REUSED")
    for record in history:
        require(set(record) <= {"release", "installation_id", "registered_at", "registration_operation_id",
                                "registration_reported", "pending_operation_id", "target_binding", "schema_version",
                                "source", "config", "inventory", "collections", "playbook", "ssh_host_pin"}
                and set(record["release"]) == {"tag", "commit", "manifest_sha256", "fingerprint",
                                               "coolify_version", "repository"}
                and record["release"]["repository"] == REPOSITORY, "REVIEW_REGISTRATION")
    require(active["release"]["coolify_version"] == "4.7.10"
            and all(old[k] == active[k] and Path(active[k]).name == name for k, name in
                    (("config", "config.yml"), ("inventory", "hosts.yml"))), "CONFIG_MISMATCH")
    require({"config/config.yml", "config/hosts.yml"} <= files.keys(), "CONFIG_MISSING")
    try:
        config = files["config/config.yml"]
        inventory = files["config/hosts.yml"]
        target = target_bytes(config, inventory)
        require(target.binding == active["target_binding"], "CONFIG_MISMATCH")
        settings = yaml.safe_load(config)
        human = settings["admin"]["human_ssh_public_key"]
        require(set(settings) <= {"admin", "server", "coolify", "backup", "firewall"}
                and set(settings["admin"]) == {"user", "ssh_public_key_file", "human_ssh_public_key"}
                and settings["admin"]["ssh_public_key_file"] == "~/.ssh/id_ed25519.pub"
                and set(settings["server"]) == {"host", "hostname", "timezone"}
                and set(settings["firewall"]) == {"public_ports"}
                and settings.get("coolify") == {"sentinel_url": "https://" + plan["domain"]}
                and settings.get("backup", {}) in ({}, {"repository": {"endpoint": "https://s3.example.com",
                    "bucket": "solo-vps-backups", "prefix": "solo-vps", "region": "us-east-1"}})
                and isinstance(human, str) and human == "ssh-ed25519 " + human.split()[1]
                and _ed25519_fingerprint(human.split()[1])
                and config == yaml.safe_dump(settings, sort_keys=False, allow_unicode=True).encode()
                and yaml.safe_load(inventory) == {"all": {"hosts": {"solo_vps": {
                    "ansible_host": plan["host"], "ansible_user": plan["admin"]}}}}
                and inventory == yaml.safe_dump(yaml.safe_load(inventory), sort_keys=False).encode(),
                "CONFIG_MISMATCH")
        require(target.binding == active["target_binding"] and target.host == plan["host"]
                and yaml.safe_load(config)["admin"]["user"] == plan["admin"], "CONFIG_MISMATCH")
    except (ValueError, yaml.YAMLError):
        require(False, "CONFIG_MISMATCH")
    require(recovered["plan_id"] == digest(encode(plan)) and plan["controller"] == digest(encode(history))
            and plan["identity"]["host_key"] == digest(pin["key"].encode())
            and pin["host"] == "127.0.0.1" and pin["port"] == 22
            and plan["identity"]["manifest"] == active["release"]["manifest_sha256"]
            and plan["origin"]["version"] == "4.7.11" and recovered["installation_id"] == receipt["installation"]
            and re.fullmatch(r"4\.7\.[1-9][0-9]+", receipt["version"]) and int(receipt["version"][4:]) > 11,
            "REGISTRATION_MISMATCH")
    toolchain = decode(files["toolchain.json"])
    require(set(toolchain) == {"ansible_core", "root_commit"} and
            re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", toolchain["ansible_core"])
            and re.fullmatch("[0-9a-f]{40}", toolchain["root_commit"]), "TOOLCHAIN_UNKNOWN")
    allowed = required | set(REGISTRATIONS) | {"toolchain.json"}
    for commit in {toolchain["root_commit"], *(d["release"]["commit"] for d in history)}:
        bundle = "sources/" + commit + ".bundle"
        allowed.add(bundle)
        require(re.fullmatch("[0-9a-f]{40}", commit)
                and files.get("sources/" + commit + ".bundle", b"").startswith(
                    (b"# v2 git bundle\n" + commit.encode() + b" HEAD\n\nPACK",
                     b"# v3 git bundle\n@object-format=sha1\n" + commit.encode() + b" HEAD\n\nPACK")),
                "SOURCE_MISSING")
        # Git pack content checksum. No archive commands or checkout execution.
        data = files[bundle]
        require(len(data) > 96 and hashlib.sha1(data.split(b"\n\n", 1)[1][:-20]).digest() == data[-20:],
                "SOURCE_DAMAGED")
    for registration in history:
        for kind in ("config", "inventory"):
            key = "config/" + Path(registration[kind]).name
            require(files.get(key), "CONFIG_MISSING")
            allowed.add(key)
    require(files.keys() == allowed, "UNEXPECTED_ENTRY")
    return dict(tree_sha256=proof(files), files=len(files), version=receipt["version"],
                evidence="METADATA", application_restore="UNKNOWN", source_checkout="UNVERIFIED")


def age(args, data, *, pass_fds=()):
    result = subprocess.run(["/usr/bin/age", *args], input=data, capture_output=True, timeout=120, pass_fds=pass_fds,
                            env={"PATH": "/usr/bin:/bin", "LANG": "C"})
    require(result.returncode == 0, "AGE_FAILED")
    return result.stdout


def collect(args):
    """Capture a quiesced, already recovered host. No calls to user-provided scripts."""
    from contextlib import ExitStack
    import fcntl
    import pwd

    from scripts import operator_recovery as recovery
    from scripts import operator_release

    guard, host = recovery.guard, recovery.host
    require(os.geteuid() == 0 and args.paused, "MAINTENANCE_WINDOW_REQUIRED")
    require(re.fullmatch("age1[a-z0-9]{58}", args.recipient), "INVALID_RECIPIENT")
    require(re.fullmatch("[a-z_][a-z0-9_-]{0,30}", args.admin), "INVALID_ADMIN")
    user = pwd.getpwnam(args.admin)
    base = Path("/home") / args.admin / ".local/share/solo-vps"
    require(user.pw_uid > 0 and Path(user.pw_dir) == base.parents[2], "INVALID_ADMIN")
    workspace(args.archive.parent)
    for path in (args.archive.parent, args.material):
        require(private_dir(path).is_relative_to("/root"), "UNSAFE_PATH")
    require(args.stable.is_absolute() and args.stable.is_relative_to("/root")
            and args.stable.resolve(strict=True) == args.stable, "UNSAFE_PATH")
    with ExitStack() as stack:
        def directory(parent, name):
            return stack.enter_context(guard.directory(name, user.pw_uid, parent_fd=parent))

        def private(fd, name):
            data = guard.read_private(fd, name, user.pw_uid, max_bytes=262144)
            require(data, "INCOMPLETE_SET")
            return data

        root = stack.enter_context(guard.directory("/home", 0))
        for part in base.relative_to("/home").parts:
            root = directory(root, part)
        config = directory(root, "config")
        cli = []
        for name in ("state", "state-recovered"):
            fd = directory(directory(root, name), "cli")
            require(stat.S_IMODE(os.fstat(fd).st_mode) == 0o700, "UNSAFE_PATH")
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            cli.append(fd)
        lease = stack.enter_context(stable.lease())
        require(not lease.job and not lease.operation and not lease.previous and lease.active
                and "recovery" in lease.session and "recovery" not in lease.active
                and lease.session["admin"] == args.admin, "REVIEW_GUARD")
        manifest = host.load_release(host.MANIFEST)
        stable.active_release(lease.active, lease.session, manifest["version"], manifest["artifacts"])
        current = lease.active

        def snapshot():
            recovery.idle()
            require(set(os.listdir(lease.fd)) == {"recovered.json", "stable.json", ".reservation.json.lock"},
                    "REVIEW_GUARD")
            files = {GUARD + name: guard.read_private(lease.fd, name, 0) for name in os.listdir(lease.fd)}
            require(decode(files[GUARD + "stable.json"]) == current, "STATE_CHANGED")
            row = host.panel()
            require(row["Image"] == current["image_id"] and row["State"]["Health"]["Status"] == "healthy"
                    and row["Config"]["Image"] == host.image(current["version"], current["digest"]),
                    "IMAGE_DRIFT")
            host.inspect_image(row["Image"], current["commit"], current["digest"])
            for fd, destination in zip(cli, REGISTRATIONS):
                record = recovery.controller_record(fd, user.pw_uid)
                files[destination] = private(fd, "installation.json")
                for kind in ("config", "inventory"):
                    path = Path(record[kind])
                    require(path.parent == base / "config" and PART.fullmatch(path.name), "CONFIG_MISMATCH")
                    files["config/" + path.name] = private(config, path.name)
            material = scan(args.material)
            require(all(k == "toolchain.json" or k.startswith("sources/") for k in material), "UNEXPECTED_ENTRY")
            files.update(material)
            return files

        files = snapshot()
        report = coverage(files)
        root_commit = decode(files["toolchain.json"])["root_commit"]
        operator_release.verify_checkout(args.stable, root_commit)
        require(host.setup_host.source_digest(args.stable, 0) ==
                decode(files[GUARD + "recovered.json"])["plan"]["source"]
                and host.setup_host.digest((args.stable / "config/coolify-release.yml").read_bytes())
                == lease.session["identity"]["manifest"], "SOURCE_CHANGED")
        ciphertext = encrypt(files, args.recipient)
        for fd, path in zip([config, *cli, lease.fd], [base / "config", base / "state/cli",
                                                     base / "state-recovered/cli", stable.setup.PATH.parent]):
            require(path.resolve(strict=True) == path and os.path.samestat(os.fstat(fd), path.stat()),
                    "STATE_CHANGED")
        require(snapshot() == files, "STATE_CHANGED")
        save(args.archive, ciphertext)
        return dict(report, reason_code="CAPTURED", sha256=digest(ciphertext))


def encrypt(files, recipient):
    bounds(files)
    payload = {k: base64.b64encode(v).decode() for k, v in files.items()}
    return age(["-r", recipient], encode(dict(schema=FORMAT, tree=proof(files), files=payload)))


def seal(tree, recipient, archive, expected):
    require(re.fullmatch("age1[a-z0-9]{58}", recipient), "INVALID_RECIPIENT")
    workspace(archive.parent)
    require(not archive.is_relative_to(tree), "UNSAFE_PATH")
    files = scan(tree)
    report = coverage(files)
    require(expected == report["tree_sha256"], "TREE_CHANGED")
    ciphertext = encrypt(files, recipient)
    require(proof(scan(tree)) == expected, "TREE_CHANGED")
    save(archive, ciphertext)
    return dict(report, reason_code="SEALED", sha256=digest(ciphertext))


def sync_directory(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def restore(archive, identity, expected, target):
    """Use a separately held archive digest. Never install recovered identity."""
    workspace(target.parent)
    require(not os.path.lexists(target), "DESTINATION_EXISTS")
    encrypted = read(archive, LIMIT * 2)
    require(digest(encrypted) == expected, "ARCHIVE_MISMATCH")
    key = read(identity, 8192)
    rows = [s for s in key.splitlines() if s and not s.startswith(b"#")]
    require(len(rows) == 1 and re.fullmatch(rb"AGE-SECRET-KEY-1[A-Z0-9]{58}", rows[0]), "INVALID_IDENTITY")
    with os.fdopen(os.memfd_create("age", os.MFD_CLOEXEC), "w+b") as local:
        local.write(key)
        local.seek(0)
        fd = local.fileno()
        package = decode(age(["-d", "-i", f"/proc/self/fd/{fd}"], encrypted, pass_fds=(fd,)))
    require(set(package) == {"schema", "tree", "files"} and package["schema"] == FORMAT
            and isinstance(package["files"], dict) and len(package["files"]) <= 4096, "BAD_ARCHIVE")
    files = {}
    for name, value in package["files"].items():
        safe_name(name)
        files[name] = base64.b64decode(value, validate=True)
    require(sum(map(len, files.values())) <= LIMIT and proof(files) == package["tree"], "BAD_ARCHIVE")
    report = coverage(files)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".incomplete-") as tmp:
        stage = Path(tmp)
        for name, data in files.items():
            path = stage
            for parent in name.split("/")[:-1]:
                path /= parent
                path.mkdir(mode=0o700, exist_ok=True)
            save(stage / name, data)
        require(scan(stage) == files, "RESTORE_MISMATCH")
        for folder, _, _ in os.walk(stage, topdown=False):
            sync_directory(folder)
        publish(stage, target)
        sync_directory(target.parent)
    return dict(report, reason_code="METADATA_RESTORED", sha256=expected)


def parser(commands):
    cli = commands.add_parser("custody", allow_abbrev=False, help="check, encrypt or restore staged controller records")
    modes = cli.add_subparsers(dest="action", required=True)
    capture = modes.add_parser("collect", allow_abbrev=False, help="on-host root, full source checkout only")
    capture.add_argument("--admin", required=True)
    capture.add_argument("--material", required=True, type=Path)
    capture.add_argument("--stable", required=True, type=Path)
    capture.add_argument("--archive", required=True, type=Path)
    capture.add_argument("--recipient", required=True)
    capture.add_argument("--paused", action="store_true", required=True)
    for name in ("check", "seal", "restore"):
        mode = modes.add_parser(name, allow_abbrev=False)
        if name != "restore":
            mode.add_argument("--tree", required=True, type=Path)
        if name != "check":
            mode.add_argument("--archive", required=True, type=Path)
        if name == "seal":
            mode.add_argument("--recipient", required=True)
            mode.add_argument("--tree-sha256", required=True)
        if name == "restore":
            mode.add_argument("--sha256", required=True)
            mode.add_argument("--identity", required=True, type=Path)
            mode.add_argument("--into", required=True, type=Path)


def command(args):
    def run():
        if args.action == "collect":
            require((Path(__file__).parent / "operator_recovery.py").is_file(), "FULL_SOURCE")
            from scripts import operator_recovery as recovery
            try:
                return collect(args)
            except (recovery.guard.GuardError, recovery.Blocked, recovery.host.setup_host.Stop):
                require(False, "CHECK_RECOVERED_HOST")
        if args.action == "check":
            return dict(coverage(scan(args.tree)), reason_code="INVENTORIED")
        if args.action == "seal":
            return seal(args.tree, args.recipient, args.archive, args.tree_sha256)
        return restore(args.archive, args.identity, args.sha256, args.into)
    return reply("custody", run)
