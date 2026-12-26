"""Exercise both isolation phases with no VM or network."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(sys.modules, {name: MagicMock() for name in (
        "copy_data", "edge", "mini", "pair", "storage")}):
    import recovery


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Isolation(unittest.TestCase):
    def test_exact_policy(self):
        for policy in (recovery.FENCE, recovery.ROUTED):
            with patch.object(recovery, "need", require), \
                    patch.object(recovery.copy, "prod", return_value=policy.replace(b"-150;", b"mangle;")):
                recovery.check_fence(policy)

    def test_missing_or_empty_quarantine(self):
        prefix = recovery.FENCE.split(b"chain quarantine")[0].replace(b"-150;", b"mangle;")
        for suffix in (b"}", b"chain quarantine { } }",
                       b"chain quarantine { type filter hook prerouting priority -315; policy accept; } }"):
            with patch.object(recovery, "need", require), \
                    patch.object(recovery.copy, "prod", return_value=prefix + suffix):
                with self.assertRaisesRegex(ValueError, "isolation policy"):
                    recovery.check_fence()

    def test_premature_open_or_wrong_source(self):
        for live in (recovery.ROUTED, recovery.ROUTED.replace(b"247.1 ", b"247.3 ")):
            with patch.object(recovery, "need", require), \
                    patch.object(recovery.copy, "prod", return_value=live.replace(b"-150;", b"mangle;")):
                with self.assertRaisesRegex(ValueError, "isolation policy"):
                    recovery.check_fence()


class RetiredJournal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        encode = lambda data: json.dumps(data, sort_keys=True).encode()
        digest = lambda data: hashlib.sha256(data).hexdigest()
        controller = MagicMock()
        controller.JOURNAL = root / "journal"
        controller.canonical = encode
        controller.remote.return_value = "complete"
        self.enterContext(patch.multiple(recovery, HISTORY=root, mini=controller, digest=digest, need=require))
        old = dict(source="lab", base="solo", backup="backup", pins=dict(edge="first", prod="same"))
        self.source = dict(journal=dict(plan=old, operation="old"),
                           identities=dict(edge=dict(key="first"), prod=dict(key="same")))
        self.new = dict(key="replacement")
        self.current = dict(old, pins=dict(prod="same", edge="replacement"))
        controller.local_binding.return_value = self.current
        controller.JOURNAL.write_bytes(encode(self.source["journal"]))
        action = dict(hosts=dict(edge="new"))
        action["id"] = digest(encode(action))
        (root / "edge-binding").write_bytes(encode(dict(plan=action, operation="new")))

    def test_historical_evidence_only(self):
        raw = recovery.mini.JOURNAL.read_bytes()
        recovery.retired_journal(self.source, self.new)
        self.assertEqual(recovery.mini.remote.call_count, 2)
        self.assertEqual(recovery.mini.JOURNAL.read_bytes(), raw)
        recovery.mini.read.assert_not_called()

    def test_changed_binding(self):
        for field in ("base", "backup", "source"):
            with patch.dict(self.current, {field: "changed"}), self.assertRaisesRegex(ValueError, "station"):
                recovery.retired_journal(self.source, self.new)
        for role in ("edge", "prod"):
            with patch.dict(self.current["pins"], {role: "wrong"}), self.assertRaisesRegex(ValueError, "pin"):
                recovery.retired_journal(self.source, self.new)
        recovery.mini.remote.assert_not_called()

    def test_stale_journal_or_remote_reservation(self):
        recovery.mini.remote.return_value = "reserved"
        with self.assertRaisesRegex(ValueError, "reservation"):
            recovery.retired_journal(self.source, self.new)
        recovery.mini.JOURNAL.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "journal drift"):
            recovery.retired_journal(self.source, self.new)


if __name__ == "__main__":
    unittest.main()
