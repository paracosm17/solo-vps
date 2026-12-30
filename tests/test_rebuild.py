"""Independent, network-free tests for protected generations and cold replacement."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Box
import unittest
from unittest.mock import patch

from scripts import coolify_instance_restore as instance
from scripts import operator_rebuild as cli, portable_files
from scripts import rebuild_capture as capture, rebuild_compose as compose, rebuild_fence as fence
from scripts import rebuild_host as host, rebuild_journal as ledger, rebuild_model as model
from scripts import rebuild_control as control, rebuild_restore as restore, rebuild_sensor as sensor_check
from scripts.coolify_release import load_release
from scripts.existing_common import Stop, digest, encode
from tests.test_coolify_sentinel_inspect import fixture as sensor_fixture

A, B, C, D = [c * 64 for c in "abcd"]


def reviewed_sensor():
    info = generation()["info"]
    info["platform"]["images"]["coolify-sentinel"] = load_release()["sentinel"]["image_id_x86_64"]
    return info


def generation():
    image, postgres = "sha256:" + A, "sha256:" + B
    control = dict(dump=model.pack(b"PGDMP-control"), environment=model.pack(b"source"),
                   marker=model.pack(b"fixture"), key=B, uuid=A[:20], records=D)
    files = {"file": [0o600, model.pack(b"text")]}
    dataset = dict(size=4, files=files, proof=portable_files.proof(A, files), db=A, dump=model.pack(b"PGDMP-db"))
    host = dict(machine=A, installation=B, pin=C, domain=D)
    platform = dict(version=model.VERSION, images=dict.fromkeys(model.PLATFORM, image))
    spec = dict(schema=model.FORMAT, recipient="age1" + "a" * 58,
                services=[dict(slot=slot, service=sid, image=image, postgres=postgres)
                          for slot, sid in [("notes", "a" * 20), ("photos", "b" * 20)]])
    info = dict(schema=model.GENERATION, source=host, captured=1, operation=D, platform=platform,
                panel=model.fingerprint(control), inventory=spec,
                data={r["slot"]: dict(command=D, proof=dataset["proof"], dump=digest(b"PGDMP-db"), config=A)
                      for r in spec["services"]})
    return dict(info=info, services={k: deepcopy(dataset) for k in info["data"]}, panel=control)


class GenerationTests(unittest.TestCase):
    def test_all_members_are_required(self):
        doc = generation()
        self.assertEqual(model.validate(encode(doc)), doc)
        for part, key in ((doc, "services"), (doc["services"], "notes"),
                          (doc["info"]["data"], "photos"), (doc["panel"], "key"),
                          (doc["info"]["platform"]["images"], "coolify-sentinel")):
            previous = part.pop(key)
            with self.assertRaises(Stop):
                model.validate(encode(doc))
            part[key] = previous

    def test_tampering(self):
        doc = generation()
        for part, key, bad in ((doc["services"]["notes"], "dump", model.pack(b"PGDMP-other")),
                               (doc["services"]["photos"], "files", {"file": [0o600, model.pack(b"test")]}),
                               (doc["panel"], "dump", model.pack(b"PGDMP-other")),
                               (doc["info"], "captured", 10**12)):
            before, part[key] = part[key], bad
            with self.assertRaises(Stop):
                model.validate(encode(doc))
            part[key] = before
        with self.assertRaises(Stop):
            model.validate(b'{"info":{},' + encode(doc)[1:])

    def test_total_size_is_checked_across_slots(self):
        with patch.object(model, "APP_LIMIT", 19), self.assertRaisesRegex(Stop, "GENERATION_LIMIT"):
            model.validate(encode(generation()))

    def test_no_substitution(self):
        orig = generation()["info"]["source"]
        other = dict(machine=B, installation=C, pin=D, domain=D)
        model.distinct(orig, other)
        for key in ("installation", "machine", "pin", "domain"):
            with self.assertRaises(Stop):
                model.distinct(orig, dict(other, **{key: orig[key] if key != "domain" else A}))

    def test_matching_system_required_before_isolation_and_on_resume(self):
        target = dict(machine=B, installation=C, pin=D, domain=D)
        for source in (None, "ubuntu-26.04-amd64", "debian-13-amd64"):
            doc = generation()
            info = doc["info"]
            if source:
                info["schema"] = model.TYPED_GENERATION
                info["source"]["system"] = source
            self.assertEqual(model.validate(encode(doc)), doc)
            captured = Box(identity=info["source"], log={"plan": {"kind": "capture"}})
            with self.assertRaisesRegex(Stop, "NEW_MACHINE_REQUIRED"):
                restore.isolation(captured, {"info": info, "sha256": A})
            for dest in model.worker_model.SYSTEMS:
                new = dict(target, system=dest)
                if dest == (source or model.LEGACY_SYSTEM):
                    model.distinct(info["source"], new)
                    continue
                book = Box(current=True, identity=new, phase="OPENING", log={
                    "plan": dict(kind="restore", archive=A, generation=model.fingerprint(info), code=ledger.code())})
                for step in (restore.isolation, restore.restore_plan):
                    with self.subTest(source=source, dest=dest, step=step.__name__), \
                            self.assertRaisesRegex(Stop, "HOST_MISMATCH"):
                        step(book, {"info": info, "sha256": A})
            info["schema"] = model.GENERATION if source else model.TYPED_GENERATION
            with self.assertRaises(Stop):
                model.validate_report(info)
        for system in ("debian-12-amd64", "ubuntu-24.04-arm64", None, []):
            info = generation()["info"]
            info["schema"] = model.TYPED_GENERATION
            info["source"]["system"] = system
            with self.assertRaisesRegex(Stop, "HOST_MISMATCH"):
                model.validate_report(info)

    def test_declaration_cannot_repeat_a_service(self):
        spec = generation()["info"]["inventory"]
        spec["services"][1]["service"] = spec["services"][0]["service"]
        with self.assertRaisesRegex(Stop, "DUPLICATE"):
            model.owner(spec)

    def test_archive_pin_before_identity_or_decrypt(self):
        args = Box(sha256=A, archive=Path("/unused"))
        with patch.object(cli, "read", return_value=b"other") as read, \
                patch.object(cli.subprocess, "run") as run, self.assertRaisesRegex(Stop, "ARCHIVE_MISMATCH"):
            cli.decrypt(args)
        read.assert_called_once()
        run.assert_not_called()

    def test_current_service_not_arbitrary_saved_compose(self):
        row = {"slot": "notes"}
        raw = compose.TEMPLATE.read_text().replace("/blog/", "/notes/")
        command, refs = compose.profile(row, raw)
        self.assertEqual(command, model.fingerprint(["python3", "-IB", "/app/server.py"]))
        self.assertEqual(set(refs), {"web", "database"})
        for original, bad in (("/notes/gate", "/other/gate"), ("runner.py", "start.py"),
                              ("web:", "web:\n    privileged: true"), ("web:", "web: {}\n  web:"),
                              ("web:", "web:\n    ports: ['8080:8080']"),
                              ("web:", "web:\n    build: ."), ("web:", "web:\n    pull_policy: always")):
            with self.assertRaises(Stop):
                compose.profile(row, raw.replace(original, bad, 1))

    def test_loaded_not_different_image(self):
        refs = {"web": "app:1", "database": "pg:1"}
        with patch.object(compose.host, "docker", return_value="sha256:" + A), \
                self.assertRaisesRegex(Stop, "SERVICE_IMAGE"):
            compose.image_ids(generation()["info"]["inventory"]["services"][0], refs)

    def test_claim_is_scoped_to_one_plan(self):
        record = ledger.ticket(dict(installation_id=C[:32]), A)
        for patch_fields in ({"operation_id": B}, {"scope_id": ledger.unit(B)}, {"operation_kind": "maintenance"},
                             {"request_sha256": "sha256:" + C}, {"generation": 2, "predecessor_sha256": "sha256:" + B}):
            with self.assertRaises(ledger.guard.GuardError):
                ledger.guard.validate_reservation(dict(record, **patch_fields))


class GateTests(unittest.TestCase):
    def test_source_preview_rejects_replaced_sensor_and_mixed_readings(self):
        platform = reviewed_sensor()["platform"]
        image = platform["images"]["coolify-sentinel"]
        components = {"agent_id": image, "sentinel": "1.1.5"}
        book = Box(phase=None, current=False, session={}, common=lambda _: {})
        raw = dict(version=model.VERSION, components=components, environment=A)
        with patch.object(model, "owner", return_value={"services": []}), patch.object(capture.os, "access", return_value=True), \
                patch.object(capture.host, "inspect", return_value=raw), patch.object(capture, "panel") as panel, \
                patch.object(capture, "scope", return_value=dict(platform=platform, key=A)), \
                patch.object(sensor_check, "instance") as current:
            panel.instance.parse_env.return_value = {"APP_KEY": "test"}
            panel.control.database.return_value = "t"
            panel.credentials.return_value = {"key": B}
            current.side_effect = [A, A, B, C, C]
            self.assertEqual(capture.preview(book, {})["observed"]["platform"], platform)
            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                capture.preview(book, {})
            components.update(sentinel="1.1.10", agent_id=sorted(sensor_check.SENTINEL_110_IDS)[0])
            with self.assertRaisesRegex(Stop, "SENTINEL_PROFILE"):
                capture.preview(book, {})

    def test_fence_does_not_accept_partial_controls(self):
        fence.verify_text(fence.NUMERIC)
        for change in ("hook output", "hook forward", "hook prerouting", "ct direction 1", "tcp dport 22", "policy drop"):
            with self.assertRaisesRegex(Stop, "QUARANTINE_DRIFT"):
                fence.verify_text(fence.NUMERIC.replace(change, "", 1))
        for change in ("docker.service", "docker.socket", "containerd.service"):
            self.assertIn(change, fence.CONFIG.split("RequiredBy=")[1].split())
        self.assertIn("ExecStartPost=", fence.CONFIG)

    def test_readiness_handshake_has_an_absolute_timeout(self):
        left, right = os.pipe()
        with os.fdopen(left, "rb") as response, os.fdopen(right, "wb", buffering=0) as sender:
            sender.write(b"{")
            with self.assertRaisesRegex(Stop, "RETRY_STATUS"):
                cli.handshake(response, seconds=.02)

    def test_cold_resume_budget_is_local_and_does_not_reset_on_fragments(self):
        info = generation()["info"]
        seconds = cli.ready_limit({"services": 2}, info)
        self.assertEqual(seconds, 660)
        for value in (None, 1, 3, True, 2.0, "2"):
            with self.assertRaisesRegex(Stop, "BAD_REPLY"):
                cli.ready_limit({"services": value}, info)
        for count in (0, 5):
            with self.assertRaisesRegex(Stop, "BAD_REPLY"):
                cli.ready_limit({"services": count}, {"data": dict.fromkeys(range(count))})
        self.assertEqual(cli.ready_limit({"services": 4}, {"data": dict.fromkeys("abcd")}), 1140)
        pipe = Box(fileno=lambda: 123)
        with patch.object(cli.time, "monotonic", side_effect=[10, 10, 200, 671]), \
                patch.object(cli.select, "select", return_value=([pipe], [], [])) as ready, \
                patch.object(cli.os, "read", side_effect=[b"{", b" ", b"}\\n"]):
            with self.assertRaisesRegex(Stop, "RETRY_STATUS"):
                cli.handshake(pipe, seconds)
            self.assertEqual([c.args[-1] for c in ready.call_args_list], [660, 470])

    def test_refusal_never_sends_payload(self):
        child = """import os, sys,json
