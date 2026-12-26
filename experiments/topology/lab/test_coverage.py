"""Exercise both reporting paths without opening a live origin."""
from contextlib import redirect_stdout
from io import StringIO
import json
import sys
import unittest
from unittest.mock import MagicMock, call, patch

# Import the driver without loading the real guest transport or requiring LAB.
# The modules cache is restored before any test runs.
with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules, {"pair": MagicMock(spec=["lab", "HERE"])}):
    import routes


class Coverage(unittest.TestCase):
    def test_full(self):
        with patch.object(routes, "run", return_value=b'{"nftables":[]}') as run, \
                patch.object(routes, "probe") as probe, redirect_stdout(StringIO()):
            self.assertEqual(routes.seal_origin(), "FULL")
            probe.assert_called_once_with("control")
            self.assertEqual(run.call_args_list, [call("prod", "nft -j list tables"),
                                                  call("prod", "bash network.sh seal")])

    def test_repeat_preserves_filter(self):
        table = dict(table=dict(name="solo_p3", family="inet"))
        with patch.object(routes, "run", return_value=json.dumps(dict(nftables=[table]))) as run, \
                patch.object(routes, "probe") as probe, redirect_stdout(StringIO()) as output:
            self.assertEqual(routes.seal_origin(), "REPEAT")
            self.assertIn("baseline not measured", output.getvalue())
            probe.assert_not_called()
            run.assert_called_once_with("prod", "nft -j list tables")

    def test_failed_positive_control_stops(self):
        with patch.object(routes, "run", return_value=b'{"nftables":[]}') as run, \
                patch.object(routes, "probe", side_effect=RuntimeError("control")):
            with self.assertRaisesRegex(RuntimeError, "control"):
                routes.seal_origin()
            run.assert_called_once_with("prod", "nft -j list tables")


if __name__ == "__main__":
    unittest.main()
