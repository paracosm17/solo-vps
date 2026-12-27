"""Fixed privileged entry point. Only the pinned controller calls this over SSH."""
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import rebuild_capture as source, rebuild_fence as fence, rebuild_journal as ledger
from scripts import rebuild_model as m, rebuild_restore as target
from scripts.existing_common import Stop, decode, digest, encode, require


def access(book):
    """Report in inventory order. Never infer closed access from an absent process."""
    info = book.log["detail"].get("evidence")
    if not info or m.fingerprint(info) != book.log["plan"]["generation"]:
        return ["UNKNOWN"]
    found = []
    for row in info["inventory"]["services"]:
        try:
            app = target.panel.service(row, "target")
            state = app.inspect_state()
            require(app.row["operation"] == book.key and app.row["generation"]
                    == book.log["detail"]["slots"][row["slot"]], "SLOT_CHANGED")
            if app.row["phase"] == "ACTIVE":
                found.append("ACTIVE")
            elif app.row["phase"] == "OPENING":
                grants = state["grants"]
                found.append({(True, True): "BOTH_GRANTED", (True, False): "DB_LOGIN",
                              (False, True): "FILE_OWNER", (False, False): "CLOSED"}[
                    grants["database_login"], grants["application_owns_files"]])
            else:
                found.append("CLOSED" if app.row["phase"] == "STAGED" else "UNKNOWN")
        except Exception:
            found.append("UNKNOWN")
    return found


def status(book):
    if not book.log:
        return dict(reason_code="NO_RECOVERY", changes=0)
    kind = book.log["plan"]["kind"]
    out = dict(phase=book.phase, operation=book.key, changes=0,
               reservation=bool(book.current), public_handoff=False, kind=kind)
    if kind == "capture":
        done = not book.current and book.phase in ("CANCELLED", "CAPTURED")
        return dict(out, reason_code=book.phase if done else "CAPTURE_PENDING", exit_code=0 if done else 2,
                    sha256=book.log["detail"].get("sha256"))
    if book.phase in ("STAGED", "OPENING"):
        out.update(writer_access=access(book), rollback=False)
    try:
        fence.verify()
        if book.phase == "PRIVATE_VERIFIED":
            data = book.log["detail"]
            require(m.fingerprint(data["evidence"]) == book.log["plan"]["generation"], "EVIDENCE_CHANGED")
            target.live_check(book, data["evidence"], data["records"])
            return target.verified(book)
        if book.phase == "ISOLATED":
            reboot = ledger.boot() == book.log["plan"]["boot"]
            return dict(out, reason_code="REBOOT_REQUIRED" if reboot else "ISOLATED",
                        exit_code=2 if reboot else 0, quarantine=True)
        return dict(out, reason_code="INSPECT_PARTIAL_IMPORT" if book.phase == "IMPORTING_PANEL"
                    else "RESTORE_PENDING", quarantine=True, exit_code=2)
    except Exception as error:
        # The successful live check has already verified every writer. Only
        # probe them separately when reporting a failed post-restore status.
        if book.phase == "PRIVATE_VERIFIED":
            out.update(writer_access=access(book), rollback=False)
        check = "OTHER"
        if isinstance(error, subprocess.TimeoutExpired):
            check = "READ_TIMEOUT"
        elif isinstance(error, (Stop, ledger.host.Blocked)) and str(error) in m.FAILED_CHECKS:
            check = str(error)
        return dict(out, reason_code="CHECK_REPLACEMENT", failed_check=check, quarantine="UNKNOWN", exit_code=2)


def handle(request):
    operation = request["action"]
    write = operation in ("capture", "cancel-capture", "return-source", "isolate", "restore")
    require(write or operation in ("status", "capture-plan", "return-source-plan", "isolate-plan", "restore-plan"), "ACTION")
    require(request["code"] == ledger.code(), "CONTROLLER_MISMATCH")
    if write:
        require(request.get("exclusive") is True, "EXCLUSIVE_REQUIRED")
    with ledger.locked(write) as book:
        require(request["pin"] == book.identity["pin"], "HOST_KEY")
        if operation == "status":
            return status(book)
        if operation in ("return-source", "return-source-plan"):
            return source.return_after_boot(book, request)
        if operation in ("capture", "cancel-capture", "capture-plan"):
            return source.capture(book, request)
        if operation in ("isolate", "isolate-plan"):
            require(not write or request.get("console") is True, "CONSOLE_REQUIRED")
            return target.isolation(book, request)
        plan = target.restore_plan(book, request)
        if operation == "restore-plan":
            return plan
        require(request.get("old_host_fenced") is True and request["key"] == plan["plan_id"], "PLAN_CHANGED")
        ledger.require_unit(book.key)
        book.checked()
        # No payload until the target has proved the exact quarantine again
        # under the write lease, on a different boot from the fencing plan.
        sys.stdout.buffer.write(encode(dict(ready=plan["plan_id"], operation=book.key)))
        sys.stdout.buffer.flush()
        raw = sys.stdin.buffer.read(m.LIMIT + 1)
        require(digest(raw) == request["content"], "CORRUPT_TRANSFER")
        return target.apply(book, request, m.validate(raw))


def main():
    os.umask(0o077)
    try:
        require(sys.flags.isolated and os.geteuid() == 0, "PRIVILEGED_HANDLER")
        os.environ.clear()
        os.environ.update(ledger.host.CLEAN)
        line = sys.stdin.buffer.readline(32769)
        require(len(line) <= 32768 and line.endswith(b"\n"), "BAD_REQUEST")
        record = handle(decode(line))
    except (Stop, ledger.host.Blocked, ledger.host.setup_host.Stop) as failure:
        code = str(failure)
        record = dict(reason_code=code if re.fullmatch("[A-Z][A-Z_0-9]{1,54}", code) else "CHECK_HOST", exit_code=2)
    except ledger.guard.GuardBusy:
        record = dict(reason_code="OPERATION_ACTIVE", exit_code=2)
    except Exception:
        record = dict(reason_code="CHECK_RECOVERY", exit_code=2)
    sys.stdout.buffer.write(encode(record))
    return record.get("exit_code", 0)


if __name__ == "__main__":
    raise SystemExit(main())
