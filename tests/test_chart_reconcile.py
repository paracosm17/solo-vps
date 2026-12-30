"""Power-loss and identity checks for the chart viewer. Never access a host or panel."""
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import chart_service as c
from scripts.existing_common import Stop, digest, encode, save


class ChartPlatform(unittest.TestCase):
    def test_viewer_and_sensor_require_a_qualified_amd64_system(self):
        guard = c.SEM.setup
        os_info = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
        with patch.object(c.platform, "freedesktop_os_release", return_value=os_info), \
                patch.object(c.platform, "machine", return_value="x86_64") as arch, \
                patch.object(guard, "debian_amd64", return_value=True) as native, \
                patch.object(Path, "is_dir", return_value=True) as systemd:
            self.assertEqual(c.platform_release(), {"system": guard.DEBIAN})
            for key, wrong in (("ID", "ubuntu"), ("VERSION_ID", "12"), ("VERSION_CODENAME", "forky")):
                with patch.dict(os_info, {key: wrong}), self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                    c.platform_release()
            native.return_value = False
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                c.platform_release()
            for version, suite in guard.UBUNTU.items():
                os_info.update(ID="ubuntu", VERSION_ID=version, VERSION_CODENAME=suite)
                self.assertEqual(c.platform_release(), {"ubuntu": version})
            arch.return_value = "aarch64"
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                c.platform_release()
            arch.return_value = "x86_64"
            systemd.return_value = False
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_HOST"):
                c.platform_release()


