"""One host lease for exporting a generation or rebuilding an empty guided host."""
from contextlib import contextmanager
import os
from pathlib import Path

from scripts import maintenance_host as maintenance, portable_init, rebuild_fence, rebuild_model as m
from scripts import rebuild_panel as panel, stable_host as host
from scripts.existing_common import HEX, digest, encode, decode, private_dir, read, require, save

setup = maintenance.reservation.setup
guard = setup.guard
HOME = rebuild_fence.HOME
LOG = HOME / "journal.json"
RESERVATION = setup.PATH
BOOT = Path("/proc/sys/kernel/random/boot_id")
INPUTS = ("rebuild_model.py", "rebuild_control.py", "rebuild_panel.py", "rebuild_fence.py", "rebuild_journal.py",
          "rebuild_compose.py", "rebuild_host.py", "rebuild_capture.py", "rebuild_restore.py", "operator_rebuild.py",
          "coolify_instance_restore.py", "portable_database.py", "portable_service.py", "portable_files.py",
          "worker_model.py", "node_inventory.py", "rebuild_sensor.py")
CAPTURE = ("CLOSING", "FROZEN", "SUSPENDING_PANEL", "SNAPSHOT", "STORED", "ABORTING", "REOPENING", "CAPTURED", "CANCELLED")
RESTORE = ("FENCING", "ISOLATED", "IMPORTING_PANEL", "PANEL_IMPORTED", "BINDING_SENSOR", "SENSOR_STARTED", "PREPARING_SERVICES", "STARTING_SERVICE",
           "IMPORTING_DATA", "STAGED", "OPENING", "PRIVATE_VERIFIED")


def code():
    return m.fingerprint([maintenance.implementation(), digest((m.ROOT / "templates/portable/compose.yaml").read_bytes()),
                          *[digest((m.ROOT / "scripts" / path).read_bytes()) for path in INPUTS],
                          *[digest(data) for data in portable_init.templates(False).values()]])


def first_entry(fd, name, content):
    """Publish only a complete value. A killed writer leaves no reservation fragment."""
    with os.fdopen(os.open(".", os.O_WRONLY | os.O_TMPFILE, 0o600, dir_fd=fd), "wb") as stream:
        require(os.fstat(stream.fileno()).st_uid == 0, "UNSAFE_CLAIM")
        stream.write(content)
        stream.flush()
        os.fchmod(stream.fileno(), 0o600)
        os.fsync(stream.fileno())
        os.link(f"/proc/self/fd/{stream.fileno()}", name, dst_dir_fd=fd, follow_symlinks=True)
    os.fsync(fd)


def unit(operation):
    require(HEX.fullmatch(operation), "PLAN_CHANGED")
    return "solo-vps-rebuild-" + operation + ".service"


def ticket(session, operation):
    return guard.validate_reservation(dict(schema_version=2, state="active", operation_kind="rebuild",
        installation_id=session["installation_id"], operation_id=operation,
        scope_id=unit(operation), generation=1, predecessor_sha256=None,
        request_sha256="sha256:" + operation))


def journal():
    if not os.path.lexists(HOME):
        return None
    private_dir(HOME)
    if not os.path.lexists(LOG):
        require(not os.listdir(HOME), "JOURNAL_MISSING")
        return None
    raw = read(LOG)
    value = decode(raw)
    m.exact(value, "schema plan key phase detail")
    what = value["plan"]["kind"]
    require(value["schema"] == m.FORMAT and what in ("capture", "restore")
            and value["key"] == m.fingerprint(value["plan"]) and raw == encode(value)
            and value["phase"] in (CAPTURE if what == "capture" else RESTORE)
            and type(value["detail"]) is dict, "JOURNAL_INVALID")
    return value


def boot():
    return digest(BOOT.read_bytes())


def require_unit(key):
    require(Path("/proc/self/cgroup").read_text().strip() == "0::/system.slice/" + unit(key), "WRONG_SCOPE")


