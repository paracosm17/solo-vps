"""Prepare a fresh bind directory, never open or adopt an existing destination."""
import os
from pathlib import Path
import secrets
import shutil
import stat
import tempfile

from scripts.existing_common import digest, encode, publish, require
from scripts.portable_model import ID, UID, ticket

BASE = Path("/srv/solo-portable")
TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "portable"


def templates(primary):
    role = (TEMPLATES / "role.sql").read_bytes()
    if primary:
        role += b"ALTER ROLE solo_app LOGIN;\n"
    return {**{name: (TEMPLATES / name).read_bytes() for name in ("runner.py", "postgres.sh")},
            "role.sql": role, "lease": b""}


def protected(folder):
    require(folder.resolve(strict=True) == folder, "UNSAFE_DIRECTORY")
    for item in (folder, *folder.parents):
        st = item.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022, "UNSAFE_DIRECTORY")


def sync(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def initialize(args, *, generation=None):
    require(os.geteuid() == 0 and ID.fullmatch(args.slot), "LOCAL_ROOT_REQUIRED")
    protected(BASE.parent)
    if os.path.lexists(BASE):
        protected(BASE)
    dest = BASE / args.slot
    require(not os.path.lexists(dest), "SLOT_OCCUPIED")
    primary = args.mode == "source"
    if generation is not None:
        require(not primary and len(generation) == 64 and int(generation, 16) > 0
                and all(c in "0123456789abcdef" for c in generation), "INVALID_GENERATION")
    files = templates(primary)
    machine = Path("/etc/machine-id").read_bytes().strip()
    require(len(machine) == 32 and int(machine, 16), "HOST_IDENTITY")
    plan = digest(encode([machine.decode(), args.slot, args.mode,
                          {k: digest(v) for k, v in files.items()}, digest(Path(__file__).read_bytes())]))
    if args.action == "init-plan":
        return dict(reason_code="PREPARE_SLOT", plan_id=plan, changes=1, mode=args.mode)
    require(args.approve_plan == plan, "PLAN_CHANGED")
    if not BASE.exists():
        BASE.mkdir()
        BASE.chmod(0o755)
        sync(BASE.parent)
    protected(BASE)
    stage = Path(tempfile.mkdtemp(prefix=".slot-", dir=BASE))
    try:
        gate = stage / "gate"
        files["state.json"] = encode(ticket("PRIMARY" if primary else "EMPTY", generation or secrets.token_hex(32)))
        gate.mkdir()
        for key, value in files.items():
            with (gate / key).open("xb") as out:
                out.write(value)
                out.flush()
                os.fchmod(out.fileno(), 0o644)
                os.fsync(out.fileno())
        gate.chmod(0o755)
        sync(gate)
        payload = stage / "files"
        payload.mkdir()
        payload.chmod(0o755)
        if primary:
            data = payload / "data"
            data.mkdir()
            data.chmod(0o700)
            os.chown(data, UID, UID)
            sync(data)
        sync(payload)
        stage.chmod(0o755)
        sync(stage)
        publish(stage, dest, "SLOT_OCCUPIED")
        sync(BASE)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return dict(reason_code="SLOT_PREPARED", changes=1, mode=args.mode)
