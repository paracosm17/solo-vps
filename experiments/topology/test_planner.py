"""Run explicitly with python3 -IB experiments/topology/test_planner.py."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import planner as p


def example(name="mini"):
    return json.loads((HERE / "examples" / (name + ".json")).read_text())


def check(data, code=0, argv=None):
    line, status = p.evaluate(data if isinstance(data, bytes) else p.encode(data).encode(), argv or [])
    assert len(line) < 1024 and status == code, (line, status)
    assert "example.org" not in line and "PRIVATE" not in line
    value = json.loads(line)
    assert value["mutation"] == "NONE"
    return value


class Planner(unittest.TestCase):
    def test_missing_snapshot(self):
        row = dict(example(), observations=[])
        self.assertEqual(check(row, 2), p.response("BLOCKED", "OBSERVATION_REQUIRED", "SUPPLY_SNAPSHOT"))

    def test_single(self):
        self.assertEqual(check(example("single"))["outcome"], "NO_OP")

    def test_one_plus_one(self):
        doc = example()
        doc["observations"]["current"] = doc["routes"][:2]
        result = check(doc, argv=["--preview"])
        self.assertEqual(result["changes"], 1)
        self.assertEqual(result["next"], "REVIEW_PLAN")
        self.assertEqual(set(result["preview"]["INFRA.md"]), {"controller", "ingress"})

    def test_expansion(self):
        doc = example("expanded")
        expected = check(doc)
        doc["prod"].reverse()
        doc["routes"].reverse()
        for item in doc["observations"]["evidence"].values():
            item["proofs"].reverse()
        doc["routes"][0]["name"] = "APP.EXAMPLE.ORG."
        self.assertEqual(check(doc), expected)
        doc["routes"][0]["target"] = "one"
        self.assertEqual(check(doc, 2)["reason"], "MIXED_BACKEND")
        item = doc["observations"]["evidence"]["app.example.org"]
        item["proofs"].append("authority_isolation")
        reassigned = check(doc)["simulation_id"]
        doc["routes"][0]["target"] = "two"
        self.assertNotEqual(check(doc)["simulation_id"], reassigned)
        before = check(doc)["simulation_id"]
        item["revision"] += 1
        self.assertNotEqual(check(doc)["simulation_id"], before)

    def test_identity(self):
        for change in ({"ingress": "one"}, {"prod": ["one", "one"]},
                       {"controller": ["one", "two"]}, {"controller": "other"}):
            check(dict(example(), **change), 2)
        for key in ("machine", "pin"):
            doc = example()
            edge = doc["observations"]["nodes"]["edge"]
            edge[key] = doc["observations"]["nodes"]["one"][key]
            self.assertEqual(check(doc, 2)["reason"], "BINDING_CHANGED")
            edge["expected_" + key] = edge[key]
            self.assertEqual(check(doc, 2)["reason"], "DUPLICATE_ID")

    def test_preconditions(self):
        for key, value, reason in (("active", True, "BUSY"), ("as_of", 3, "STALE"),
                                   ("as_of", 0, "STALE"), ("version", "unknown", "VERSION_UNKNOWN"),
                                   ("backup", "expired", "RESTORE_REQUIRED"),
                                   ("backup", "upload_only", "RESTORE_REQUIRED")):
            doc = example()
            doc["observations"][key] = value
            self.assertEqual(check(doc, 2)["reason"], reason)

    def test_routes(self):
        for name in ("a.demo.example.org", "a.b.demo.example.org",
                     "PANEL.example.org.", "*.nested.demo.example.org", "*.*.example.org"):
            doc = example()
            doc["routes"].append(dict(doc["routes"][0], name=name,
                                      kind="wildcard" if name.startswith("*") else "exact"))
            check(doc, 2)
        for name, item in example()["observations"]["evidence"].items():
            for proof in item["proofs"]:
                doc = example()
                doc["observations"]["evidence"][name]["proofs"].remove(proof)
                check(doc, 2)
        for position in (1, 2):
            doc = example()
            doc["routes"][position]["policy"] = "direct"
            self.assertEqual(check(doc, 2)["reason"], "CONTROL_EXPOSURE")

    def test_same_address(self):
        doc = example("expanded")
        doc["routes"][-1]["policy"] = "cf_proxy"
        evidence = doc["observations"]["evidence"]
        evidence["app.example.org"]["proofs"].extend(["zone_mtls", "source_filter"])
        self.assertEqual(check(doc, 2)["reason"], "SHARED_IP")
        for item in evidence.values():
            item["proofs"].append("shared_sni_acl")
        check(doc)

    def test_apex_and_numeric_names(self):
        doc = example()
        apex = dict(doc["routes"][0], kind="exact", name="demo.example.org")
        doc["routes"].append(apex)
        doc["observations"]["evidence"][apex["name"]] = dict(
            doc["observations"]["evidence"]["*.demo.example.org"])
        check(doc)
        apex["policy"] = "tunnel_ingress"
        self.assertEqual(check(doc, 2)["reason"], "NAME_CONFLICT")
        expanded = example("expanded")
        expanded["routes"].append(dict(apex, target="two", policy="direct"))
        self.assertEqual(check(expanded, 2)["reason"], "NAME_CONFLICT")
        for name in ("192.0.2.1", "127.1", "0x7f.0x1", "0177.00.1", "1.2.", "2130706433", "::1"):
            apex.update(name=name, policy="direct")
            self.assertEqual(check(doc, 2)["reason"], "INVALID_NAME")

    def test_second_prod_webhook(self):
        doc = example("expanded")
        row = doc["routes"][-1]
        row.update(service="webhook", policy="tunnel_prod")
        item = doc["observations"]["evidence"][row["name"]]
        self.assertEqual(check(doc, 2)["reason"], "PROOF_REQUIRED")
        item["proofs"].append("signed_webhook")
        result = check(doc, argv=["--preview"])
        self.assertIn("github.com/paracosm17/solo-vps", result["preview"]["AGENTS.md"])
        self.assertIn("solo-vps status --json", result["preview"]["AGENTS.md"])
        row.update(service="panel")
        self.assertEqual(check(doc, 2)["reason"], "CONTROL_EXPOSURE")

    def test_privacy_and_ownership(self):
        doc = example("expanded")
        obs = doc["observations"]
        obs["current"] = [dict(doc["routes"][-1])]
        doc["routes"][-1]["policy"] = "direct"
        self.assertEqual(check(doc, 2)["reason"], "POLICY_CHANGE_UNSUPPORTED")
        obs["current"] = []
        obs["evidence"]["app.example.org"]["owner"] = "foreign"
        self.assertEqual(check(doc, 2)["reason"], "OWNER_CONFLICT")
        self.assertEqual(check(dict(example("single"), require_restore=True), 2)["reason"],
                         "RESTORE_REQUIRED")

    def test_redaction(self):
        for raw in (b"{", b'{"field":"PRIVATE","field":2}', b"["*20+b"]"*20,
                    b"\xff", b" "*(p.LIMIT+1), dict(example(), password="PRIVATE")):
            check(raw, 2)
        self.assertEqual(check(example(), 2, ["--apply"])["reason"], "OFFLINE_ONLY")

    def test_cli(self):
        for raw, code in ((b"PRIVATE", 2), (p.encode(example()).encode(), 0)):
            run = subprocess.run([sys.executable, "-IB", str(HERE / "planner.py")],
                                 input=raw, capture_output=True, env={}, check=False)
            self.assertEqual((run.returncode, run.stderr), (code, b""))
            self.assertEqual(run.stdout.decode(), p.encode(check(raw, code)) + "\n")

    def test_offline(self):
        data = [p.encode(example(name)).encode() for name in ("single", "mini", "expanded")]
        attempts = []

        def deny(event, args):
            if event.startswith(("open", "socket.", "subprocess.", "os.", "shutil.")):
                attempts.append(event)
                raise RuntimeError("unexpected side effect")

        active = [True]
        sys.addaudithook(lambda event, args: deny(event, args) if active[0] else None)
        try:
            for raw in data:
                check(raw, argv=["--preview"])
        finally:
            active[0] = False
        self.assertEqual(attempts, [])


if __name__ == "__main__":
    unittest.main()
