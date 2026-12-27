import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import collection_install as collection


class CollectionTests(unittest.TestCase):
    def test_pinned_input_is_exact(self):
        self.assertEqual((Path(__file__).parents[1] / "ansible/requirements.yml").read_bytes(),
                         collection.REQUIREMENTS)

    @patch.object(collection, "fetch", return_value=b"archive")
    @patch.object(collection, "offline")
    @patch.object(collection.subprocess, "run")
    def test_fallback_only_on_galaxy_5xx(self, run, offline, fetch):
        args = ["/bin/ansible-galaxy", "collection", "install", "-r", "ansible/requirements.yml", "-p", "collections"]
        run.return_value.returncode = 2
        for error in (b"bad signature", b"https://galaxy.ansible.com HTTP Code: 403",
                      b"https://example.org HTTP Code: 503"):
            run.return_value.stderr = error + b"\n"
            self.assertEqual(collection.install(args), 2)
        fetch.assert_not_called()
        run.return_value.stderr = b"API default (https://galaxy.ansible.com) (HTTP Code: 503, Message: unavailable)\n"
        self.assertEqual(collection.install(args), 0)
        offline.assert_called_once()
        run.return_value.returncode = 0
        self.assertEqual(collection.install(args), 0)
        fetch.assert_called_once()

    def test_reject_wrong_archive_before_extraction(self):
        with self.assertRaisesRegex(ValueError, "unverified archive"):
            collection.offline("/bin/false", "/unused", b"invalid")
