"""Registration validates trusted controller paths before saving installation state."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.operator_installation import InstallationError, load, register

ROOT = Path(__file__).resolve().parents[1]


class ControllerTrustTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.source = self.root / "source"
        self.source.mkdir()
        self.config = self.root / "config.yml"
        self.config.write_text((ROOT / "config/config.example.yml").read_text())
        self.inventory = self.root / "inventory.yml"
        self.inventory.write_text(
            "all:\n  hosts:\n    target:\n      ansible_host: 203.0.113.10\n      ansible_user: ops\n"
        )
        self.executable = self.root / "toolchain/bin/ansible-playbook"
        (self.root / "toolchain").mkdir(mode=0o700)
        self.executable.parent.mkdir(mode=0o700)
        self.executable.write_text("#!/bin/sh\nexit 0\n")
        self.executable.chmod(0o700)
        self.collections = self.root / "toolchain/collections"
        self.collections.mkdir(mode=0o700)
        self.data = self.root / "data"
        self.args = argparse.Namespace(
            source=self.source,
            tag="v0.2.8",
            commit=None,
            config=None,
            inventory=None,
            playbook=None,
            collections=None,
        )

    def register_with_paths(self, executable, collections):
        environment = {
            "SOLO_VPS_DATA_DIR": str(self.data),
            "CONFIG": str(self.config),
            "INVENTORY": str(self.inventory),
            "ANSIBLE_PLAYBOOK": str(executable),
            "ANSIBLE_COLLECTIONS_PATH": str(collections),
        }
        with patch.dict(os.environ, environment, clear=True):
            release = {
                "tag": "v0.2.8",
                "commit": "a" * 40,
                "manifest_sha256": "b" * 64,
                "fingerprint": "sha256:" + "c" * 64,
                "coolify_version": "4.7.8",
            }
            return register(self.args, verifier=lambda *args: release)

    def test_registration_rejects_symlinked_runtime(self):
        link = self.root / "ansible-playbook"
        link.symlink_to(self.executable)
        with self.assertRaises(InstallationError):
            self.register_with_paths(link, self.collections)
        self.assertFalse(self.data.exists())

    def test_registration_rejects_world_writable_runtime_parent(self):
        self.executable.parent.chmod(0o777)
        with self.assertRaises(InstallationError):
            self.register_with_paths(self.executable, self.collections)
        self.assertFalse(self.data.exists())

    def test_registration_allows_runtime_not_installed_yet(self):
        absent = self.root / "qa-tools/bin/ansible-playbook"
        collections = self.root / "qa-tools/collections"
        self.register_with_paths(absent, collections)
        self.assertTrue((self.data / "state/cli/installation.json").is_file())

    def test_registration_accepts_owned_private_runtime(self):
        self.register_with_paths(self.executable, self.collections)
        self.assertTrue((self.data / "state/cli/installation.json").is_file())

    def test_dangling_installation_pointer_is_rejected(self):
        directory = self.data / "state/cli"
        directory.mkdir(parents=True, mode=0o700)
        (directory / "installation.json").symlink_to("missing-record")
        with self.assertRaises(InstallationError):
            load(directory)


if __name__ == "__main__":
    unittest.main()
