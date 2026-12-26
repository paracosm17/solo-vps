"""The metadata exercise is isolated from the machine binding and server."""
import base64
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import yaml
from unittest.mock import patch

from scripts import operator_custody as c
from scripts.existing_common import Stop, digest, encode, save
from scripts.operator_installation import _ed25519_fingerprint


def fixture():
    key = base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(32))).decode()
    pin = dict(host="127.0.0.1", port=22, key=key, fingerprint=_ed25519_fingerprint(key))
    release = dict(repository=c.REPOSITORY, tag="v0.5.0", commit="b"*40, fingerprint="sha256:"+"f"*64,
                   coolify_version="4.7.10", manifest_sha256="d"*64)
    old = dict(schema_version=1, registration_operation_id="1"*32, registration_reported=True,
               pending_operation_id=None, installation_id="2"*32, target_binding="3"*64,
               release=release, config="/test/config.yml", inventory="/test/hosts.yml",
               collections="/test/collections", playbook="/test/playbook", source="/test/source")
    config = (Path(__file__).resolve().parents[1]/"config/config.example.yml").read_bytes()
    inventory = b'{"all":{"hosts":{"solo_vps":{"ansible_host":"203.0.113.10","ansible_user":"ops"}}}}'
    config = config.replace(b'human_ssh_public_key: ""', b'human_ssh_public_key: ssh-ed25519 ' + key.encode())
    config += b"coolify:\n  sentinel_url: https://example.org\n"
    config, inventory = [yaml.safe_dump(yaml.safe_load(v), sort_keys=False).encode() for v in (config, inventory)]
    new = dict(old, target_binding=c.target_bytes(config, inventory).binding, installation_id="4"*32, ssh_host_pin=pin)
    artifacts = {k: "sha256:"+"4"*64 for k in c.ARTIFACT_NAMES}
    origin = dict(c.stable.ORIGIN, image_id=c.stable.ORIGIN["digest"], artifacts=artifacts)
    plan = dict(controller=digest(encode([old, new])), origin=origin, host="203.0.113.10", edge="direct",
                admin="ops", domain="example.org", connector=None, archive="a"*64, runtime="b"*64, source="c"*64,
                identity=dict(host_key=digest(key.encode()), manifest="d"*64, ubuntu="24.04",
                              coolify="4.7.10", machine="d"*64))
    receipt = dict(schema=1, version="4.7.13", installation="5"*32, plan_id="a"*64, checkpoint="coolify-abcdef",
                   artifacts=artifacts, commit="a"*40, digest="sha256:"+"e"*64, image_id="sha256:"+"d"*64)
    pack = b"PACK" + bytes(60)
    return {c.REGISTRATIONS[0]: encode(old), c.REGISTRATIONS[1]: encode(new),
            c.GUARD+"recovered.json": encode(dict(schema=1, installation_id="5"*32, plan=plan, plan_id=digest(encode(plan)))),
            c.GUARD+"stable.json": encode(receipt),
            c.GUARD+".reservation.json.lock": b"",
            "config/config.yml": config, "config/hosts.yml": inventory,
            "sources/"+"b"*40+".bundle": b"# v2 git bundle\n"+b"b"*40+b" HEAD\n\n"+pack+hashlib.sha1(pack).digest(),
            "toolchain.json": encode(dict(ansible_core="2.21.4", root_commit="b"*40))}


class Custody(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "solo-custody"
        self.root.mkdir(mode=0o700)
        self.tree = self.root / "staged"
        self.tree.mkdir(mode=0o700)
        for name, data in fixture().items():
            path = self.tree
            for part in name.split("/")[:-1]:
                path /= part
                path.mkdir(mode=0o700, exist_ok=True)
            save(self.tree / name, data)

    def test_partial_changed_and_extra(self):
        files = c.scan(self.tree)
        self.assertEqual(c.coverage(files)["version"], "4.7.13")
        for name in files:
            with self.assertRaises(Stop):
                c.coverage({k: v for k, v in files.items() if k != name})
        for extra in ("host/operation-guard/setup.json", "host/operation-guard/ansible-writer.json",
                      "config/.env", "state/cli/operation-journal.json"):
            with self.assertRaises(Stop):
                c.coverage({**files, extra: b""})
        files[c.GUARD+"stable.json"] = encode(dict(installation="7"*32, version="4.7.13"))
        with self.assertRaises(Stop):
            c.coverage(files)

    def test_quota_scope_and_binding(self):
        files = fixture()
        with patch.object(c, "LIMIT", sum(map(len, files.values())) - 1), self.assertRaisesRegex(Stop, "SIZE_LIMIT"):
            c.coverage(files)
        with self.assertRaises(Stop):
            c.workspace(self.tree, "solo-custody")
        with self.assertRaisesRegex(Stop, "CONFIG_MISMATCH"):
            c.coverage({**files, "config/hosts.yml": files["config/hosts.yml"].replace(b".10", b".11")})
        for added in (b"unrelated: true\n", b"# operator notes\n"):
            with self.assertRaisesRegex(Stop, "CONFIG_MISMATCH"):
                c.coverage({**files, "config/config.yml": files["config/config.yml"] + added})
        for key, old, new in (("config/config.yml", b"example.org", b"example.net"),
                              ("config/hosts.yml", b"solo_vps", b"renamed")):
            with self.assertRaisesRegex(Stop, "CONFIG_MISMATCH"):
                c.coverage({**files, key: files[key].replace(old, new)})
        occupied = self.root / "occupied"
        occupied.mkdir()
        inode = occupied.stat().st_ino
        with self.assertRaisesRegex(Stop, "PUBLISH_CONFLICT"):
            c.publish(self.tree, occupied)
        self.assertEqual(occupied.stat().st_ino, inode)
        self.assertTrue(self.tree.exists())

    def test_unsafe_paths(self):
        path = self.tree / "config/config.yml"
        os.link(path, self.root / "alias")
        with self.assertRaises(Stop):
            c.scan(self.tree)
        path.unlink()
        path.symlink_to(self.root / "alias")
        with self.assertRaises(Stop):
            c.scan(self.tree)
        for name in ("host/../oops", "/host", "sources//a", "host/x\n"):
            with self.assertRaises(Stop):
                c.safe_name(name)

    @unittest.skipUnless(shutil.which("age-keygen") and Path("/usr/bin/age").exists(), "needs age")
    def test_exact_restore_after_source_loss(self):
        key = self.root / "identity"
        subprocess.run(["age-keygen", "-o", key], check=True, capture_output=True)
        public = subprocess.check_output(["age-keygen", "-y", key], text=True).strip()
        archive = self.root / "saved.age"
        dest = self.root / "restored"
        files = c.scan(self.tree)
        with self.assertRaises(Stop):
            c.seal(self.tree, public, archive, "0"*64)
        result = c.seal(self.tree, public, archive, c.proof(files))
        self.assertNotIn(b"human_ssh_public_key", archive.read_bytes())
        with self.assertRaises(Stop):
            c.seal(self.tree, public, archive, c.proof(files))
        shutil.rmtree(self.tree)
        with self.assertRaises(Stop):
            c.restore(archive, key, "0"*64, dest)
        self.assertFalse(dest.exists())
        for phase in ("age", "publish"):
            with patch.object(c, phase, side_effect=InterruptedError), self.assertRaises(InterruptedError):
                c.restore(archive, key, result["sha256"], dest)
            self.assertFalse(dest.exists())
        c.restore(archive, key, result["sha256"], dest)
        self.assertEqual(files, c.scan(dest))
        with self.assertRaises(Stop):
            c.restore(archive, key, result["sha256"], dest)