class Ledger:
    def __init__(self, fd, session):
        self.fd, self.session = fd, session
        self.identity = panel.identity(session)
        self.current = guard.read_reservation(fd, RESERVATION.name, 0)
        self.log = journal()
        if self.log:
            require(self.log["plan"]["identity"] == self.identity, "WRONG_MACHINE")
        if self.current:
            require(self.log and self.current == ticket(session, self.log["key"]), "OTHER_WRITER")
        elif self.log:
            require(self.phase in ("CAPTURED", "CANCELLED", "CLOSING", "FENCING"), "CLAIM_LOST")

    @property
    def phase(self):
        return self.log["phase"] if self.log else None

    @property
    def key(self):
        return self.log["key"]

    def common(self, kind):
        return dict(kind=kind, code=code(), identity=self.identity, boot=boot(),
                    previous=self.log["key"] if self.log else None)

    def checked(self):
        portable_init.sync(HOME.parent)
        portable_init.sync(HOME)
        os.fsync(self.fd)
        require(self.log and self.log == journal() and self.current == ticket(self.session, self.key)
                and self.current == guard.read_reservation(self.fd, RESERVATION.name, 0)
                and self.log["plan"]["code"] == code(), "CLAIM_LOST")

    def begin(self, plan, *, return_boot=None):
        key = m.fingerprint(plan)
        # A previous executor may have died after writing FENCING or CLOSING
        # but before publishing its lease. Do not acquire it with different code.
        require(plan["code"] == code(), "PLAN_CHANGED")
        current_boot = boot()
        if return_boot is None:
            require(plan["boot"] == current_boot, "PLAN_CHANGED")
        else:
            # Only an approved source return may claim an old unpaired CLOSING
            # on a new boot. The original freeze is never resumed in this case.
            require(not self.current and self.phase == "CLOSING" and self.key == key
                    and plan["kind"] == "capture" and self.log["plan"] == plan
                    and plan["boot"] != current_boot == return_boot, "PLAN_CHANGED")
        require_unit(key)
        require(not self.current and self.log == journal()
                and not guard.read_reservation(self.fd, RESERVATION.name, 0), "OTHER_WRITER")
        if not os.path.lexists(HOME):
            HOME.mkdir(mode=0o700)
            portable_init.sync(HOME.parent)
        if self.phase in ("CLOSING", "FENCING"):
            require(self.key == key, "INCOMPLETE_CLAIM")
        else:
            require(self.phase in (None, "CAPTURED", "CANCELLED"), "UNFINISHED_OPERATION")
            item = dict(schema=m.FORMAT, plan=plan, key=key,
                        phase="CLOSING" if plan["kind"] == "capture" else "FENCING", detail={})
            if self.log:
                save(LOG, encode(item), previous=encode(self.log))
            else:
                fd = os.open(private_dir(HOME), os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    first_entry(fd, LOG.name, encode(item))
                finally:
                    os.close(fd)
            self.log = item
        self.current = ticket(self.session, self.key)
        first_entry(self.fd, RESERVATION.name, guard.encode_json(self.current))
        self.checked()

    def advance(self, phase, **values):
        self.checked()
        require_unit(self.key)
        item = dict(self.log, phase=phase, detail={**self.log["detail"], **values})
        save(LOG, encode(item), previous=encode(self.log))
        self.log = item
        self.checked()

    def release_source(self):
        require(self.phase in ("CAPTURED", "CANCELLED"), "KEEP_RESERVATION")
        self.checked()
        require_unit(self.key)
        os.unlink(RESERVATION.name, dir_fd=self.fd)
        os.fsync(self.fd)
        self.current = None


@contextmanager
def locked(write):
    require(os.geteuid() == 0, "REQUIRE_ROOT")
    with guard._reservation_directory(RESERVATION, 0) as (_, fd):
        with guard._reservation_lock(fd, RESERVATION.name, 0, exclusive=write, create=False):
            names = set(os.listdir(fd))
            registered = {"setup.json", "setup.log", ".reservation.json.lock"}
            require(registered <= names <= registered | {RESERVATION.name}, "OTHER_WRITER_OR_PROFILE")
            history = setup._history(fd, 0)
            require(history and history["completed"] == "platform" and not history["pending"]
                    and (history["verification"] or {}).get("reason_code") == "OK", "GUIDED_REQUIRED")
            session = history["session"]
            require(not {"recovery", "edge", "connector"}.intersection(session) and session["admin"] == "ops",
                    "GUIDED_REQUIRED")
            require(setup.recorded_system(session["identity"]) is not None, "HOST_MISMATCH")
            host.check_identity(session)
            job = maintenance.receipt()
            require((not job or job["state"] in ("CANCELLED", "VERIFIED"))
                    and guard.delegation_settled(job, read), "MAINTENANCE_PENDING")
            yield Ledger(fd, session)