class Reconciliation(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        root = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.slot = root / "registry/edge"
        self.slot.parent.mkdir(mode=0o755)
        self.slot.mkdir(mode=0o755)
        ctx.enter_context(patch.object(c, "BASE", self.slot.parent))
        (self.slot / "receipt").mkdir(mode=0o700)
        (self.slot / "state").mkdir(mode=0o700)
        self.kit = dict(node="edge", site="viewer.example.com", ingest="a"*64)
        self.hist = dict(admin="ops", installation_id="first", domain="panel.example.com")
        self.binding = dict(schema=1, role="viewer", boot="b", node="edge", kit="1"*64)
        self.profile = c.spec(self.kit, 60001, "ops", "4.7.10")
        self.ticket = dict(self.binding, panel="2"*64, service=c.service_pin(c.files()), uid=60001, pair="3"*64,
                           profile=digest(encode(self.profile)), installation="first", inventory="4"*64)
        self.saved = dict(pin="3"*64, uuid="e"*20, effective="5"*64)
        self.record = self.slot / "receipt/created"
        save(self.slot / "receipt/intent", encode(self.ticket))
        self.provider = "present"
        self.events = []
        self.boot = "boot-a"
        self.version = "4.7.10"
        for name, new in (("HELD", root / "holds"),
                          ("guided", lambda write: nullcontext((self.hist, self.version, "f"*64))),
                          ("matches", lambda *_: None), ("protected", lambda *_: None),
                          ("panel_dns", lambda *_: None), ("dry_inventory", lambda: "4"*64),
                          ("instance", lambda *_: self.boot), ("invoke", self.lookup)):
            ctx.enter_context(patch.object(c, name, new))
        self.log = ctx.enter_context(patch.object(c, "docker", return_value=b"coolify\nother\n"))
        self.create = ctx.enter_context(patch.object(c, "dispatch", side_effect=AssertionError("second write")))
        ctx.enter_context(patch.object(c.chart_probe, "probe", return_value=(3, 120)))
        ctx.enter_context(patch.object(c, "prepare", side_effect=AssertionError("second plan")))

    def lookup(self, panel, profile, mode, pin=None):
        self.events.append(mode)
        self.assertIn(mode, ("check", "absence"))
        self.assertEqual(profile, self.profile)
        if mode == "absence" and self.provider == "absent":
            return {"pin": self.ticket["pair"]}
        if mode == "check" and self.provider == "present":
            return self.saved
        raise Stop("CHECK_PANEL")

    def run_action(self, action, approval=None, absent=False):
        return c.viewer(self.kit, self.binding, action, approval, lambda: None, absent)

    def test_lost_answer_reconciles_only_the_verified_instance(self):
        with self.assertRaisesRegex(Stop, "INSPECT_DISPATCH"):
            self.run_action("status")
        plan = self.run_action("plan")
        self.assertEqual((plan["reason_code"], plan["deploy"]), ("RECORD_VIEWER", False))
        self.assertFalse(self.record.exists())
        for wrong in ("0"*64, digest(encode(self.ticket))):
            with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
                self.run_action("apply", wrong)
        self.boot = "boot-b"
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.run_action("apply", plan["plan_id"])
        self.assertFalse(self.record.exists())
        key = self.run_action("plan")["plan_id"]
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.run_action("apply", key, True)
        result = self.run_action("apply", key)
        self.assertEqual((result["reason_code"], result["deploy"]), ("VIEWER_RECORDED", False))
        self.assertEqual(self.record.read_bytes(), encode(self.saved))
        self.assertEqual(self.run_action("plan")["reason_code"], "NO_OP")
        self.assertEqual(self.run_action("status")["reason_code"], "RECEIVING")
        self.assertEqual(set(self.events), {"check"})
        self.create.assert_not_called()

    def test_unavailable_panel_does_not_confirm_absence(self):
        self.provider = "unknown"
        with self.assertRaisesRegex(Stop, "INSPECT_DISPATCH"):
            self.run_action("plan")
        self.assertEqual(self.events, ["check", "absence"])
        self.provider = "absent"
        self.log.return_value = b"coolify\nsolo-charts-edge-hold\n"
        with self.assertRaisesRegex(Stop, "INSPECT_DISPATCH"):
            self.run_action("plan")
        self.log.return_value = b"coolify\n"
        (self.slot / "state/foreign").touch()
        with self.assertRaisesRegex(Stop, "INSPECT_DISPATCH"):
            self.run_action("plan")
        self.assertTrue(self.slot.is_dir())
        self.assertFalse(self.record.exists())

    def test_empty_slot_requires_separate_confirmation_and_preserves_intent(self):
        self.provider = "absent"
        self.version = "4.7.13"
        plan = self.run_action("plan")
        self.assertEqual((plan["reason_code"], plan["deploy"]), ("HOLD_UNUSED_SLOT", False))
        key = plan["plan_id"]
        with self.assertRaisesRegex(Stop, "CONFIRM_ABSENCE"):
            self.run_action("apply", key)
        self.provider = "present"
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.run_action("apply", key, True)
        self.provider = "absent"
        self.assertTrue(self.slot.is_dir())
        result = self.run_action("apply", key, True)
        self.assertEqual(result["reason_code"], "SLOT_HELD")
        self.assertFalse(self.slot.exists())
        held = c.held_path(self.kit)
        self.assertEqual((held / "receipt/intent").read_bytes(), encode(self.ticket))
        self.assertEqual(c.held_path(dict(reversed(list(self.kit.items()))) | {"node": "another"}), held)
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.run_action("apply", key, True)
        self.create.assert_not_called()

    def test_stable_check_keeps_original_profile(self):
        save(self.record, encode(self.saved))
        self.version = "4.7.13"
        self.assertEqual(self.run_action("status")["reason_code"], "RECEIVING")
        self.assertEqual(set(self.events), {"check"})
        explicit = c.spec(self.kit, 60001, "ops", "4.7.13")
        for candidate in (self.ticket | {"profile": digest(encode(explicit))}, self.ticket | {"profile": "0"*64}):
            with self.assertRaisesRegex(Stop, "PROFILE_CHANGED"):
                c.original_profile(self.kit, self.hist, "4.7.10", candidate)
        self.assertEqual(json.loads(self.record.read_bytes()), self.saved)
