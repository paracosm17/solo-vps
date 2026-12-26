"""Prepare one private replacement listener. No primary, origin or DNS writes."""
from contextlib import ExitStack
import http.client
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from scripts import mini_model as model
from scripts import operator_mini as mini
from scripts.mini_model import Blocked, digest, encode, need
from scripts.operator_autopilot import REPLACE, request


def isolated_test(data, trust, leaf):
    # The private Unix socket exists only inside the trusted executor.
    with mini.ssh_options("ingress", data) as ssh, tempfile.TemporaryDirectory(prefix="solo-spare-") as root:
        unix = str(Path(root) / "probe")
        forward = [*ssh[:-1], "-N", "-oExitOnForwardFailure=yes", "-L", unix + ":" + model.PRIVATE_SOCKET, ssh[-1]]
        with subprocess.Popen(forward, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"}) as proc:
            try:
                deadline = time.monotonic() + 12
                while not os.path.exists(unix):
                    need(proc.poll() is None and time.monotonic() < deadline, "PRIVATE_ROUTE")
                    time.sleep(0.1)
                mini.check_ingress(data, {"ca": trust["standby"]}, leaf, unix=unix)
            finally:
                if proc.poll() is None:
                    proc.kill()
    # Negative probe from the workstation to the spare's external listener.
    mini.check_origin(dict(data, prod=data["ingress"]), dict(origin_ca=trust["standby"]))


def ticket(plan, operation, cursor):
    return dict(schema=3, kind="mini", role="ingress", purpose="private_replacement",
                generation=1, plan_id=plan, cursor=cursor, operation=operation if cursor < 3 else None,
                last_operation=operation if cursor == 3 else None)


def progress(record, plan, identity):
    if record is None:
        return 0, None
    op = record.get("last_operation") or record.get("operation")
    cursor = record.get("cursor")
    need(type(cursor) is int and cursor in (1, 2, 3) and isinstance(op, str) and model.HEX.fullmatch(op)
         and encode(record) == encode(ticket(identity if cursor == 3 else plan, op, cursor)),
         "SPARE_DRIFT")
    return cursor, op


def expired(*_):
    raise TimeoutError()


def check_failure(data, trust, grant):
    # Failure here permits a private rehearsal only. Never infer fencing.
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        grant.check()
        previous = signal.signal(signal.SIGALRM, expired)
        try:
            signal.alarm(14)
            mini.probe(data, trust, "ingress")
        except (OSError, http.client.HTTPException, Blocked):
            continue
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
        raise Blocked("PRIMARY_HEALTHY")


def execute(path, action, grant=None, *, hook=None):
    start = time.monotonic()
    data, public, trust = mini.load_profile(path)
    need("standby" in data, "PREPARATION_REQUIRED")
    spare = model.isolated_profile(data)
    remote = model.isolated_profile(public)
    source, controller = mini.sources()
    planning = action == "replacement-plan"
    writing = action == "recover"
    need((planning or writing or action == "replacement-status") and writing == bool(grant), "INVALID_SCOPE")
    if grant:
        need(grant.data["action"] == REPLACE, "INVALID_SCOPE")
        grant.check()
    with ExitStack() as stack:
        prod, check = stack.enter_context(mini.connection("prod", data, public, source, False))
        # The last verified 8/8 commit is also the outage witness. A fresh
        # request must not depend on a connection to the unavailable primary.
        need(isinstance(prod["record"], dict), "ACTIVE_REQUIRED")
        peer = prod["record"].get("ingress_identity")
        member = mini.completion(prod["record"], ingress_identity=peer)
        need(peer and mini.membership_id(public, prod["identity"], peer) == member["plan_id"],
             "MEMBERSHIP_CONFLICT")
        check("verify")
        mini.check_origin(data, trust)
        secondary, rpc = stack.enter_context(mini.connection("ingress", spare, remote, source, False))
        record = secondary.pop("record")
        pointers = [role for role, obs in (("prod", prod), ("standby", secondary))
                    if obs.pop("pointer_conflict", False)]
        need(prod["machine"] != secondary["machine"] and secondary["wg"] == data["standby"]["peer"]
             and prod["standby"] == secondary["peer"], "PEER_MISMATCH")
        identity = digest(encode(dict(profile=public, origin=prod["identity"], spare=secondary["identity"],
                                      membership=prod["record"])))
        intent = digest(encode(dict(identity=identity, origin=prod, spare=dict(secondary, leaf=None),
                                    code=controller, protocol=digest(Path(__file__).read_bytes()), action=REPLACE)))
        plan = digest(encode(dict(intent=intent, leaf=secondary["leaf"])))
        if grant:
            need(grant.data["intent"] == intent and grant.plan == plan, "PERMIT_MISMATCH")
        cursor, operation = progress(record, intent, identity)
        report = dict(plan_id=plan, completed=cursor, total=3, generation=1, traffic="UNCHANGED",
                      old_ingress="FENCING_UNPROVEN", origin="VERIFIED", restore="NOT_PERFORMED",
                      next_action="REVIEW_TRAFFIC_HANDOFF", changes=3-cursor)
        if pointers:
            report.update(warnings=["POINTER_CONFLICT"], preserved_home_on=pointers)
        if operation:
            report["operation"] = operation
        mini.check_origin(dict(spare, prod=spare["ingress"]), dict(origin_ca=trust["standby"]))
        if cursor == 3:
            rpc("verify")
            isolated_test(spare, trust, secondary["leaf"])
            if writing:
                need(grant.operation == operation and grant.plan == plan, "PERMIT_MISMATCH")
                with grant.acquire(pending=False, completed=True) as finished:
                    report.update(coverage="REPEAT" if finished else "RECHECK")
            return dict(report, reason_code="REPLACEMENT_READY", coverage=report.get("coverage", "RECHECK"))
        if planning:
            permit = dict(request(REPLACE, plan), intent=intent)
            if operation:
                permit["operation"] = operation
            return dict(report, reason_code="REPLACEMENT_PLAN", permit=permit,
                        next_action="OWNER_SIGNATURE")
        if not writing:
            return dict(report, reason_code="RESUME_REQUIRED" if cursor else "STANDBY_INACTIVE",
                        next_action="CHECK_PERMIT", request_ok=False)
        need(grant.plan == plan and operation in (None, grant.operation), "PERMIT_MISMATCH")
        if not cursor:
            check_failure(data, trust, grant)
        # Reopen the standby under its own exclusive lease. Prod remains locked
        # for observation, and every prod RPC is read-only.
        stack.close()
        with mini.connection("prod", data, public, source, False) as (again, audit):
            again.pop("pointer_conflict", None)
            need(again == prod, "MEMBERSHIP_CONFLICT")
            audit("verify")
            mini.check_origin(data, trust)
            with grant.acquire(pending=cursor != 0, completed=False):
                grant(plan, operation)
                with mini.connection("ingress", spare, remote, source, True) as (observed, rpc):
                    observed.pop("pointer_conflict", None)
                    need(observed.pop("record") == record and observed == secondary, "SPARE_DRIFT")
                    for step in range(cursor, 3):
                        if step:
                            grant(plan, grant.operation)
                            rpc("prepare" if step == 1 else "activate")
                            if step == 2:
                                rpc("verify")
                                isolated_test(spare, trust, secondary["leaf"])
                                audit("verify")
                                mini.check_origin(data, trust)
                        if hook:
                            hook(step, "before_receipt")
                        grant(plan, grant.operation)
                        after = ticket(identity if step == 2 else intent, grant.operation, step+1)
                        rpc("record", before=record, after=after)
                        record = after
                        if hook:
                            hook(step, "committed")
    return dict(report, reason_code="REPLACEMENT_READY", completed=3, operation=grant.operation,
                coverage="RESUMED" if cursor else "FULL",
                elapsed_ms=round((time.monotonic()-start)*1000))
