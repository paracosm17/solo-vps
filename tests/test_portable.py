"""Two independent durable gates, a one-shot direction decision and a redacted controller."""
import base64
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import portable_controller as controller, portable_files as files
from scripts import portable_database as database, portable_model as model, portable_target as target
from scripts.existing_common import Stop, digest, encode
from scripts.node_inventory import ED25519


def example():
    def endpoint(n):
        return dict(host=f"192.0.2.{n}", port=22, slot="blog", service=str(n) * 20,
                    ssh_host_key="ssh-ed25519 " + base64.b64encode(ED25519 + bytes([n]) * 32).decode())
    return dict(schema=model.FORMAT, app="blog", recipient="age1" + "a" * 58, source=endpoint(1), target=endpoint(2),
                image="sha256:" + "1" * 64, postgres="sha256:" + "2" * 64)


class Records:
    def __init__(self, root, point=None):
        self.code = "v1"
        self.state = root
        self.spec = example()
        self.fail = point
        self.log = []
        self.proof = digest(b"sealed")
        self.args = SimpleNamespace(action="status", lab=True)
        self.entries = {}
        for name, phase in [("source", "PRIMARY"), ("target", "EMPTY")]:
            key = digest(name.encode())
            self.entries[name] = dict(machine=key, ticket=model.ticket(phase, key),
                                      deployment=key, boot=key, command="same", empty=name == "target")

    def call(self, side, action, **request):
        record = self.entries[side]
        if action == "observe":
            return deepcopy(record)
        if record != request["expected"]:
            raise Stop("PLAN_CHANGED")
        if action == "export":
            return dict(proof=self.proof, db="fake")
        op = request["operation"]
        phase = {"close": "CLOSING", "freeze": "FROZEN", "reserve": "RESERVED", "restore": "STAGED",
                 "release": "RELEASED", "accept": "OPENING", "start": "ACTIVE", "cancel": "RETURNING",
                 "abandon": "CANCELLED", "reopen": "RETURNED", "withdraw": "RETURNED"}[action]
        proof = model.ZERO if phase in ("CLOSING", "RESERVED") else self.proof
        record["ticket"] = model.ticket(phase, record["ticket"]["generation"], op, proof)
        self.log.append(action)
        if sum(int(x["ticket"]["phase"] in model.OPEN) for x in self.entries.values()) > 1:
            raise AssertionError("two writers")
        if self.fail == action:
            self.fail = None
            raise Stop("OUTCOME_UNKNOWN")
        return deepcopy(record)

    def run(self, action):
        self.args.action = action + "-plan"
        return controller.workflow(self)

    def apply(self, action, plan=None):
        approval = plan or self.run(action)["plan_id"]
        self.args.action = action
        self.args.approve_plan = approval
        return controller.workflow(self)


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        stub = patch.object(controller, "age", side_effect=lambda _, data: digest(data).encode())
        stub.start()
        self.addCleanup(stub.stop)

    def test_pinned_profile(self):
        model.profile(example(), False)
        for field in ("host", "service", "ssh_host_key"):
            bad = example()
            bad["target"][field] = bad["source"][field]
            with self.subTest(field=field), self.assertRaises(Stop):
                model.profile(bad, False)
        for field, value in (("host", "127.0.0.1"), ("port", True), ("slot", "../other"), ("option", "x")):
            bad = example()
            bad["target"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                model.profile(bad, False)
        with self.assertRaises(Stop):
            model.profile(example(), True)

    def test_two_stores_verify_the_pinned_index_manifest_and_config(self):
        svc = target.service
        blobs = {}

        def blob(data):
            raw = encode(data)
            ref = "sha256:" + digest(raw)
            blobs[ref] = raw
            return ref

        config_id = blob(dict(os="linux", architecture="amd64"))
        manifest = blob(dict(schemaVersion=2, mediaType=svc.MANIFEST[0],
                             config=dict(mediaType=svc.CONFIG[0], digest=config_id)))
        selected = dict(mediaType=svc.MANIFEST[0], digest=manifest, platform=dict(os="linux", architecture="amd64"))
        index = blob(dict(schemaVersion=2, mediaType=svc.INDEX[0], manifests=[selected]))
        pins = dict(side="source", image=index, postgres="sha256:" + "3" * 64)
        doc = dict(example(), image=config_id, containerd=pins)
        with self.assertRaisesRegex(Stop, "IMAGE_ID"):
            model.profile(doc, False)
        doc["schema"] = model.PROFILE
        for role in ("source", "target"):
            doc[role]["system"] = "debian-13-amd64"
        for bad in (None, {}, dict(pins, tag="latest"), dict(pins, side="both"),
                    dict(pins, image=config_id), dict(pins, postgres=None), dict(pins, image="short")):
            with self.subTest(bad=bad), self.assertRaisesRegex(Stop, "IMAGE_ID"):
                model.profile(dict(doc, containerd=bad), False)
        model.profile(doc, False)
        classic = dict(Image=config_id)
        modern = dict(Image=index, ImageManifestDescriptor=selected)
        with patch.object(svc, "run", side_effect=lambda *args, **kw: blobs[args[-1]]) as read:
            svc.image_match(classic, doc, doc["target"], "image")
            read.assert_not_called()
            svc.image_match(modern, doc, doc["source"], "image")
            self.assertEqual([call.args[-1] for call in read.call_args_list], [index, manifest, config_id])
            self.assertEqual(read.call_args.args[:5],
                             ("/usr/bin/ctr", "--address", "/run/containerd/containerd.sock", "--namespace", "moby"))
            direct = dict(doc, containerd=dict(pins, side="target", image=manifest))
            svc.image_match(dict(modern, Image=manifest), direct, direct["target"], "image")
            svc.image_match(classic, direct, direct["source"], "image")
            for other in (classic, dict(modern, Image=manifest), dict(modern, ImageManifestDescriptor=None),
                          dict(modern, ImageManifestDescriptor=dict(selected, digest=config_id))):
                with self.assertRaisesRegex(Stop, "IMAGE_OR_RUNTIME"):
                    svc.image_match(other, doc, doc["source"], "image")
            for duplicate in ([selected, selected], [dict(selected, platform=dict(os="linux", architecture="arm64"))]):
                wrong = blob(dict(schemaVersion=2, mediaType=svc.INDEX[0], manifests=duplicate))
                with self.assertRaisesRegex(Stop, "IMAGE_OR_RUNTIME"):
                    svc.image_match(dict(modern, Image=wrong), dict(doc, containerd=dict(pins, image=wrong)),
                                    doc["source"], "image")
            with self.assertRaisesRegex(Stop, "IMAGE_OR_RUNTIME"):
                svc.image_match(modern, dict(doc, image=example()["image"]), doc["source"], "image")
            with self.assertRaisesRegex(Stop, "IMAGE_OR_RUNTIME"):
                svc.image_match(modern, example(), doc["source"], "image")
            for ref in (index, manifest, config_id):
                with patch.dict(blobs, {ref: blobs[ref] + b" "}), self.assertRaisesRegex(Stop, "IMAGE_OR_RUNTIME"):
                    svc.image_match(modern, doc, doc["source"], "image")

    def test_explicit_systems_change_the_approval_and_never_relax_v1(self):
        stored = example()
        self.assertEqual(model.system(stored, "source"), "ubuntu-24.04-amd64")
        stored["source"]["system"] = "debian-13-amd64"
        with self.assertRaisesRegex(Stop, "ENDPOINT"):
            model.profile(stored, False)
        stored["schema"] = model.PROFILE
        with self.assertRaisesRegex(Stop, "ENDPOINT"):
            model.profile(stored, False)
        for value in (None, {}, "debian-12-amd64", "ubuntu-26.04-arm64"):
            stored["target"]["system"] = value
            with self.subTest(value=value), self.assertRaisesRegex(Stop, "ENDPOINT"):
                model.profile(stored, False)
        records = Records(self.root)
        ids = set()
        for origin in target.worker_model.SYSTEMS:
            for dest in target.worker_model.SYSTEMS:
                stored["source"]["system"] = origin
                stored["target"]["system"] = dest
                spec = model.profile(stored, False)
                self.assertEqual(model.system(spec, "target"), dest)
                ids.add(model.operation(spec, records.code, *records.entries.values()))
        self.assertEqual(len(ids), 9)

    def test_matching_native_system_before_reading_any_receipt(self):
        data = example()
        data["schema"] = model.PROFILE
        data["source"]["system"] = "debian-13-amd64"
        data["target"]["system"] = "ubuntu-26.04-amd64"
        info = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
        with patch.object(target.os, "geteuid", return_value=0), \
                patch.object(target.platform, "freedesktop_os_release", return_value=info), \
                patch.object(target.platform, "machine", return_value="x86_64") as arch, \
                patch.object(target.subprocess, "run") as dpkg, \
                patch.object(target.Path, "read_bytes", return_value=b"1" * 32) as read, \
                patch.object(target.Path, "read_text", return_value=data["source"]["ssh_host_key"]):
            dpkg.return_value.stdout = b"amd64\n"
            for doc in (example(), data):
                with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                    target.machine(doc, "target")
            read.assert_not_called()
            self.assertEqual(target.machine(data, "source")[0], digest(b"1" * 32))
            dpkg.return_value.stdout = b"i386\n"
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                target.machine(data, "source")
            dpkg.return_value.stdout = b"amd64\n"
            arch.return_value = "aarch64"
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                target.machine(data, "source")
            arch.return_value = "x86_64"
            info["VERSION_CODENAME"] = "bookworm"
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                target.machine(data, "source")

    def test_all_forward_ack_losses(self):
        for point in ("reserve", "close", "freeze", "restore", "release", "accept", "start"):
            with self.subTest(point=point), tempfile.TemporaryDirectory() as root:
                session = Records(Path(root), point)
                with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
                    session.apply("stage")
                    session.apply("activate")
                if point in ("reserve", "close", "freeze", "restore"):
                    session.apply("stage")
                session.apply("activate")
                self.assertEqual(session.apply("activate")["reason_code"], "NO_OP")
                self.assertEqual(session.log, ["reserve", "close", "freeze", "restore", "release", "accept", "start"])
                with self.assertRaisesRegex(Stop, "DIRECTION_LOCKED"):
                    session.run("return")

    def test_return_never_opens_two_writers(self):
        for point in ("cancel", "abandon", "reopen"):
            with self.subTest(point=point), tempfile.TemporaryDirectory() as root:
                session = Records(Path(root), point)
                session.apply("stage")
                with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
                    session.apply("return")
                session.apply("return")
                self.assertEqual(session.apply("return")["reason_code"], "NO_OP")
                with self.assertRaisesRegex(Stop, "DIRECTION_LOCKED"):
                    session.run("activate")
                self.assertEqual(session.log[-3:], ["cancel", "abandon", "reopen"])

    def test_reissue_after_reservation(self):
        session = Records(self.root, "reserve")
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            session.apply("stage")
        op, _, pair = controller.observe(session)
        self.assertEqual(session.apply("return")["phase"], "RETURNED")
        self.assertNotIn("close", session.log)
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            controller.perform(session, "stage", op, pair)

    def test_empty_source(self):
        session = Records(self.root)
        session.entries["source"]["empty"] = True
        with self.assertRaisesRegex(Stop, "EMPTY_SOURCE"):
            session.apply("stage")
        self.assertFalse(session.log)

    def test_lost_local_copy_after_release(self):
        session = Records(self.root, "release")
        session.apply("stage")
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            session.apply("activate")
        folder, = self.root.glob("transfer-*")
        folder.rename(self.root / "saved")
        session.args.action = "status"
        observation = controller.workflow(session)
        self.assertEqual(observation["reason_code"], "ARCHIVE_REQUIRED")
        self.assertEqual(observation["phase"], "RELEASED")
        self.assertEqual(observation["direction"], "FORWARD_ONLY")
        self.assertEqual(session.apply("archive")["reason_code"], "ARCHIVED")
        self.assertEqual(session.apply("archive")["reason_code"], "NO_OP")
        self.assertEqual(session.apply("activate")["phase"], "PRIVATE_READY")

    def test_service_unavailable_after_first_target_write(self):
        session = Records(self.root)
        session.apply("stage")
        session.apply("activate")
        session.args.action = "status"
        def degraded(side, action):
            if action == "observe":
                raise Stop("APPLICATION_HEALTH")
            self.assertEqual(action, "receipt")
            return session.entries[side]["ticket"]
        with patch.object(session, "call", side_effect=degraded):
            info = controller.workflow(session)
        self.assertEqual(info["reason_code"], "APPLICATION_HEALTH")
        self.assertEqual(info["phase"], "UNVERIFIED")
        self.assertEqual(info["direction"], "FORWARD_ONLY")
        self.assertEqual(info["receipts"], {"source": "RELEASED", "target": "ACTIVE"})

    def test_plan_binds_direction_and_boot(self):
        session = Records(self.root)
        approval = session.run("stage")["plan_id"]
        session.entries["source"]["boot"] = "another"
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            session.apply("stage", approval)
        self.assertFalse(session.log)
        session.apply("stage")
        other = session.run("return")["plan_id"]
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            session.apply("activate", other)
        self.assertNotIn("release", session.log)

    def test_stale_controller_cannot_reverse_release(self):
        session = Records(self.root)
        session.apply("stage")
        op, phase, pair = controller.observe(session)
        self.assertEqual(phase, "STAGED")
        session.apply("activate")
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            controller.perform(session, "return", op, pair)

    def test_changed_code_mixed_receipts(self):
        session = Records(self.root)
        session.apply("stage")
        session.code = "different"
        with self.assertRaisesRegex(Stop, "OPERATION_DRIFT"):
            session.run("activate")
        session.code = "v1"
        session.entries["target"]["ticket"]["proof"] = "a" * 64
        with self.assertRaisesRegex(Stop, "DATA_DRIFT"):
            session.run("activate")

    def test_missing_or_corrupt_archive_prevents_activation(self):
        session = Records(self.root)
        session.apply("stage")
        folder, = self.root.glob("transfer-*")
        doc = folder / "data.age"
        doc.write_bytes(b"wrong")
        with self.assertRaisesRegex(Stop, "ARCHIVE_DRIFT"):
            session.run("activate")
        folder.rename(folder.with_name("saved"))
        with self.assertRaisesRegex(Stop, "ARCHIVE_REQUIRED"):
            session.run("activate")
        self.assertEqual(session.apply("return")["phase"], "RETURNED")

    def test_two_service_commands(self):
        session = Records(self.root)
        session.entries["target"]["command"] = "another"
        with self.assertRaisesRegex(Stop, "COMMAND_DRIFT"):
            session.run("stage")

    def test_opening_rechecks_role_before_activation(self):
        for phase in ("OPENING", "RETURNING"):
            with self.subTest(phase=phase):
                holder = Mock()
                holder.quiet.return_value = nullcontext()
                holder.row = model.ticket(phase, "a" * 64, "b" * 64, "c" * 64)
                holder.snapshot.return_value = {"proof": "c" * 64}
                with patch.object(target.service, "database_endpoint"), \
                        patch.object(target.service, "application_connection", side_effect=Stop("APPLICATION_DATABASE")), \
                        patch.object(target, "root_file", return_value=encode(holder.row)), \
                        self.assertRaisesRegex(Stop, "APPLICATION_DATABASE"):
                    target.Host.open(holder, "b" * 64, phase == "OPENING")
                self.assertEqual(holder.db.close.call_count, 2)
                self.assertTrue(all(call.args == (0,) for call in holder.ownership.call_args_list))
                holder.change.assert_not_called()

    def test_local_database_only(self):
        db = database.Database("private-db")
        self.assertIn("-i", db.cmd[db.cmd.index("/usr/bin/env"):])
        self.assertIn("/var/run/postgresql", db.connection)
        with patch.object(db, "sql", return_value=b"") as sql:
            with self.assertRaisesRegex(Stop, "DATABASE_LOCATION"):
                db.identity()
        self.assertIn("data_directory", sql.call_args.args[0])
        self.assertIn("inet_server_addr() IS NULL", sql.call_args.args[0])

    def test_reject_other_database_endpoints_before_any_rpc(self):
        profile = example()
        endpoint = profile["source"]
        project = endpoint["service"]
        home = Path("/srv/solo-portable/blog")

        def row(name, image, env, mounts):
            labels = {"coolify.managed": "true", "coolify.type": "service",
                      "com.docker.compose.project": project, "com.docker.compose.service": name}
            return dict(Image=image, Id=digest(name.encode()), Name="/" + name + "-" + project,
                        State=dict(Status="running", Health=dict(Status="healthy")),
                        NetworkSettings=dict(Ports={}, Networks={project: {}}),
                        Config=dict(Labels=labels, Env=env), Mounts=mounts,
                        HostConfig=dict(Privileged=False, RestartPolicy={"Name": "unless-stopped"}))

        def mount(dest, src, write=False, kind="bind"):
            return dict(Destination=dest, Source=str(home / src), RW=write, Type=kind)

        web = row("web", profile["image"], ["PGHOST=database", "PGDATABASE=portable", "PGUSER=solo_app",
                                           "PGPASSWORD=" + "x" * 32], [
            mount("/solo/gate", "gate"), mount("/solo/files", "files", True)])
        web["Config"].update(User="10001:10001", Cmd=["app"], Entrypoint=["python3", "-IB", "/solo/gate/runner.py"])
        web["HostConfig"].update(ReadonlyRootfs=True, CapDrop=["ALL"], SecurityOpt=["no-new-privileges:true"])
        db = row("database", profile["postgres"], ["PGDATA=/var/lib/postgresql/data", "POSTGRES_DB=portable",
                                                 "APP_PASSWORD=" + "x" * 32], [
            mount("/docker-entrypoint-initdb.d/01-role.sql", "gate/role.sql"),
            mount("/solo-postgres.sh", "gate/postgres.sh"),
            mount("/var/lib/postgresql/data", "/volume", True, "volume")])
        db["Config"].update(Entrypoint=["/bin/sh", "/solo-postgres.sh"], Cmd=[])
        with patch.object(target.service, "run") as rpc:
            check = target.service.endpoint
            self.assertEqual(check(web, db, profile, endpoint, home), "/volume")
            for item, extra in ((db, "PGSERVICE=elsewhere"), (db, "PGHOST=remote"),
                                (db, "PGHOSTADDR=192.0.2.11"), (db, "PGPORT=5433"),
                                (web, "PGHOSTADDR=192.0.2.11"), (web, "POSTGRES_PASSWORD=unexpected")):
                with self.subTest(key=extra.split("=")[0]), patch.dict(
                        item["Config"], Env=[*item["Config"]["Env"], extra]), self.assertRaisesRegex(
                            Stop, "DATABASE_ENDPOINT"):
                    check(web, db, profile, endpoint, home)
            for changed in (dict(Env=["PGDATA=/other", *db["Config"]["Env"][1:]]),
                            dict(Cmd=["-D", "/other"])):
                with patch.dict(db["Config"], changed), self.assertRaisesRegex(Stop, "DATABASE_ENDPOINT"):
                    check(web, db, profile, endpoint, home)
            rpc.assert_not_called()

    def test_a_peer_needs_a_durable_gate_not_just_a_visible_rename(self):
        path = self.root / "gate" / "state.json"
        for phase in ("STAGED", "RELEASED"):
            row = model.ticket(phase, "a" * 64, "b" * 64, "c" * 64)
            with self.subTest(phase=phase), patch.object(target, "protected"), \
                    patch.object(target, "root_file", return_value=encode(row)), patch.object(target, "sync") as sync:
                self.assertEqual(target.durable_gate(path), row)
                self.assertEqual([c.args[0] for c in sync.call_args_list], [path.parent, self.root])
                for failure in ([OSError()], [None, OSError()]):
                    sync.side_effect = failure
                    with self.assertRaisesRegex(Stop, "GATE_NOT_DURABLE"):
                        target.durable_gate(path)

    def test_unverified_permissions_are_unknown_when_endpoint_is_missing(self):
        session = Records(self.root)
        session.apply("stage")
        session.fail = "accept"
        with self.assertRaisesRegex(Stop, "OUTCOME_UNKNOWN"):
            session.apply("activate")
        session.args.action = "status"

        def degraded(side, action):
            if action == "observe":
                raise Stop("DATABASE_ENDPOINT")
            return session.entries[side]["ticket"]

        with patch.object(session, "call", side_effect=degraded):
            info = controller.workflow(session)
        self.assertEqual(info["receipts"], {"source": "RELEASED", "target": "OPENING"})
        self.assertEqual(info["direction"], "FORWARD_ONLY")
        self.assertEqual(info["interrupted_access"], "UNKNOWN")
        self.assertFalse(info["return_authorized"])

    def test_new_namespace_and_quiet_supervisor_required(self):
        with patch.object(target.service, "started", side_effect=[b"old", b"new", b"new"]) as read_start, \
                patch.object(target.service, "stopped", side_effect=[False, True]) as quiet, \
                patch.object(target.service.time, "sleep"):
            target.service.await_supervisor("web", b"old")
        self.assertEqual(read_start.call_count, 3)
        self.assertEqual(quiet.call_count, 2)
        with patch.object(target.service, "started", return_value=b"old"), \
                patch.object(target.service.time, "monotonic", side_effect=[0, 1, 56]), \
                patch.object(target.service.time, "sleep"), \
                self.assertRaisesRegex(Stop, "SUPERVISOR_RESTART_REQUIRED"):
            target.service.await_supervisor("web", b"old")

    def test_worker_binding_and_pending_guard(self):
        stable = Mock()
        machine = b"0" * 31 + b"1"
        record = dict(machine=digest(machine), schema="solo-vps.worker.v1", membership="a" * 64,
                      generation=2, phase="READY", pending=None, seal="b" * 64)
        with patch.object(target.os, "listdir", return_value=["reservation.json", ".reservation.json.lock"]), \
                patch.object(target.Path, "read_bytes", return_value=machine + b"\n"):
            stable.guard.read_private.return_value = encode(record)
            target.platform_state(stable, 10)
            for change in [dict(machine="a" * 64), dict(pending={}), dict(phase="RETIRED"),
                           dict(generation=0), dict(seal="invalid"), dict(extra=True)]:
                stable.guard.read_private.return_value = encode(dict(record, **change))
                with self.subTest(change=change), self.assertRaises(Stop):
                    target.platform_state(stable, 10)

    def test_copy_bounds(self):
        self.assertEqual(files.contents({"dir": [0o700, None], "dir/x": [0o600, "YQ=="]})[1], 1)
        for name in ("../other", "boo/../x", "/abs", "", "./child", "child/x", "test\n", "x\\y"):
            with self.subTest(name=name), self.assertRaises(Stop):
                files.contents({name: [0o600, ""]})
        for mode in (0o1777, -1, True, 0o666, 0o200):
            with self.subTest(mode=mode), self.assertRaises(Stop):
                files.contents({"x": [mode, ""]})
        with patch.object(files, "LIMIT", 1), self.assertRaises(Stop):
            files.contents({"x": [0o600, "YQ=="], "y": [0o600, "Yg=="]})

    def test_rendered_dump(self):
        def data(key, payload):
            return b"\\restrict " + key + b"\nCOPY events\n" + payload + b"\n\\unrestrict " + key + b"\n"
        db = database.Database("fake")
        with patch.object(db, "dump", side_effect=[data(b"a", b"1"), data(b"b", b"1"),
                                                   data(b"b", b"2"), b"no footer"]):
            first = db.signature()
            self.assertEqual(first, db.signature())
            self.assertNotEqual(first, db.signature())
            with self.assertRaisesRegex(Stop, "PG_DUMP_FORMAT"):
                db.signature()

    def test_role_and_size(self):
        db = database.Database("fake")
        with patch.object(db, "sql", side_effect=[b"t", b""]):
            with self.assertRaisesRegex(Stop, "DATABASE_ROLE"):
                db.check()
        with patch.object(database, "LIMIT", 6):
            with self.assertRaisesRegex(Stop, "DUMP_FORMAT"):
                db.import_dump(b"PGDMPff", "a" * 64)