first=sys.stdin.buffer.readline()
print('{"reason_code":"QUARANTINE_DRIFT","exit_code":2}',flush=True)
data=sys.stdin.buffer.read()
sys.exit(90 if data else 2)"""
        answer = cli.exchange([sys.executable, "-IBc", child], dict(action="restore"),
                              data=b"private", expected={"ready": A})
        self.assertEqual(answer["reason_code"], "QUARANTINE_DRIFT")

    def test_control_confirmation_and_payload_are_distinct(self):
        child = """import sys,json
first=sys.stdin.buffer.readline()
print('{"ready":true}',flush=True)
data=sys.stdin.buffer.read()
print('{"reason_code":"PRIVATE_VERIFIED"}')
sys.exit(0 if data==b"private" else 2)"""
        result = cli.exchange([sys.executable, "-IBc", child], {}, data=b"private", expected={"ready": True})
        self.assertEqual(result, {"reason_code": "PRIVATE_VERIFIED"})

    def test_fresh_boot_and_live_reservation(self):
        book = Box(phase="ISOLATED", current=True, log=dict(plan=dict(boot=A)))
        with patch.object(fence, "verify"), patch.object(ledger, "boot", return_value=A), \
                self.assertRaisesRegex(Stop, "REBOOT_REQUIRED"):
            restore.isolated(book)
        book.current = None
        with patch.object(fence, "verify"), self.assertRaisesRegex(Stop, "ISOLATION_NOT_CONFIRMED"):
            restore.isolated(book)

    def test_timeout_preserves_phase_without_claiming_a_live_result(self):
        info = generation()["info"]
        book = Box(phase="PRIVATE_VERIFIED", current=True, key=A, log=dict(
            plan=dict(kind="restore", generation=model.fingerprint(info)),
            detail=dict(evidence=info, records={}, slots={"notes": B, "photos": B})))
        timeout = subprocess.TimeoutExpired(["private-input"], 120)
        with patch.object(compose.pg, "run", side_effect=timeout) as call:
            with self.assertRaisesRegex(Stop, "^SERVICE_READ_TIMEOUT$"):
                compose.saved(info["inventory"]["services"][0])
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.kwargs["timeout"], 120)
        with patch.object(fence, "verify"), patch.object(host, "access", return_value=["ACTIVE", "UNKNOWN"]) as read, \
                patch.object(restore, "live_check") as live:
            self.assertEqual(host.status(book)["reason_code"], "PRIVATE_VERIFIED")
            read.assert_not_called()
            for error, code in ((timeout, "READ_TIMEOUT"), (Stop("SERVICE_READ_TIMEOUT"), "SERVICE_READ_TIMEOUT"),
                                (Stop("private-input"), "OTHER"), (ValueError("private-input"), "OTHER")):
                live.side_effect = error
                result = host.status(book)
                self.assertEqual((result["reason_code"], result["phase"], result["exit_code"]),
                                 ("CHECK_REPLACEMENT", "PRIVATE_VERIFIED", 2))
                self.assertEqual(result["failed_check"], code)
                self.assertEqual(result["quarantine"], "UNKNOWN")
                self.assertEqual(result["writer_access"], ["ACTIVE", "UNKNOWN"])
                self.assertFalse(result["public_handoff"] or result["rollback"] or result["changes"])
                self.assertNotIn("private-input", str(result))

    def test_empty_replacement_pins_checked_sensor_profile_not_the_disposable_container(self):
        info = reviewed_sensor()
        book = Box(identity={}, session=dict(admin="ops", domain="panel.example.org"))
        local = dict(access=dict(uuid=digest(A.encode()), public=B))
        checked = dict(sentinel="1.1.5", agent_id=info["platform"]["images"]["coolify-sentinel"])
        with patch.object(model, "distinct"), patch.object(restore, "sensor_preflight") as preflight, \
                patch.object(restore.os.path, "lexists", return_value=False), \
                patch.object(restore, "panel") as panel, patch.object(restore, "host") as runtime:
            panel.database.return_value = ({}, A)
            panel.images.return_value = info["platform"]
            panel.control.target.return_value = local
            panel.container.return_value = D
            runtime.identify.return_value = {"version": model.VERSION}
            runtime.private.return_value = runtime.marker.return_value = b"marker"
            runtime.ENV.read_bytes.return_value = b"test"
            runtime.components.return_value = checked
            sensors = iter([B, B, C, C, B, C, B, B])
            runtime.docker.side_effect = lambda *args: (
                args[-1] if args[0] == "image" else f"{next(sensors)} {checked['agent_id']} true")
            first = restore.empty(book, info)
            self.assertEqual(restore.empty(book, info), first)
            self.assertEqual(first["agent_image"], checked["agent_id"])
            self.assertEqual(preflight.call_count, 2)
            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                restore.empty(book, info)
            for change in (dict(sentinel="1.1.10"), dict(agent_id="sha256:" + C)):
                runtime.components.return_value = {**checked, **change}
                with self.assertRaisesRegex(Stop, "SENTINEL_PROFILE"):
                    restore.empty(book, info)

    def test_no_sql_replay_after_ambiguous_import(self):
        info = generation()["info"]
        book = Box(current=True, identity=dict(machine=B, installation=C, pin=D, domain=D),
                   phase="IMPORTING_PANEL", log={
            "plan": dict(kind="restore", archive=A, generation=model.fingerprint(info), code=ledger.code()),
            "detail": {}})
        with patch.object(restore, "isolated"), self.assertRaisesRegex(Stop, "INSPECT_PARTIAL"):
            restore.restore_plan(book, {"info": info, "sha256": A})

    def test_interrupted_opening_after_reboot_needs_another_plan_for_the_same_operation(self):
        info = generation()["info"]
        book = Box(current=True, key=C, phase="OPENING", identity=dict(machine=B, installation=C, pin=D, domain=D),
                   log={"plan": dict(kind="restore", archive=A, generation=model.fingerprint(info), code=ledger.code()),
                        "detail": dict(evidence=info)})
        detail = book.log["detail"]
        req = {"info": info, "sha256": A}
        with patch.object(restore, "isolated"), patch.object(ledger, "boot", return_value=B) as boot, \
                patch.object(restore, "staged", return_value=[dict(data="checked")]) as staged:
            prior = restore.restore_plan(book, req)
            detail["approval"] = prior["plan_id"]
            self.assertEqual(restore.restore_plan(book, req), prior)
            staged.assert_not_called()
            boot.return_value = D
            new = restore.restore_plan(book, req)
            self.assertNotEqual(new["plan_id"], prior["plan_id"])
            self.assertEqual(new["reason_code"], "REAUTHORIZE_OPENING")
            self.assertEqual(new["operation"], prior["operation"])
            staged.return_value = [dict(data="different")]
            self.assertNotEqual(restore.restore_plan(book, req)["plan_id"], new["plan_id"])
            fresh, renewal = restore.consent(book, info)
            detail.update(approval=fresh, renewal=renewal, renewed_boot=D)
            self.assertEqual(restore.restore_plan(book, req)["plan_id"], fresh)
            detail["approval"] = A
            with self.assertRaisesRegex(Stop, "APPROVAL_MISMATCH"):
                restore.restore_plan(book, req)
            boot.return_value = A
            book.phase = "IMPORTING_DATA"
            with self.assertRaisesRegex(Stop, "REVIEW_REBOOT"):
                restore.restore_plan(book, req)

    def test_partial_writers_are_visible_or_unknown(self):
        info = generation()["info"]
        def app(phase, login, uid):
            return Box(row=dict(operation=A, generation=B, phase=phase), inspect_state=lambda: {
                "grants": {"database_login": login, "application_owns_files": uid}})
        book = Box(key=A, log=dict(plan=dict(generation=model.fingerprint(info)),
                   detail=dict(evidence=info, slots=dict(notes=B, photos=B))))
        with patch.object(restore.panel, "service", side_effect=[app("ACTIVE", True, True),
                                                                app("OPENING", True, False)]):
            self.assertEqual(host.access(book), ["ACTIVE", "DB_LOGIN"])
        with patch.object(restore.panel, "service", side_effect=[app("STAGED", False, False), OSError()]):
            self.assertEqual(host.access(book), ["CLOSED", "UNKNOWN"])

    def test_slot_publication_and_interrupted_commit(self):
        for count in (2, 4):
            for fault in (True, False):
                with self.subTest(count=count, fault=fault), tempfile.TemporaryDirectory() as tmp:
                    records = {}
                    slots = [dict(slot=s) for s in ("a", "b", "c", "d")[:count]]
                    staged = dict(info=dict(inventory=dict(services=slots)))
                    book = Box(key=A, log=dict(detail={}))
                    synced = [encode(book.log)]
                    interrupted = []

                    def matches():
                        self.assertEqual(encode(book.log), synced[-1])

                    def advance(phase, **fields):
                        matches()
                        if fault and not interrupted and len(records) == 2:
                            interrupted.append(True)
                            raise InterruptedError
                        book.log["detail"].update(fields)
                        synced.append(encode(book.log))

                    def create(name, seed):
                        self.assertNotIn(name, records)
                        (Path(tmp) / name).mkdir()
                        records[name] = seed

                    def verify(name, seed):
                        self.assertEqual(records[name], seed)
                        return dict(phase="EMPTY")

                    book.checked = matches
                    book.advance = advance
                    with patch.object(restore, "isolated"), patch.object(restore, "approved_compose"), \
                            patch.object(restore.compose, "saved"), patch.object(restore.panel, "service_action"), \
                            patch.object(restore.panel, "inventory"), patch.object(restore.slots, "BASE", Path(tmp)), \
                            patch.object(restore, "init_slot", create), patch.object(restore, "verify_slot", verify):
                        if fault:
                            with self.assertRaises(InterruptedError):
                                restore.prepare_slots(book, staged)
                            matches()
                        restore.prepare_slots(book, staged)
                    self.assertEqual(book.log["detail"]["slots"], records)
                    self.assertEqual(len(records), count)


class ControlTests(unittest.TestCase):
    def test_control_database_excludes_libpq_redirection(self):
        good = ["PGDATA=/var/lib/postgresql/data", "POSTGRES_USER=owner", "POSTGRES_DB=panel"]
        mount = dict(Type="volume", Name="coolify-db", Destination="/var/lib/postgresql/data", RW=True)
        db = dict(Id=A, Name="/coolify-db", State=dict(Running=True), Config=dict(Env=good), Mounts=[mount])
        self.assertEqual(control.connection(db), (A, "owner", "panel"))
        for option in ("PGSERVICE=other", "PGPORT=5433", "PGHOSTADDR=192.0.2.1", "PGOPTIONS=-cport=5433"):
            with self.subTest(option=option), self.assertRaisesRegex(Stop, "CONTROL_ENDPOINT"):
                control.connection(dict(db, Config=dict(Env=[*good, option])))
        with patch.object(control.host, "docker", return_value=encode([db])), \
                patch.object(control.pg, "run", return_value=b"1234567890123456789") as run:
            local = control.LocalDatabase()
            local.sql("SELECT 1")
            args = run.call_args.args
            self.assertEqual(args[:9], (*control.DOCKER, "exec", "-i", A, "/usr/bin/env", "-i", control.PATH))
            self.assertEqual(args[-9:], ("-w", "-h", "/var/run/postgresql", "-p", "5432",
                                         "-U", "owner", "-d", "panel"))
            self.assertEqual(run.call_args.kwargs["data"], b"SELECT 1\n")

    def test_no_authority_inherited_from_source(self):
        with tempfile.TemporaryDirectory() as directory:
            auth = Path(directory) / "authorized_keys"
            current = b"ssh-ed25519 synthetic-local\n"
            auth.write_bytes(current)
            auth.chmod(0o600)
            old, new = digest(b"synthetic-old"), digest(b"synthetic-local")
            with patch.object(control, "AUTH", auth):
                self.assertEqual(control.authorized(new, old), digest(current))
                auth.write_bytes(current + b'from="127.0.0.1" ssh-ed25519 synthetic-old\n')
                with self.assertRaisesRegex(Stop, "ADMIN_ACCESS"):
                    control.authorized(new, old)

                for data in (b"# " + current, b"ssh-ed25519 other synthetic-local\n", current * 2):
                    auth.write_bytes(data)
                    with self.assertRaisesRegex(Stop, "ADMIN_ACCESS"):
                        control.authorized(new, old)

    def test_only_exact_encryption_history_on_disk_and_in_restarted_panel(self):
        current = "base64:" + "A" * 43 + "="
        old = "base64:" + "B" * 43 + "="
        source = dict(APP_KEY=current, APP_PREVIOUS_KEYS=old)
        expected = control.key_ids(source)
        live = [f"{k}={v}" for k, v in source.items()]
        with patch.object(instance, "parse_env", return_value=source) as file, \
                patch.object(control.host, "docker") as docker:
            control.history(expected, live=False)
            docker.assert_not_called()
            docker.return_value = encode(live)
            control.history(expected)
            for change in ("", old + "," + current, current, "base64:" + "C" * 43 + "="):
                file.return_value = dict(source, APP_PREVIOUS_KEYS=change)
                with self.assertRaisesRegex(Stop, "KEY_HISTORY"):
                    control.history(expected, live=False)
                file.return_value = source
                docker.return_value = encode([live[0], "APP_PREVIOUS_KEYS=" + change])
                with self.assertRaisesRegex(Stop, "KEY_HISTORY"):
                    control.history(expected)
            docker.return_value = encode([*live, live[0]])
            with self.assertRaisesRegex(Stop, "KEY_HISTORY"):
                control.history(expected)

    def test_exact_sensor_generation_version_tag_and_post_import_process(self):
        source = load_release()["sentinel"]
        profiles = {"1.1.5": [source["image_id_x86_64"], source["image_config_id_x86_64"]],
                    "1.1.10": sorted(sensor_check.SENTINEL_110_IDS)}
        info = generation()["info"]
        platform = info["platform"]
        with self.assertRaisesRegex(Stop, "SENTINEL_PROFILE"):
            restore.sensor_image(info)
        for expected, images in profiles.items():
            other = "1.1.10" if expected == "1.1.5" else "1.1.5"
            for image in images:
                platform["images"]["coolify-sentinel"] = image
                sensor_check.match({"sentinel": expected, "agent_id": image}, platform)
                for version, wrong in ((other, image), (other, profiles[other][0]),
                                       (expected, next(d for d in images if d != image))):
                    with self.assertRaisesRegex(Stop, "SENTINEL_PROFILE"):
                        sensor_check.match({"sentinel": version, "agent_id": wrong}, platform)
                tag = "docker.io/coollabsio/sentinel:" + expected
                with patch.object(restore.host, "docker", return_value=image) as docker:
                    restore.sensor_image(info)
                    self.assertEqual(docker.call_args.args[-1], tag)
                    docker.return_value = profiles[other][0]
                    with self.assertRaisesRegex(Stop, "SENTINEL_DRIFT"):
                        restore.sensor_image(info)
                    rows = sensor_fixture()
                    rows[0].update(Id=B, Image=image)
                    rows[0]["Config"]["Image"] = tag
                    for actual, domain in ((expected, "coolify.example.com"), (other, "coolify.example.com"),
                                           (expected, "wrong.example.com")):
                        docker.side_effect = [encode(rows), actual]
                        if actual == expected and domain == "coolify.example.com":
                            sensor_check.verify(B, platform, domain)
                        else:
                            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                                sensor_check.verify(B, platform, domain)
                        self.assertEqual(docker.call_args.args[:2], ("exec", B))

    def test_observed_patch_start_is_literal_and_tag_drift_after_intent_stops_before_call(self):
        info = generation()["info"]
        image = sorted(sensor_check.SENTINEL_110_IDS)[0]
        info["platform"]["images"]["coolify-sentinel"] = image
        with patch.object(restore.panel, "php") as php, patch.object(restore, "running_sensor", return_value=A), \
                patch.object(restore.host, "docker", return_value=image) as docker:
            intents = []
            book = Box(advance=lambda phase, **kw: intents.append((phase, kw)))
            restore.start_sensor(book, info)
            self.assertEqual(intents, [("BINDING_SENSOR", {"sensor_before": A})])
            self.assertIn("StartSentinel::run($server, true, '1.1.10')", php.call_args.args[0])
            php.reset_mock()
            docker.side_effect = [image, "sha256:" + C]
            with self.assertRaisesRegex(Stop, "SENTINEL_DRIFT"):
                restore.start_sensor(book, info)
            php.assert_called_once_with(restore.SENSOR_PROFILE)

    def test_registry_rejection_must_not_publish_an_ambiguous_launch(self):
        info = reviewed_sensor()
        phases = []
        book = Box(advance=lambda phase, **kw: phases.append((phase, kw)))
        with patch.object(restore, "sensor_image"), patch.object(restore.panel, "php") as php, \
                patch.object(restore, "running_sensor", return_value=B):
            php.side_effect = Stop("PANEL_ACTION")
            with self.assertRaisesRegex(Stop, "PANEL_ACTION"):
                restore.start_sensor(book, info)
            self.assertEqual(phases, [])
            php.assert_called_once_with(restore.SENSOR_PROFILE)
            self.assertNotIn("StartSentinel", php.call_args.args[0])
            php.side_effect = (None, Stop("PANEL_ACTION"))
            with self.assertRaisesRegex(Stop, "PANEL_ACTION"):
                restore.start_sensor(book, info)
            self.assertEqual(phases, [("BINDING_SENSOR", dict(sensor_before=B))])
            self.assertTrue(php.call_args.args[0].startswith(restore.SENSOR_PROFILE))
            self.assertIn("StartSentinel", php.call_args.args[0])

    def test_automatic_restart_before_intent_does_not_confirm_a_lost_launch(self):
        info = generation()["info"]
        detail = {}
        book = Box(log=dict(plan=dict(target=dict(agent=A)), detail=detail))
        book.advance = lambda phase, **values: detail.update(values)
        with patch.object(restore, "sensor_preflight"), patch.object(restore, "sensor_image"), \
                patch.object(sensor_check, "version", return_value="1.1.5"), patch.object(restore.panel, "php") as php, \
                patch.object(restore.panel, "images", return_value=info["platform"]), \
                patch.object(restore.host, "docker") as docker:
            def sensor(ref, image=A):
                return f"{ref} sha256:{image} true"

            docker.return_value = sensor(B)
            restore.start_sensor(book, info)
            self.assertEqual(detail, dict(sensor_before=B))
            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                restore.changed_sensor(book, info)
            for ref in (sensor(C, B), sensor(C).replace("true", "false")):
                docker.return_value = ref
                with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                    restore.changed_sensor(book, info)
            docker.return_value = sensor(C)
            self.assertEqual(restore.changed_sensor(book, info), C)
            detail.clear()
            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                restore.changed_sensor(book, info)
            php.assert_called_once()
            docker.side_effect = [sensor(B), sensor(C)]
            with self.assertRaisesRegex(Stop, "CHECK_SENSOR"):
                restore.start_sensor(book, info)
            php.assert_called_once()
            # An independent replacement after the intent can be reconciled.
            # Its presence does not establish who launched it.
            docker.side_effect = None
            docker.return_value = sensor(C)
            self.assertEqual(restore.changed_sensor(book, info), C)
            php.assert_called_once()

    def test_heartbeat_rechecks_the_private_members_and_the_running_process(self):
        info = generation()["info"]
        detail = dict(sensor_after=B, sensor_imported=12, sensor_bound=14)
        book = Box(key=C, session=dict(domain="panel.example.org"), log=dict(detail=detail))
        first = "2026-01-01T00:00:00.111111111Z"
        second = "2026-01-01T00:00:02Z"
        net = dict(Name="solo-rebuild-" + C[:16], Id=D, Driver="bridge", Internal=True,
                   Labels={"solo.rebuild": C}, Containers={A: {}, B: {}})

        def observation(ref=B, start=first, network=net, alias="panel.example.org"):
            links = [encode({net["Name"]: dict(NetworkID=network["Id"], Aliases=name)})
                     for name in ([alias], None)]
            return [f"{ref} sha256:{A} true", start, A, encode([network]), *links]

        with patch.object(restore.host, "check_queue") as queue, patch.object(restore.host, "docker") as docker, \
                patch.object(control, "LocalDatabase") as database, patch.object(sensor_check, "verify") as verify:
            db = database.return_value
            db.sql.return_value = "15|15"
            docker.side_effect = observation() + observation()
            self.assertTrue(restore.verify_sensor(book, info))
            verify.assert_called_once_with(B, info["platform"], book.session["domain"])
            queue.assert_called_once_with(first)
            self.assertIn(first, db.sql.call_args.args[0])
            self.assertIn("interval '5 minutes'", db.sql.call_args.args[0])
            for changed in (observation(ref=D), observation(start=second), observation(alias="other.example.org"),
                            observation(network=dict(net, Internal=False)),
                            observation(network=dict(net, Id=A)),
                            observation(network=dict(net, Containers={A: {}, B: {}, C: {}}))):
                docker.side_effect = observation() + changed
                with self.assertRaisesRegex(Stop, "CHECK_SENSOR|SENSOR_NETWORK"):
                    restore.verify_sensor(book, info)
            docker.side_effect = observation(start=second) * 2
            self.assertTrue(restore.verify_sensor(book, info))
            queue.assert_called_with(second)
            for reading, imported in (
                    ("17|16", 12), ("14|17", 10), ("18|19", 18), ("19|20", 27), ("0|20", 0)):
                db.sql.return_value = reading
                detail["sensor_imported"] = imported
                docker.side_effect = observation() * 2
                with self.assertRaisesRegex(Stop, "SENTINEL_STALE"):
                    restore.verify_sensor(book, info)
            db.sql.return_value = "22|15"
            detail.update(sensor_imported=13, sensor_bound=max(control.sensor_clock(db)))
            db.sql.return_value = "22|27"
            docker.side_effect = observation() * 2
            with self.assertRaisesRegex(Stop, "SENTINEL_STALE"):
                restore.verify_sensor(book, info)
            db.sql.return_value = ""
            with self.assertRaisesRegex(Stop, "SENTINEL_STALE"):
                control.sensor_clock(db, started=second)
            with self.assertRaisesRegex(Stop, "START_TIME_UNKNOWN"):
                control.sensor_clock(db, started=second + " garbage")

    def test_compose_pins_each_image(self):
        for name, ref in (("coolify-db", "postgres:15-alpine"), ("coolify-redis", "redis:7-alpine"),
                          ("coolify", "docker.io/coollabsio/coolify:4.7.10")):
            item = dict(container_name=name, image=ref)
            qualified = ref.rsplit(":", 1)[0].removeprefix("docker.io/") + "@sha256:" + B
            with self.subTest(ref=ref), patch.object(control.host, "docker") as docker:
                docker.return_value = encode(["sha256:" + A, [qualified]])
                with self.assertRaisesRegex(Stop, "CONTROL_IMAGE_DRIFT"):
                    control.reference(item, name, "sha256:" + C)
                docker.side_effect = [docker.return_value, "sha256:" + A]
                self.assertEqual(control.reference(item, name, "sha256:" + A), ref + "@sha256:" + B)
                canonical = "docker.io/" + ("library/" if name != "coolify" else "") + qualified
                for names in ([canonical], [canonical, qualified]):
                    docker.side_effect = [encode(["sha256:" + A, names]), "sha256:" + A]
                    immutable = ref + "@sha256:" + B
                    self.assertEqual(control.reference(item, name, "sha256:" + A), immutable)
                    docker.assert_called_with("image", "inspect", "-f", "{{.Id}}", immutable)
                for names in ([canonical, qualified.replace(B, C)], ["other.invalid/" + qualified],
                              ["docker.io/foreign/" + qualified], [], None):
                    docker.side_effect = [encode(["sha256:" + A, names])]
                    with self.assertRaisesRegex(Stop, "CONTROL_IMAGE_DRIFT"):
                        control.reference(item, name, "sha256:" + A)
                docker.side_effect = [encode(["sha256:" + A, [canonical]]), "sha256:" + C]
                with self.assertRaisesRegex(Stop, "CONTROL_IMAGE_DRIFT"):
                    control.reference(item, name, "sha256:" + A)
                docker.side_effect = [encode(["sha256:" + A, [canonical]])]
                with self.assertRaisesRegex(Stop, "CONTROL_IMAGE_DRIFT"):
                    control.reference(dict(item, image=ref + "@sha256:" + D), name, "sha256:" + A)

    def test_interrupted_first_claim_checks_executor_and_boot_before_publication(self):
        for phase in ("CLOSING", "FENCING"):
            for change in ({"code": C}, {"boot": D}):
                plan = dict(code=A, boot=B, kind="capture" if phase == "CLOSING" else "restore")
                plan.update(change)
                book = object.__new__(ledger.Ledger)
                book.log = dict(phase=phase, plan=plan, key=model.fingerprint(plan))
                book.current = None
                with self.subTest(phase=phase, change=change), patch.object(ledger, "code", return_value=A), \
                        patch.object(ledger, "boot", return_value=B), patch.object(ledger, "first_entry") as write, \
                        patch.object(ledger, "require_unit") as scope:
                    with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                        book.begin(plan)
                    scope.assert_not_called()
                    write.assert_not_called()
                    self.assertIsNone(book.current)

    def test_panel_environment_publication_sync_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            original = b"APP_KEY=base64:fresh\n"
            env.write_bytes(original)
            env.chmod(0o600)
            previous = env.stat()
            old = Path(tmp) / ".env.solo-vps-recovery.tmp"
            old.write_bytes(b"unrelated")
            with patch.object(instance.os, "fsync", side_effect=OSError("disk")), \
                    patch.object(instance.os, "replace") as change, self.assertRaises(OSError):
                instance.update_previous_keys(env, "base64:example")
            change.assert_not_called()
            with patch.object(instance.os, "replace", side_effect=OSError("disk")), self.assertRaises(OSError):
                instance.update_previous_keys(env, "base64:example")
            self.assertEqual(env.read_bytes(), original)
            self.assertEqual(set(Path(tmp).iterdir()), {env, old})
            sync = os.fsync
            def sync_check(fd):
                meta = os.fstat(fd)
                if os.path.samestat(meta, env.parent.stat()):
                    self.assertEqual(instance.parse_env(env)["APP_PREVIOUS_KEYS"], "base64:example")
                    raise OSError("parent sync failed")
                self.assertEqual(meta.st_mode, previous.st_mode)
                self.assertEqual(meta.st_nlink, 0)
                self.assertEqual(env.read_bytes(), original)
                sync(fd)
            with patch.object(instance.os, "fsync", side_effect=sync_check) as calls, \
                    self.assertRaisesRegex(OSError, "parent sync failed"):
                instance.update_previous_keys(env, "base64:example")
            self.assertEqual(calls.call_count, 2)
            self.assertEqual(old.read_bytes(), b"unrelated")
            self.assertEqual(set(Path(tmp).iterdir()), {env, old})

    def test_atomic_ssh_access(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "authorized_keys"
            path.write_bytes(b"prior\nanother")
            path.chmod(0o600)
            with patch.object(instance.os, "replace", side_effect=OSError), self.assertRaises(OSError):
                instance._authorize(path, os.getuid(), os.getgid(), "ssh-ed25519 next")
            self.assertEqual(path.read_bytes(), b"prior\nanother")
            self.assertEqual(list(path.parent.iterdir()), [path])
            for _ in range(2):
                instance._authorize(path, os.getuid(), os.getgid(), "ssh-ed25519 next")
            self.assertEqual(path.read_bytes(), b"prior\nanother\nssh-ed25519 next\n")
            path.rename(path.parent / "original")
            path.symlink_to(path.parent / "original")
            with self.assertRaises(OSError):
                instance._authorize(path, os.getuid(), os.getgid(), "ssh-ed25519 unrelated")

    def test_failed_stop_changed_identity_active_database_or_restart(self):
        for fault in ("failed", "alive", "busy", "different", "late", "none"):
            stopped = set()
            after_query = []

            def command(argv, **kwargs):
                code, out = 0, ""
                if argv[1] == "ps":
                    out = "coolify\ncoolify-db\ncoolify-redis\n"
                elif argv[1] == "inspect":
                    name = argv[-1]
                    ident = {"coolify": A, "coolify-redis": B, "coolify-db": C}[name]
                    status = "exited" if ident in stopped else "running"
                    if name == "coolify" and ident in stopped:
                        if fault == "different":
                            ident = D
                        if fault == "alive" or fault == "late" and after_query:
                            status = "running"
                    out = f"{ident} /{name} {status}"
                elif argv[1] == "stop":
                    stopped.add(argv[-1])
                    code = int(fault == "failed")
                else:
                    self.assertEqual(argv[1:8], ["exec", C, *instance.PG_LOCAL, "psql"])
                    self.assertIn("pg_prepared_xacts", argv[-1])
                    after_query.append(True)
                    out = "f" if fault == "busy" else "t"
                return subprocess.CompletedProcess(argv, code, stdout=out, stderr="")

            plan = Box(db_name="panel", db_user="owner")
            if fault == "none":
                self.assertEqual(instance._stop_control(plan, command), C)
            else:
                with self.subTest(fault=fault), self.assertRaises(instance.CoolifyInstanceRestoreError):
                    instance._stop_control(plan, command)

    def test_export_does_not_start_with_an_active_control_writer(self):
        for state, idle in (("running", "t"), ("exited", "f")):
            with patch.object(capture, "check_panel"), patch.object(capture.host, "docker", return_value=state), \
                    patch.object(capture.panel.control, "database", return_value=idle), \
                    patch.object(capture.panel, "control_copy") as snapshot, self.assertRaises(Stop):
                capture.generation(None, {"observed": {"panel": A}})
            snapshot.assert_not_called()

    def test_source_return_requires_fresh_approval(self):
        spec = generation()["info"]["inventory"]
        first = dict(kind="capture", inventory=spec, boot=B, code=ledger.code(), observed=dict(panel=A),
                     apps={v["slot"]: dict(boot=B) for v in spec["services"]})
        book = Box(key=C, current=True, log=dict(plan=first), phase="SNAPSHOT", checked=lambda: None)
        app = Box(inspect_state=lambda **_: dict(boot=A))
        req = dict(inventory=spec, action="return-source-plan")
        with patch.object(capture, "app", return_value=app), patch.object(capture, "check_panel"), \
                patch.object(ledger, "boot", return_value=A), patch.object(capture.host, "docker", return_value="exited"), \
                patch.object(ledger, "require_unit"), patch.object(capture, "reopen") as reopen:
            plan = capture.return_after_boot(book, req)
            self.assertNotEqual(plan["plan_id"], C)
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                capture.return_after_boot(book, dict(req, action="return-source", key=C))
            reopen.assert_not_called()
            book.advance = lambda state: setattr(book, "phase", state)
            capture.return_after_boot(book, dict(req, action="return-source", key=plan["plan_id"]))
            self.assertTrue(reopen.call_args.kwargs["abort"])

    def test_new_boot_can_only_claim_unpaired_closing_for_an_approved_return(self):
        spec = generation()["info"]["inventory"]
        first = dict(kind="capture", inventory=spec, boot=B, code=ledger.code(), observed=dict(panel=A),
                     apps={v["slot"]: dict(boot=B) for v in spec["services"]})
        book = object.__new__(ledger.Ledger)
        book.log = dict(phase="CLOSING", plan=first, key=model.fingerprint(first), detail={})
        book.current, book.fd, book.session = None, 42, {}
        req = dict(inventory=spec, action="return-source-plan")
        app = Box(inspect_state=lambda **_: dict(boot=A))
        with tempfile.TemporaryDirectory() as home, patch.object(ledger, "HOME", Path(home)), \
                patch.object(ledger, "journal", side_effect=lambda: book.log), \
                patch.object(ledger.guard, "read_reservation", return_value=None), \
                patch.object(ledger, "ticket", return_value=dict(operation=book.key)), \
                patch.object(ledger, "save") as save, patch.object(book, "checked"), \
                patch.object(ledger, "first_entry") as claim, patch.object(ledger, "require_unit"), \
                patch.object(capture, "app", return_value=app), patch.object(capture, "check_panel"), \
                patch.object(capture.host, "docker", return_value="exited"), \
                patch.object(ledger, "boot", return_value=A) as boot, patch.object(capture, "reopen") as reopen:
            offer = capture.return_after_boot(book, req)
            self.assertEqual(offer["reason_code"], "RETURN_SOURCE_PLAN")
            apply = dict(req, action="return-source", key=offer["plan_id"])
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                book.begin(first)
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                capture.return_after_boot(book, dict(apply, key=C))
            boot.side_effect = [A, D]
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                capture.return_after_boot(book, apply)
            boot.side_effect = None
            book.log["phase"] = "FENCING"
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                book.begin(first, return_boot=A)
            book.log["phase"] = "CLOSING"
            claim.assert_not_called()
            save.assert_not_called()
            reopen.assert_not_called()
            self.assertEqual(capture.return_after_boot(book, apply)["reason_code"], "SOURCE_RETURNED")
            self.assertEqual(book.phase, "ABORTING")
            claim.assert_called_once_with(book.fd, ledger.RESERVATION.name, ledger.guard.encode_json(book.current))
            save.assert_called_once()
            reopen.assert_called_once_with(book, first, abort=True)

    def test_no_remote_or_shared_storage(self):
        name = "test-pg"
        base = dict(Name=name, Driver="local", Scope="local", Options=None,
                    Mountpoint="/var/lib/docker/volumes/test-pg/_data")
        for extra in ({}, {"Driver": "alternate"}, {"Options": {"type": "nfs"}},
                      {"Options": {"o": "bind"}}, {"Mountpoint": "/data/elsewhere"}):
            with patch.object(capture.host, "docker", return_value=encode([dict(base, **extra)])), \
                    patch.object(capture.panel, "local_path") as path:
                if extra:
                    with self.assertRaisesRegex(Stop, "EXTERNAL_STORAGE"):
                        capture.panel.local_volume(name)
                    path.assert_not_called()
                else:
                    capture.panel.local_volume(name)
                    path.assert_called_once()

    def test_complete_owner_and_each_service(self):
        info = generation()["info"]
        rows = info["inventory"]["services"]
        current = dict(keys=1, local=True, scope=True, key=A, migrations=["001"],
                       accounts=[1], members=[1], owner=True, teams=1, registration=False, projects=[1],
                       topology=True, services=[r["service"] for r in rows], parts=4)
        for flag, reason in (("owner", "OWNER_REQUIRED"), ("topology", "INVENTORY_DISAGREES")):
            with patch.object(capture.panel.control, "database", return_value=encode(dict(current, **{flag: False}))) as sql:
                with self.assertRaisesRegex(Stop, reason):
                    capture.panel.database(rows)
                self.assertIn("tu.role='owner'", sql.call_args.args[0])
                self.assertIn("a.service_id=s.id", sql.call_args.args[0])
                self.assertIn("d.service_id=s.id", sql.call_args.args[0])

    def test_abandon_lost_generation_before_reopening(self):
        for phase in ("STORED", "REOPENING"):
            spec = generation()["info"]["inventory"]
            plan = dict(kind="capture", inventory=spec, boot=B, code=ledger.code(), observed=dict(panel=A),
                        apps={item["slot"]: dict(boot=B) for item in spec["services"]})
            book = Box(key=C, current=True, log=dict(plan=plan), phase=phase, checked=lambda: None)
            app = Box(inspect_state=lambda **_: dict(boot=B))
            req = dict(inventory=spec, action="return-source-plan")
            with patch.object(capture, "app", return_value=app), patch.object(capture, "check_panel"), \
                    patch.object(ledger, "boot", return_value=B), patch.object(capture.host, "docker", return_value="exited"), \
                    patch.object(capture, "export", side_effect=OSError), patch.object(ledger, "require_unit"), \
                    patch.object(capture, "reopen") as reopen:
                decision = capture.return_after_boot(book, req)
                self.assertEqual(decision["next_action"], "ABANDON_GENERATION")
                book.advance = lambda state: setattr(book, "phase", state)
                capture.return_after_boot(book, dict(req, action="return-source", key=decision["plan_id"]))
                self.assertTrue(reopen.call_args.kwargs["abort"])
                self.assertEqual(book.phase, "ABORTING")
