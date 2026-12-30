"""Host-side package coordinator for one guided installation."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import maintenance_clients as clients, maintenance_packages as packages, operator_stable as stable
from scripts import portable_init, portable_model, portable_target
from scripts.existing_common import HEX, Stop, decode, digest, encode, private_dir, read, require, save

reservation = stable.reservation
guard = reservation.guard
host = stable.host
ROOT = stable.ROOT
BASE = Path("/var/lib/solo-vps-maintenance")
RECEIPT = BASE / "package.json"
PATH = reservation.setup.PATH
BOOT = Path("/proc/sys/kernel/random/boot_id")


def unit(key):
    require(HEX.fullmatch(key), "PLAN_ID")
    return "solo-vps-maintenance-" + key + ".service"


def implementation():
    return digest(encode([stable.controller(), *[digest((ROOT / "scripts" / name).read_bytes())
                        for name in ("maintenance_host.py", "maintenance_packages.py", "maintenance_clients.py",
                                     "operator_maintenance.py", "maintenance_arguments.py",
                                     "portable_init.py", "portable_model.py", "portable_target.py",
                                     "existing_common.py")]]))


def receipt():
    if not os.path.lexists(BASE):
        return None
    private_dir(BASE)
    if not os.path.lexists(RECEIPT):
        return None
    raw = read(RECEIPT)
    doc = decode(raw)
    outcomes = {"ARMED": ("NOT_STARTED",), "CANCELLED": ("NOT_STARTED",),
                "INSTALLING": ("UNKNOWN", "FAILED", "SUCCESS"), "VERIFIED": ("UNKNOWN", "FAILED", "SUCCESS")}
    fields = {"schema", "plan", "key", "state", "installer"}
    if isinstance(doc, dict) and "permission" in doc:
        require(HEX.fullmatch(doc["permission"]) and doc["plan"]["component"] in packages.SYSTEMS
                and "reconnect" not in doc, "JOURNAL_INVALID")
        fields.add("permission")
    require(isinstance(doc, dict) and set(doc) in (fields, fields | {"reconnect"})
            and type(doc["schema"]) is int and doc["schema"] == 1
            and doc["installer"] in outcomes.get(doc["state"], ())
            and digest(encode(doc["plan"])) == doc["key"] and raw == encode(doc), "JOURNAL_INVALID")
    if "reconnect" in doc:
        require(doc["state"] in ("INSTALLING", "VERIFIED") and doc["plan"].get("sockets"), "JOURNAL_INVALID")
        clients.check_state(doc["reconnect"])
    return doc


def write(doc, previous):
    if not os.path.lexists(BASE):
        BASE.mkdir(mode=0o700)
        portable_init.sync(BASE.parent)
    save(RECEIPT, encode(doc), previous=encode(previous) if previous else None)


def transaction(key, permission):
    require(HEX.fullmatch(key), "PLAN_ID")
    return digest(encode([key, permission])) if permission else key


def ticket(doc):
    identity = transaction(doc["key"], doc.get("permission"))
    return guard.validate_reservation(dict(schema_version=2, operation_kind="maintenance", state="active",
        installation_id=doc["plan"]["installation"], operation_id=identity, scope_id=unit(identity),
        request_sha256="sha256:" + identity, generation=1, predecessor_sha256=None))


def sync_claim(fd, job):
    """A prior process may have died after rename and before the directory sync."""
    try:
        portable_init.sync(BASE.parent)
        portable_init.sync(BASE)
        os.fsync(fd)
    except OSError:
        raise Stop("CLAIM_NOT_DURABLE") from None
    require(guard.read_reservation(fd, PATH.name, 0) == ticket(job) and receipt() == job, "CLAIM_FAILED")


def interrupted_files(fd, names, job, current):
    if not names:
        return
    require(not current and job and job["state"] in ("ARMED", "CANCELLED")
            and len(names) == 1, "GUIDED_HOST_BUSY_OR_UNSUPPORTED")
    name, = names
    require(re.fullmatch(r"\.reservation\.json\.[0-9a-f]{16}\.tmp", name), "GUIDED_HOST_BUSY_OR_UNSUPPORTED")
    data = guard.read_private(fd, name, 0)
    require(data is not None and guard.encode_json(ticket(job)).startswith(data), "UNKNOWN_TEMPORARY_CLAIM")


def no_move():
    """Never cross a pending portable service handoff, even between two RPCs."""
    found = False
    root = portable_init.BASE
    if os.path.lexists(root):
        portable_init.protected(root)
        for path in root.iterdir():
            found = True
            portable_init.protected(path)
            require(portable_model.ID.fullmatch(path.name), "CHECK_PORTABLE_STATE")
            row = portable_target.durable_gate(path / "gate/state.json")
            require(row["phase"] in (*portable_model.OPEN, "CANCELLED", "RELEASED", "EMPTY"), "MOVE_PENDING")
    return found


def suite(session):
    profile = reservation.setup.amd64_profile(session["identity"])
    require(profile in packages.SUITES, "HOST_MISMATCH")
    return packages.SUITES[profile]


@contextmanager
def locked(write_access=False, *, allow_unpaired=False):
    require(os.geteuid() == 0, "ON_VPS_ROOT_REQUIRED")
    with guard._reservation_directory(PATH, 0) as (_, fd):
        with guard._reservation_lock(fd, PATH.name, 0, exclusive=write_access, create=False):
            names = set(os.listdir(fd))
            registered = {"setup.json", "setup.log", ".reservation.json.lock"}
            require(registered <= names, "GUIDED_HOST_BUSY_OR_UNSUPPORTED")
            extra = names - registered - {PATH.name, reservation.ACTIVE}
            current = guard.read_reservation(fd, PATH.name, 0)
            job = receipt()
            if extra:
                # A private orphan can be diagnosed and a pristine claim cancelled.
                # Never delete it, or start a new transaction over it.
                require(allow_unpaired, "CHECK_GUARD_DIRECTORY")
                interrupted_files(fd, extra, job, current)
                require(job["state"] == "ARMED" or not write_access, "CHECK_GUARD_DIRECTORY")
            history = reservation.setup._history(fd, 0)
            require(history and history["completed"] == "platform" and history["pending"] is None
                    and not {"recovery", "edge", "connector"}.intersection(history["session"])
                    and (history["verification"] or {}).get("reason_code") == "OK", "GUIDED_REQUIRED")
            session = history["session"]
            suite(session)
            host.check_identity(session)
            active = guard.read_private_json(fd, reservation.ACTIVE, 0)
            if active or reservation.ACTIVE in names:
                manifest = host.load_release(host.MANIFEST)
                reservation.active_release(active, session, manifest["version"], manifest["artifacts"])
            if current:
                require(job and current == ticket(job), "OTHER_WRITER")
                require(job["plan"]["installation"] == session["installation_id"]
                        and job["plan"]["session"] == digest(encode(session)), "WRONG_HOST")
            elif job and job["state"] in ("ARMED", "INSTALLING") and not allow_unpaired:
                # An interrupted journal publication did not necessarily publish
                # the host ticket. Never infer that an unpaired job is safe.
                raise Stop("INCOMPLETE_CLAIM")
            no_move()
            yield fd, session, active, job, current


def running():
    # Compare all running containers but never export container labels, names or addresses.
    ids = sorted(host.docker("ps", "--no-trunc", "-q").splitlines())
    require(0 < len(ids) <= 256 and all(HEX.fullmatch(v) for v in ids), "CHECK_WORKLOADS")
    rows = host.docker("inspect", "-f",
        '{{.Id}} {{.Image}} {{.State.Status}} {{if index .State "Health"}}{{.State.Health.Status}}{{else}}none{{end}}',
        *ids).splitlines()
    require(len(rows) == len(ids) and all(re.fullmatch(item + r" sha256:[0-9a-f]{64} running (?:none|healthy)", line)
            for item, line in zip(ids, rows)), "CHECK_WORKLOADS")
    return dict(count=len(ids), fingerprint=digest(encode(rows)))


def runtime(session, active):
    observed = host.inspect(session, active)
    services = running()
    host.run("/usr/bin/systemctl", "is-active", "--quiet", "docker.service")
    host.run("/usr/sbin/sshd", "-t")
    listeners = host.run("/usr/bin/ss", "-H", "-ltn", "sport", "=", ":22")
    require(listeners, "VERIFY_ADMIN")
    return dict(coolify=observed["version"], panel=digest(encode(observed)), services=services)


def actual_versions():
    ctr = host.run("/usr/bin/ctr", "version")
    server = ctr.partition("Server:")[2]
    version = re.search(r"(?m)^\s*Version:\s*v?([0-9]+\.[0-9]+\.[0-9]+)\s*$", server)
    require(version, "CONTAINERD_UNKNOWN")
    return {"containerd.io": version[1],
            "docker-ce": host.docker("version", "--format", "{{.Server.Version}}"),
            "docker-ce-cli": host.docker("version", "--format", "{{.Client.Version}}"),
            "docker-compose-plugin": host.docker("compose", "version", "--short").removeprefix("v")}


def match_runtime(installed):
    actual = actual_versions()
    require(all(installed[name].split(":")[-1].split("-")[0] == value for name, value in actual.items()),
            "RUNTIME_MISMATCH")
    return actual


def reboot():
    return os.path.lexists("/run/reboot-required")


def snapshot(session, active, cache, api, component):
    codename = suite(session)
    require(component in ("docker", packages.distribution(codename)), "HOST_MISMATCH")
    require(shutil.disk_usage("/").free >= 3 * 1024**3, "DISK")
    facts = runtime(session, active)
    installed = packages.versions(cache)
    match_runtime(installed)
    if component == "docker":
        require(host.docker("info", "--format", "{{.LiveRestoreEnabled}}") == "true", "LIVE_RESTORE_REQUIRED")
    observed = clients.aligned(clients.observe())
    sockets = observed if component == "docker" else None
    changes = packages.select(cache, api, component, codename)
    return dict(component=component, installation=session["installation_id"], session=digest(encode(session)),
                machine=session["identity"]["machine"], boot=BOOT.read_text().strip(), code=implementation(),
                runtime=facts, installed=installed, changes=changes, apt=packages.apt_configuration(api, codename),
                sockets=sockets,
                reboot_pending=reboot())


def report(doc):
    plan = doc["plan"]
    return dict(plan_id=doc["key"], component=plan["component"], packages=plan["changes"],
                reconnect_if_stale=list(clients.SERVICES) if plan.get("sockets") and plan["changes"] else [],
                restart_intents=sorted(doc.get("reconnect", {}).get("attempts", {})),
                affected_containers=plan["runtime"]["services"]["count"],
                impact="ENGINE_RESTART_POSSIBLE" if plan["component"] == "docker" else "SYSTEM_LIBRARIES",
                reboot_pending=reboot(), changes=len(plan["changes"]), live_probe=True, index_freshness="UNKNOWN")


def compare(plan, current):
    before = plan["installed"]
    after = dict(before, **{p["name"]: p["target"] for p in plan["changes"]})
    if after == current and before != after:
        return "AFTER"
    if before == current:
        return "BEFORE"
    return "PARTIAL"


def describe(component=None):
    with locked(allow_unpaired=True) as (fd, session, active, prior, reservation_record):
        if prior and prior["state"] == "CANCELLED" and any(
                name.startswith(".reservation.json.") and name.endswith(".tmp") for name in os.listdir(fd)):
            require(prior["plan"]["installation"] == session["installation_id"]
                    and prior["plan"]["session"] == digest(encode(session)), "WRONG_HOST")
            return dict(report(prior), reason_code="CHECK_GUARD_DIRECTORY", phase="CANCELLED",
                        installer=prior["installer"], changes=0, next_action="REVIEW_TEMPORARY_CLAIM", exit_code=2)
        if reservation_record or (prior and prior["state"] in ("ARMED", "INSTALLING")):
            info = report(prior)
            try:
                with packages.database(False, suite(session)) as (cache, _):
                    outcome = compare(prior["plan"], packages.versions(cache))
            except (OSError, SystemError, ValueError):
                outcome = "UNKNOWN"
            paired = bool(reservation_record)
            suggested = "CHECK_PACKAGE_STATE"
            if outcome == "BEFORE" and prior["state"] == "ARMED":
                suggested = "REVIEW_RESUME" if paired and not prior.get("permission") else "REVIEW_CANCEL"
            if prior["state"] == "CANCELLED" and paired:
                suggested = "FINISH_CANCELLATION"
            if outcome == "AFTER" and paired and prior["state"] in ("INSTALLING", "VERIFIED"):
                suggested = ("RECONCILE_DOCKER" if prior["plan"].get("sockets") else "VERIFY_INSTALLED")
            return dict(info, reason_code="MAINTENANCE_PENDING" if paired else "INCOMPLETE_CLAIM",
                        package_state=outcome, phase=prior["state"], installer=prior["installer"],
                        unit_active=not stable.scope_empty(ticket(prior)["scope_id"]), changes=0,
                        next_action=suggested,
                        exit_code=2)
        codename = suite(session)
        if component == "security":
            component = packages.distribution(codename)
        with packages.database(False, codename) as (cache, api):
            if component is None:
                inventory = packages.inspect(cache, api, codename)
                facts = runtime(session, active)
                versions = match_runtime(packages.versions(cache))
                clients.aligned(clients.observe())
                return dict(reason_code="HOST_INSPECTED", live_probe=True, changes=0,
                            coolify=facts["coolify"], channel="stable" if active else "reviewed",
                            services=facts["services"]["count"], packages=inventory, runtime=versions,
                            reboot_pending=reboot(), package_index="LOCAL", source="SEPARATE_ADMIN_REGISTRATION",
                            last_package_effect=prior["state"] if prior else None,
                            last_installer=prior["installer"] if prior else None,
                            last_package_plan_id=prior["key"] if prior else None, index_freshness="UNKNOWN")
            plan = snapshot(session, active, cache, api, component)
            info = report({"plan": plan, "key": digest(encode(plan))})
            return dict(info, reason_code="PACKAGE_PLAN" if info["changes"] else "NO_OP")


def verify(plan, session, active, reconnect=None):
    # Docker may still be handing live workloads back to the new daemon.
    # Repeat reads only. Never call the installer to repair a health check.
    deadline = time.monotonic() + 60
    for attempt in range(13):
        with packages.database(False, suite(session)) as (cache, _):
            now = packages.versions(cache)
            require(compare(plan, now) == "AFTER", "CHECK_PACKAGE_STATE")
        try:
            facts = runtime(session, active)
            require(facts == plan["runtime"], "WORKLOAD_DRIFT")
            match_runtime(now)
            if plan["component"] in packages.SYSTEMS:
                # A local APT hook could restart Docker even for a library upgrade.
                # Check both binds again without granting permission to reconnect.
                clients.aligned(clients.observe())
            else:
                require(plan.get("sockets"), "MISSING_SOCKET_EVIDENCE")
                clients.verify(plan["sockets"], reconnect)
            return
        except (OSError, ValueError, subprocess.SubprocessError, stable.Blocked, host.setup_host.Stop) as exc:
            if (plan["component"] != "docker" or attempt == 12 or time.monotonic() + 5 > deadline
                    or str(exc) not in ("HOST_COMMAND_FAILED", "UNHEALTHY", "SENTINEL_STALE",
                                        "RUNTIME_MISMATCH", "CHECK_WORKLOADS")):
                raise Stop("PACKAGES_INSTALLED_VERIFY_HOST") from None
            time.sleep(5)


def transact(mode, component, key, permit=None):
    """The transient unit is the only package writer. Never expire a reservation."""
    scope = Path("/proc/self/cgroup").read_text().strip()
    require(mode in ("apply", "resume") and component in packages.COMPONENTS, "CHECK_INPUTS")
    with locked(True) as (fd, session, active, previous, current):
        codename = suite(session)
        require(component in ("docker", packages.distribution(codename)), "HOST_MISMATCH")
        retry = mode == "resume"
        if permit is not None:
            require(HEX.fullmatch(permit) and component in packages.SYSTEMS, "PERMIT_MISMATCH")
            from scripts import maintenance_permission as permission
        require(retry == bool(current), "PENDING_JOB_REQUIRED" if retry else "MAINTENANCE_PENDING")
        if not retry and previous and previous.get("permission"):
            from scripts import maintenance_permission
            maintenance_permission.accounted(previous)
        required_unit = ticket(previous)["scope_id"] if retry else unit(transaction(key, permit))
        require(scope == "0::/system.slice/" + required_unit, "WRONG_SCOPE")
        if retry:
            require(previous["key"] == key and previous["plan"]["component"] == component
                    and previous["plan"]["code"] == implementation(), "PLAN_CHANGED")
            if permit is not None:
                require(previous.get("permission") == permit
                        and previous["state"] in ("INSTALLING", "VERIFIED"), "PERMIT_MISMATCH")
                with permission.locked() as (_, row):
                    permission.expected(row, permit, previous["plan"])
                    require(row["phase"] in ("ADMITTED", "CHECKED"), "PERMIT_MISMATCH")
                    permission.signed(row, active=False)
            if previous.get("permission") and previous["state"] == "ARMED":
                raise Stop("OWNER_CANCEL_REQUIRED")
            if previous["state"] == "CANCELLED":
                return "CANCELLED"
        with packages.database(True, codename) as (cache, api):
            now = packages.versions(cache)
            state = compare(previous["plan"], now) if retry else "BEFORE"
            require(state != "PARTIAL", "CHECK_PACKAGE_STATE")
            if state == "BEFORE":
                require(not retry or previous["state"] == "ARMED", "CHECK_PACKAGE_STATE")
                plan = snapshot(session, active, cache, api, component)
                require(digest(encode(plan)) == key, "PLAN_CHANGED")
                if not plan["changes"]:
                    return "NO_OP"
                job = {"schema": 1, "key": key, "plan": plan, "state": "ARMED", "installer": "NOT_STARTED"}

                if permit is not None:
                    require(not previous or previous.get("permission") != permit, "PERMIT_USED")
                    job["permission"] = permit
                    with permission.locked() as (_, row):
                        permission.check(row, permit, plan)

                def arm():
                    require(plan["apt"] == packages.apt_configuration(api, codename)
                            and plan["runtime"] == runtime(session, active)
                            and plan["code"] == implementation(), "PLAN_CHANGED")
                    no_move()
                    observed = clients.aligned(clients.observe())
                    if plan["sockets"]:
                        require(observed == plan["sockets"], "WORKLOAD_DRIFT")
                    require(guard.read_reservation(fd, PATH.name, 0) == current and receipt() == previous,
                            "STATE_CHANGED")

                def claim():
                    if not retry:
                        write(job, previous)
                        guard.write_private(fd, PATH.name, 0, guard.encode_json(ticket(job)))
                    sync_claim(fd, job)

                def install(invoke):
                    nonlocal job
                    arm()
                    installing = dict(job, state="INSTALLING", installer="UNKNOWN")
                    if permit is None:
                        claim()
                        write(installing, job)
                        sync_claim(fd, installing)
                    else:
                        with permission.admission(permit, job) as admit:
                            claim()
                            admit()
                            write(installing, job)
                            sync_claim(fd, installing)
                    try:
                        invoke()
                    except Exception:
                        write(dict(installing, installer="FAILED"), installing)
                        raise Stop("INSTALLER_FAILED") from None
                    job = dict(installing, installer="SUCCESS")
                    write(job, installing)

                packages.commit(cache, api, component, plan["changes"], install, codename)
            else:
                require(previous["state"] in ("INSTALLING", "VERIFIED"), "CHECK_PACKAGE_STATE")
                job = previous
        if component == "docker" and job["plan"].get("sockets") and job["state"] == "INSTALLING":
            with packages.database(False, codename) as (cache, _):
                current_versions = packages.versions(cache)
                require(compare(job["plan"], current_versions) == "AFTER", "CHECK_PACKAGE_STATE")
            match_runtime(current_versions)
            no_move()
            sync_claim(fd, job)

            def persist(state):
                nonlocal job
                updated = dict(job, reconnect=state)
                write(updated, job)
                job = updated
                sync_claim(fd, job)

            clients.reconcile(session, job["plan"]["sockets"], job.get("reconnect"), persist)
        verify(job["plan"], session, active, job.get("reconnect"))
        require(guard.read_reservation(fd, PATH.name, 0) == ticket(job), "CLAIM_FAILED")
        verified = dict(job, state="VERIFIED")
        write(verified, job)
        sync_claim(fd, verified)
        return "VERIFIED"


def confirm_release(fd, session, job):
    """Called under the exclusive guard, including after a lost release response."""
    plan = job["plan"]
    require(job.get("permission") and job["state"] == "VERIFIED"
            and plan["installation"] == session["installation_id"] and plan["session"] == digest(encode(session))
            and job["key"] == digest(encode(plan)), "PERMIT_MISMATCH")
    try:
        os.fsync(fd)
    except OSError:
        raise Stop("RELEASE_NOT_DURABLE") from None
    require(guard.read_reservation(fd, PATH.name, 0) is None and receipt() == job
            and stable.scope_empty(ticket(job)["scope_id"]), "REVIEW_BOTH_RECORDS")


def release(fd, doc):
    require(guard.read_reservation(fd, PATH.name, 0) == ticket(doc)
            and receipt() == doc and doc["state"] in ("CANCELLED", "VERIFIED")
            and stable.scope_empty(ticket(doc)["scope_id"]), "VERIFY_SCOPE")
    os.unlink(PATH.name, dir_fd=fd)
    os.fsync(fd)


def end(component, key, cancel=False, *, permit=None, resumed=False):
    with locked(True, allow_unpaired=cancel) as (fd, session, active, job, current):
        require((current or cancel) and job and job["key"] == key and job["plan"]["component"] == component
                and job["plan"]["code"] == implementation(), "PLAN_CHANGED")
        if permit is not None:
            require(not cancel and job.get("permission") == permit, "PERMIT_MISMATCH")
        require(stable.scope_empty(ticket(job)["scope_id"]), "OPERATION_ACTIVE")
        if cancel:
            require(job["state"] == "ARMED" and job["plan"]["installation"] == session["installation_id"]
                    and job["plan"]["session"] == digest(encode(session)), "VERIFY_REQUIRED")
            with packages.database(True, suite(session)) as (cache, _):
                require(compare(job["plan"], packages.versions(cache)) == "BEFORE", "VERIFY_REQUIRED")
                require(runtime(session, active) == job["plan"]["runtime"], "VERIFY_REQUIRED")
                write(dict(job, state="CANCELLED"), job)
                job = dict(job, state="CANCELLED")
        if job["state"] != "CANCELLED":
            require(job["state"] == "VERIFIED", "VERIFY_REQUIRED")
            verify(job["plan"], session, active, job.get("reconnect"))
        if job.get("permission"):
            from scripts import maintenance_permission as authority
            authority.outcome(job, released=False)
        if current:
            sync_claim(fd, job)
            release(fd, job)
        if job.get("permission"):
            authority.outcome(job, released=True)
        cancelled = job["state"] == "CANCELLED"
        result = {"SUCCESS": "PACKAGES_VERIFIED", "FAILED": "VERIFIED_AFTER_INSTALLER_ERROR",
                  "UNKNOWN": "VERIFIED_AFTER_INTERRUPTION", "NOT_STARTED": "CANCELLED"}[job["installer"]]
        review = job["installer"] == "FAILED" or (job["installer"] == "UNKNOWN" and "permission" in job)
        # A delegated resume can only verify an existing installation.
        # Keep the original package list, but count no new upgrades on either path.
        reconciliation = resumed and "permission" in job
        return dict(report(job), reason_code=result, installer=job["installer"],
                    changes=0 if cancelled or reconciliation else len(job["plan"]["changes"]),
                    exit_code=2 if review else 0,
                    next_action="REVIEW_INSTALLER" if review else
                                "REVIEW_REBOOT" if reboot() else "VERIFY_APPLICATION")


def dispatch(action, component, key, *, permit=None):
    require(os.geteuid() == 0, "ON_VPS_ROOT_REQUIRED")
    require(action in ("apply", "resume", "cancel") and component in packages.COMPONENTS, "CHECK_INPUTS")
    service = unit(transaction(key, permit))
    if action == "resume" and permit is None:
        # An administrator may finish verification even if the agent cannot
        # log in. The worker checks the exact job and cgroup under the guard.
        prior = receipt()
        if prior and prior["key"] == key:
            service = ticket(prior)["scope_id"]
    require(stable.scope_empty(service), "OPERATION_ACTIVE")
    if permit is not None:
        require(action in ("apply", "resume") and component in packages.SYSTEMS
                and HEX.fullmatch(permit), "PERMIT_MISMATCH")
    if action == "cancel":
        return end(component, key, cancel=True)
    result = subprocess.run(["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
        "--unit=" + service, "--property=Type=exec", "--property=ExitType=cgroup",
        "--property=KillMode=control-group", "--property=UMask=0077",
        "/usr/bin/python3", "-IB", str(ROOT / "scripts/maintenance_host.py"), action, component, key,
        *([permit] if permit else [])],
        env=host.CLEAN, capture_output=True, stdin=subprocess.DEVNULL)
    # Never surface dpkg, service output or arbitrary text from a subprocess.
    require(0 < len(result.stdout) <= 256, "CHECK_MAINTENANCE")
    out = decode(result.stdout)
    require(set(out) == {"reason_code"} and re.fullmatch("[A-Z0-9_]{1,48}", out["reason_code"]),
            "CHECK_MAINTENANCE")
    code = out["reason_code"]
    if result.returncode:
        raise Stop(code)
    if code == "NO_OP":
        return dict(reason_code=code, plan_id=key, component=component, changes=0, live_probe=True)
    require(code in ("VERIFIED", "CANCELLED"), "CHECK_MAINTENANCE")
    for _ in range(30):
        if stable.scope_empty(service):
            break
        time.sleep(0.2)
    return end(component, key, permit=permit, resumed=action == "resume")


def worker():
    os.umask(0o077)
    result = os.dup(1)
    with open(os.devnull, "wb") as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
    os.environ.clear()
    os.environ.update(packages.ENV)
    status = 2
    try:
        code = transact(*sys.argv[1:])
        status = 0
    except Stop as problem:
        code = str(problem)
    except guard.GuardBusy:
        code = "OPERATION_ACTIVE"
    except (stable.Blocked, host.setup_host.Stop) as exc:
        code = str(exc) if re.fullmatch(r"[A-Z_]{1,48}", str(exc)) else "CHECK_MAINTENANCE"
    except Exception:
        code = "CHECK_MAINTENANCE"
    os.write(result, encode(dict(reason_code=code)))
    os.close(result)
    return status


if __name__ == "__main__":
    raise SystemExit(worker())
