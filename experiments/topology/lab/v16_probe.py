"""Disposable guest-only adapter for private addresses, test CA and lost replies."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from unittest.mock import patch

HERE = Path("/root/solo-rebuild")
TOOL = Path("/opt/solo-lab/tests/v16_probe.py")


def main():
    if os.geteuid() or not sys.flags.isolated or Path(__file__).resolve() != TOOL:
        return 91
    sys.path.insert(0, str(TOOL.parent))
    import lab_guest as test
    token, interrupt = sys.argv[1:]
    test.check_guest(token)
    sys.path.insert(0, str(HERE))
    from scripts import rebuild_host as handler, setup_host
    from scripts import rebuild_restore as target, rebuild_journal as journal
    test.need(journal.m.ROOT == HERE and not setup_host.usable_addresses(), "guest or address")
    test.need(interrupt in {"NONE", "FOREIGN_PANEL_KEY", "FOREIGN_DB_KEY", "FOREIGN_REGISTRY",
                            "FOREIGN_SENSOR_IMAGE", "SERVICE_TIMEOUT", "SLOW_APPROVAL",
                            "FIRST_WRITER", "SENSOR_REPLACED", "DEPLOYED", "BEFORE_CLAIM", "AFTER_CLAIM",
                            "PANEL_DATABASE", *journal.RESTORE, *journal.CAPTURE}, "fault")
    run = handler.handle
    bind = target.bind_sensor
    plan = target.restore_plan
    change = journal.Ledger.advance
    publish = journal.first_entry
    opened = target.panel.portable_target.Host.open

    delayed = False

    def checked_plan(book, request):
        nonlocal delayed
        if interrupt == "SLOW_APPROVAL" and request["action"] == "restore" and not delayed:
            test.need(book.phase == "OPENING" and book.current, "not a cold resume")
            journal.require_unit(book.key)
            # Exceed the old 180s limit on the real transport. Delay before
            # rechecking the quarantine and writers, never after approval.
            delayed = True
            time.sleep(190)
            book.checked()
        return plan(book, request)

    def addresses():
        test.check_guest(token)
        return [ip for ip in map(str, setup_host.local_addresses()) if ip == test.GUEST]

    def trust(book, ref):
        bind(book, ref)
        test.wait_for("new sensor", lambda: test.docker(
            "inspect", "-f", "{{.State.Health.Status}}", ref) == "healthy")
        ca = test.CA.read_text()
        if ca.strip() not in test.docker("exec", ref, "cat", "/etc/ssl/certs/ca-certificates.crt"):
            test.docker("exec", "-u", "0", "-i", ref, "sh", "-ec",
                        "cat >> /etc/ssl/certs/ca-certificates.crt", data="\n" + ca)
            test.docker("restart", ref)

    def stop(book, phase, **fields):
        change(book, phase, **fields)
        if interrupt == phase or (interrupt == "DEPLOYED" and phase == "STARTING_SERVICE"
                                  and fields.get("deployed") and not fields.get("starting")):
            journal.require_unit(book.key)
            os._exit(77)

    def claim(fd, name, content):
        if name != journal.RESERVATION.name or interrupt not in ("BEFORE_CLAIM", "AFTER_CLAIM"):
            return publish(fd, name, content)
        receipt = journal.journal()
        test.need(receipt["phase"] == "CLOSING" and receipt["plan"]["kind"] == "capture", "not a source claim")
        journal.require_unit(receipt["key"])
        if interrupt == "AFTER_CLAIM":
            publish(fd, name, content)
        os._exit(77)

    execute_php = target.panel.php
    docker = target.host.docker
    execute = target.compose.pg.run

    def read_service(*args, **kwargs):
        if interrupt == "SERVICE_TIMEOUT" and args == ("docker", "exec", "-i", "coolify", "php") \
                and kwargs.get("failure") == "SERVICE_CONFIGURATION":
            test.need(kwargs["timeout"] == 120, "unexpected service read limit")
            raise subprocess.TimeoutExpired(["test-only"], kwargs["timeout"])
        return execute(*args, **kwargs)

    def inspect(*args, **kwargs):
        result = docker(*args, **kwargs)
        if (interrupt == "FOREIGN_SENSOR_IMAGE"
                and args[:-1] == ("image", "inspect", "-f", "{{.Id}}")
                and args[-1] in {"docker.io/coollabsio/sentinel:" + v for v in target.sensor.START}):
            # Never change a real tag while Coolify can run independent jobs.
            return "sha256:" + "0" * 64
        return result

    def read_panel(body):
        # Exercise the actual comparison inside Coolify without changing
        # the credential in its database or touching the SSH key file.
        check = "if (count($parts)<2"
        if interrupt == "FOREIGN_DB_KEY" and check in body:
            body = body.replace(check, "$parts[1]='test-only-unrelated';\n" + check)
        launch = "StartSentinel::run" in body
        if interrupt == "FOREIGN_REGISTRY":
            # The panel's own boot jobs may restart its sensor independently.
            # Prove that this request never calls the launch action.
            test.need(not launch, "unexpected sensor request")
            if body == target.SENSOR_PROFILE:
                body = body.replace("'docker.io'", "'unrelated.test'")
        result = execute_php(body)
        if interrupt == "SENSOR_REPLACED" and launch:
            receipt = journal.journal()
            test.need(receipt["phase"] == "BINDING_SENSOR", "sensor intent")
            journal.require_unit(receipt["key"])
            os._exit(77)
        return result

    observe_local = target.panel.control.target

    def local(platform):
        result = observe_local(platform)
        if interrupt == "FOREIGN_PANEL_KEY":
            # Change only the reported file identity. Never write a key.
            result["access"]["public"] = journal.m.fingerprint(["unrelated"])
        return result

    original_binding = target.panel.control.bind_fresh

    def bind_after_import(db, prior, original, expected):
        if interrupt == "PANEL_DATABASE":
            receipt = journal.journal()
            test.need(receipt["phase"] == "IMPORTING_PANEL", "control phase")
            journal.require_unit(receipt["key"])
            db.quiet()
            os._exit(77)
        original_binding(db, prior, original, expected)

    def writer(app, op, destination):
        opened(app, op, destination)
        if interrupt == "FIRST_WRITER" and destination:
            journal.require_unit(op)
            os._exit(77)

    def checked(request):
        try:
            return run(request)
        except Exception as error:
            # Only a local, private call trace, no message, values, stack or source.
            frames = [(Path(f.filename).name, f.lineno, f.name)
                      for f in traceback.extract_tb(error.__traceback__)[-8:]]
            proof = TOOL.parent / "rebuild-trace"
            if not proof.is_symlink():
                proof.write_text(json.dumps([type(error).__name__, frames]))
            raise

    with patch.object(setup_host, "usable_addresses", addresses), patch.object(handler, "handle", checked), \
            patch.object(target, "restore_plan", checked_plan), patch.object(journal, "first_entry", claim), \
            patch.object(target.compose.pg, "run", read_service), \
            patch.object(target, "bind_sensor", trust), patch.object(journal.Ledger, "advance", stop), \
            patch.object(target.host, "docker", inspect), patch.object(target.panel, "php", read_panel), \
            patch.object(target.panel.control, "target", local), \
            patch.object(target.panel.control, "bind_fresh", bind_after_import), \
            patch.object(target.panel.portable_target.Host, "open", writer):
        return handler.main()


if __name__ == "__main__":
    raise SystemExit(main())
