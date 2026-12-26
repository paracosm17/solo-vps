"""Synthetic receipt and error handling tests. No guests, vault or LAB needed."""
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(sys.modules, {"pair": MagicMock(spec=["lab", "HOME"])}):
    import storage


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Receipt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "auth").write_bytes(b"temporary test key")
        self.enterContext(patch.multiple(storage, KEYS=root, need=require))
        self.doc = dict(created=100, generation="f"*32,
                        members={r: dict(snapshot="b"*64, sha256="c"*64) for r in storage.ROLES})
        self.receipt = dict(set=self.doc, tag=storage.seal(self.doc))

    def test_window(self):
        for offset in (0, storage.RPO):
            self.assertEqual(storage.authenticate(self.receipt, 100 + offset), self.doc)
        for offset in (-1, storage.RPO + 1):
            with self.assertRaisesRegex(ValueError, "stale"):
                storage.authenticate(self.receipt, 100 + offset)

    def test_swapped_snapshot_before_read(self):
        self.doc["members"]["prod"]["snapshot"] = "d"*64
        with patch.object(storage, "repo") as repo:
            with self.assertRaisesRegex(ValueError, "unauthenticated"):
                storage.read(self.receipt)
            repo.assert_not_called()

    def test_incomplete_even_when_signed(self):
        del self.doc["members"]["edge"]
        self.receipt["tag"] = storage.seal(self.doc)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            storage.authenticate(self.receipt, 100)

    def test_missing_owner_key(self):
        (storage.KEYS / "auth").unlink()
        with patch.object(storage, "repo") as repo:
            with self.assertRaises(FileNotFoundError):
                storage.read(self.receipt)
            repo.assert_not_called()

    def test_bad_body(self):
        with patch.object(storage.time, "time", return_value=100), \
                patch.object(storage, "repo", return_value=b"different") as repo:
            with self.assertRaisesRegex(ValueError, "member mismatch"):
                storage.read(self.receipt)
            repo.assert_called_once_with("prod", "dump", "b"*64, "/prod")

    def test_timeout_private(self):
        argv = ["minio-client", "test-sensitive-value"]
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(argv, 1)):
            try:
                storage.local(argv, {})
            except RuntimeError:
                self.assertNotIn(argv[-1], traceback.format_exc())
            else:
                self.fail("timeout unexpectedly succeeded")

    def test_outage_is_not_evidence_of_corruption(self):
        for message in (b"connection refused", b"certificate expired", b"403 Forbidden"):
            error = storage.VaultError("restic", 1, message)
            self.assertFalse(error.bad_key or error.damaged)


if __name__ == "__main__":
    unittest.main()
