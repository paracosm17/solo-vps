"""Offline P5 invariants. Never contact the guest transport."""
import sys
import unittest
from unittest.mock import MagicMock, patch


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


deps = {name: MagicMock() for name in ("mini", "pair", "recovery", "storage", "exercise")}
deps["storage"].need = require
with patch.dict(sys.modules, deps):
    import cutover as c
    import migration
    import traffic


class ClientChecks(unittest.TestCase):
    def test_revision_survives_return(self):
        self.assertNotEqual(c.selection("key", 0), c.selection("key", 3))
        self.assertNotEqual(c.selection("key", 1), c.selection("key", 4))
        self.assertEqual(c.selection("key", 1), c.selection("key", 2))

    def test_no_write_to_replaced_writer(self):
        plan = dict(id="a"*64, value="b"*64, writer="source")
        with patch.object(c, "writer", return_value=("0"*64, "different")), patch.object(c, "sql") as sql:
            with self.assertRaisesRegex(ValueError, "replaced"):
                c.record(plan)
            sql.assert_not_called()

    def test_write_by_immutable_id(self):
        plan = dict(id="a"*64, value="b"*64, writer="source")
        with patch.object(c, "writer", return_value=("a"*64, "source")), \
                patch.object(c, "DB", "docker exec solo-lab-db psql"), \
                patch.object(c.dr.copy, "prod", return_value=b"") as cmd:
            c.record(plan)
            self.assertEqual(cmd.call_args.args[0], "docker exec " + "a"*64 + " psql")

    def test_gap_includes_failed_request(self):
        stats = traffic.summary([(0, .1, True), (.5, .6, False), (1, 1.1, True)])
        self.assertEqual((stats["consecutive"], stats["max_success_gap_ms"]), (1, 1000))
        for rows in ([], [(0, 0, True)], [(0, .4, False), (.5, .6, True), (1, 1.1, True)]):
            with self.assertRaisesRegex(ValueError, "unbounded"):
                traffic.summary(rows)

    def test_measurement_required(self):
        with patch.object(c, "load", side_effect=[dict(plan={}), FileNotFoundError()]), \
                patch.object(c, "inspect") as inspect:
            with self.assertRaises(FileNotFoundError):
                migration.verify()
            inspect.assert_not_called()

    def test_slow_or_unrelated_evidence(self):
        metrics = {k: traffic.summary([(0, .1, True), (.5, .6, True)]) for k in ("single", "mini", "selected")}
        evidence = dict(plan="k", interval=.5, timeout=4, metrics=metrics)
        migration.qualify("k", evidence)
        with self.assertRaisesRegex(ValueError, "wrong measurement"):
            migration.qualify("other", evidence)
        metrics["selected"]["max_success_gap_ms"] = 5001
        with self.assertRaisesRegex(ValueError, "sampling"):
            migration.qualify("k", evidence)


if __name__ == "__main__":
    unittest.main()
