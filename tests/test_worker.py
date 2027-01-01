"""Deterministic worker tests. All target paths and remote effects are replaced."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import agent_guide, coolify_nodes, operator_worker, worker_filter
from scripts import worker_model as model, worker_target as target
from scripts.existing_common import Stop, digest, encode
from scripts.node_inventory import ED25519


def sample():
    profile = dict(schema=model.FORMAT, name="extra", cluster="green", role="worker", connect_host="192.0.2.4",
                   connect_port=22, port=2222, ip="10.0.5.2", peer="10.0.5.1", interface="ens7")
    for i, key in enumerate(model.KEYS, 1):
        profile[key] = "ssh-ed25519 " + base64.b64encode(ED25519 + bytes([i]) * 32).decode()
    return profile


class ModelTests(unittest.TestCase):
    def test_worker_approval_covers_the_distribution_filter_and_release_map(self):
        profile = sample()
        baseline = operator_worker.sources()[1]
        original = Path.read_bytes
        for name in ("ansible/filter_plugins/solo_vps_target.py", "ansible/playbooks/group_vars/all/ubuntu.yml"):
            def changed(path):
                return original(path) + (b"\n# test\n" if path == operator_worker.ROOT / name else b"")

            with self.subTest(name=name), patch.object(Path, "read_bytes", changed):
                revision = operator_worker.sources()[1]
                self.assertNotEqual(baseline, revision)
                self.assertNotEqual(model.approval(profile, "prepare", "m", "b", None, baseline),
                                    model.approval(profile, "prepare", "m", "b", None, revision))
        self.assertEqual(operator_worker.sources()[1], baseline)

    def test_ansible_does_not_leave_plugin_bytecode_in_the_source(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(operator_worker.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=0)
            root = Path(folder)
            operator_worker.play("ansible-playbook", "prepare", sample(), root, root, "cap", "revision")
            run.assert_called_once()
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            self.assertEqual(env["ANSIBLE_HOST_KEY_CHECKING"], "True")
            self.assertNotIn("PYTHONPATH", env)

    def test_worker_profile_retains_legacy_membership_and_binds_new_hosts_to_the_os(self):
        old = sample()
        raw = encode(old)
        self.assertEqual(model.system(model.validate(old)), "ubuntu-24.04-amd64")
        self.assertEqual(encode(old), raw)
        new = dict(old, schema=model.PROFILE, system="ubuntu-26.04-amd64")
        noble = dict(new, system="ubuntu-24.04-amd64")
        trixie = dict(new, system="debian-13-amd64")
        self.assertEqual(len({model.approval(model.validate(p), "secure", "a", "b", None, "c")
                              for p in (old, new, noble, trixie)}), 4)
        self.assertEqual(len({digest(encode(p)) for p in (old, new, noble, trixie)}), 4)
        for bad in (dict(new, schema=model.FORMAT), dict(old, schema=model.PROFILE), dict(new, system=None),
                    dict(new, system="debian-13-arm64"), dict(new, system="debian-12-amd64"),
                    dict(new, system="ubuntu-26.04-arm64"), dict(new, schema="v3"), dict(new, system=[])):
            with self.subTest(bad=bad.get("system")), self.assertRaises(Stop):
                model.validate(bad)
        with patch.object(target, "run", return_value="amd64") as native, \
                patch.object(target.os, "geteuid", return_value=0), \
                patch.object(target.platform, "machine", return_value="x86_64") as machine, \
                patch.object(target.platform, "freedesktop_os_release") as release:
            release.return_value = dict(ID="ubuntu", VERSION_ID="24.04", VERSION_CODENAME="noble")
            for p in old, noble:
                target.check_system(p)
            with self.assertRaises(Stop):
                target.check_system(new)
            with self.assertRaises(Stop):
                target.check_system(trixie)
            release.return_value = dict(ID="debian", VERSION_ID="13", VERSION_CODENAME="trixie")
            target.check_system(trixie)
            for p in old, noble, new:
                with self.assertRaises(Stop):
                    target.check_system(p)
            for k, v in (("ID", "ubuntu"), ("VERSION_ID", "12"), ("VERSION_CODENAME", "bookworm")):
                with patch.dict(release.return_value, {k: v}), self.assertRaises(Stop):
                    target.check_system(trixie)
            native.return_value = "i386"
            with self.assertRaises(Stop):
                target.check_system(trixie)
            native.return_value = "amd64"
            release.return_value = dict(ID="ubuntu", VERSION_ID="26.04", VERSION_CODENAME="resolute")
            target.check_system(new)
            for p in old, noble:
                with self.assertRaises(Stop):
                    target.check_system(p)
            release.return_value["VERSION_CODENAME"] = "noble"
            with self.assertRaises(Stop):
                target.check_system(new)
            release.return_value["VERSION_CODENAME"] = "resolute"
            native.return_value = "i386"
            with self.assertRaises(Stop):
                target.check_system(new)
            native.return_value = "amd64"
            machine.return_value = "aarch64"
            with self.assertRaises(Stop):
                target.check_system(new)

    def test_debian_llmnr_requires_the_active_vendor_resolver(self):
        deb = dict(sample(), schema=model.PROFILE, system="debian-13-amd64")
        wildcard = 'UNCONN 0 0 0.0.0.0:5355 0.0.0.0:* users:(("systemd-resolve",pid=52,fd=5))'
        self.assertIn("udp dport 5355 drop", model.filter_rules(deb))
        self.assertNotIn("5355", model.filter_rules(sample()))
        with patch.object(target, "run") as probe, patch.object(target.os, "readlink") as exe:
            exe.return_value = "/usr/lib/systemd/systemd-resolved"
            for addr in ("0.0.0.0:5355", "[::]:5355"):
                line = wildcard.replace("0.0.0.0:5355", addr)
                probe.side_effect = [line, "52", line, "52"]
                target.check_listeners(deb)
            for bad, pid, profile in ((wildcard, "52", sample()), (wildcard, "53", deb),
                                      (wildcard + ",extra", "52", deb), (wildcard.split(" users")[0], "52", deb),
                                      (wildcard.replace(":5355", ":5356"), "52", deb),
                                      (wildcard.replace("systemd-resolve", "other"), "52", deb)):
                probe.side_effect = [bad, pid]
                with self.assertRaisesRegex(Stop, "EXTRA_LISTENER"):
                    target.check_listeners(profile)
            probe.side_effect = [wildcard, "52"]
            exe.return_value += " (deleted)"
            with self.assertRaisesRegex(Stop, "EXTRA_LISTENER"):
                target.check_listeners(deb)

    def test_admission(self):
        model.validate(sample())
        for key, value in (("role", "ingress"), ("role", "controller"), ("role", "planned"),
                           ("ip", "192.0.2.4"), ("peer", sample()["ip"]), ("panel_key", sample()["admin_key"]),
                           ("port", 22), ("connect_port", True), ("port", 65535), ("port", 1.5),
                           ("connect_host", "127.0.0.1"), ("interface", "lo"), ("interface", 'a"\naccept'),
                           ("interface", "br-lan"), ("name", "bad/alias"), ("untrusted", "x")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                model.validate({**sample(), key: value})
        model.validate(dict(sample(), connect_host="127.0.0.1"), lab=True)
        with self.assertRaises(Stop):
            model.validate(sample(), lab=True)

    def test_closed_network(self):
        files = model.files(sample())
        rules = files["inbound.nft"]
        self.assertIn('iifname "ens7" ip saddr 10.0.5.1 ip daddr 10.0.5.2 tcp dport 2222 accept', rules)
        self.assertIn("ct status dnat ct direction original drop", rules)
        self.assertIn("type filter hook forward priority -10; policy drop", rules)
        self.assertIn("Requires=solo-worker-filter.service", files["solo-worker.conf"])
        self.assertTrue(files["panel.pub"].startswith('from="10.0.5.1",restrict '))
        for setting in ("DisableForwarding yes", "PasswordAuthentication no", "ListenAddress 10.0.5.2:2222",
                        "AllowUsers root@10.0.5.1", "AuthorizedKeysFile /etc/solo-vps-worker/panel.pub"):
            self.assertIn(setting + "\n", files["sshd_config"])

    def test_actual_rules_require_contents_and_order(self):
        def rendered(n, *items):
            return encode({"nftables": [{"metainfo": {"version": n}}] +
                           [{"rule": {"handle": i + n, "expr": expr}} for i, expr in enumerate(items)]})
        expected = worker_filter.rules(rendered(1, "a", "b"))
        self.assertEqual(expected, worker_filter.rules(rendered(27, "a", "b")))
        for wrong in ((), ("a",), ("b", "a"), ("a", "x")):
            self.assertNotEqual(expected, worker_filter.rules(rendered(1, *wrong)))

    def test_genuine_denial_required(self):
        with patch.object(operator_worker.subprocess, "run") as run, patch.object(
                operator_worker, "bootstrap_key", return_value="key"):
            for rc, output in ((0, b""), (255, b"unreachable"), (255, b"Host key verification failed")):
                run.return_value = SimpleNamespace(returncode=rc, stderr=output)
                with self.assertRaisesRegex(Stop, "CHECK_BOOTSTRAP_ACCESS"):
                    operator_worker.deny_bootstrap(Path("/dummy"), Path("/dummy"), sample(), "key")
            run.return_value = SimpleNamespace(returncode=255, stderr=b"root: Permission denied (publickey).")
            operator_worker.deny_bootstrap(Path("/dummy"), Path("/dummy"), sample(), "key")

            with self.assertRaisesRegex(Stop, "BOOTSTRAP_KEY"):
                operator_worker.deny_bootstrap(Path("/dummy"), Path("/dummy"), sample(), "different")

    def test_unit_definition_before_start(self):
        name = target.DEPLOY
        approved = dict(NeedDaemonReload="no", DropInPaths="", FragmentPath=str(target.UNITS / name))
        first = dict(approved, FragmentPath=str(target.UNITS / target.FILTER), ActiveState="active")
        payload = b"file"
        expected = digest(payload)
        with patch.object(worker_filter, "unit_state", side_effect=[first, approved]), patch.object(
                worker_filter, "exclusive_filter", return_value=True), patch.object(
                Path, "is_symlink", return_value=False), patch.object(
                Path, "read_bytes", return_value=payload), patch.object(worker_filter, "matches", return_value=True):
            self.assertTrue(worker_filter.before_start(expected, expected, expected))
        for modified in (dict(NeedDaemonReload="yes"), dict(DropInPaths="/extra"), dict(FragmentPath="/other")):
            bad = dict(approved, **modified)
            with patch.object(worker_filter, "unit_state", return_value=bad), patch.object(
                    worker_filter, "exclusive_filter", return_value=True):
                with self.assertRaisesRegex(Stop, "SERVICE_DRIFT"):
                    target.unit(name)
            with patch.object(worker_filter, "unit_state", side_effect=[first, bad]) as state, patch.object(
                    worker_filter, "exclusive_filter", return_value=True), patch.object(
                    Path, "is_symlink", return_value=False), patch.object(Path, "read_bytes", return_value=payload):
                self.assertFalse(worker_filter.before_start(expected, expected))
                self.assertEqual([entry.args[0] for entry in state.call_args_list], list(worker_filter.SERVICES))
        with patch.object(worker_filter, "unit_state", return_value=approved):
            target.unit(name)  # The activation state is intentionally transitional.
            with self.assertRaisesRegex(Stop, "SERVICE_DRIFT"):
                target.unit(name, True)

    def test_new_keyscan_banner(self):
        node = sample()
        line = f"[{node['ip']}]:{node['port']} {node['ssh_host_key']}\n".encode()
        with patch.object(coolify_nodes.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout=b"# banner\n" + line)
            coolify_nodes.check_worker(node)
            run.return_value.stdout += line
            with self.assertRaisesRegex(Stop, "WORKER_HOST_CHANGED"):
                coolify_nodes.check_worker(node)

    def test_worker_guide_and_help(self):
        guide = agent_guide.notes("worker")["INFRA.md"].decode()
        self.assertIn("worker status", guide)
        self.assertNotIn("mini status", guide)
        cli = operator_worker.ROOT / "bin/solo-vps"
        help_text = subprocess.check_output([cli, "worker", "--help"], text=True)
        for stage in model.STAGES:
            self.assertIn(stage + "-plan", help_text)

    def test_second_access_and_match(self):
        with patch.object(target, "regular"), patch.object(Path, "glob", return_value=[]), patch.object(
                Path, "read_bytes", return_value=b"Include /etc/ssh/sshd_config.d/*.conf\nMatch User root\n"):
            with self.assertRaisesRegex(Stop, "UNSUPPORTED_SSH"):
                target.ssh_layout()
        with patch.object(target, "run", return_value="permitrootlogin yes"):
            with self.assertRaisesRegex(Stop, "SSH_DRIFT"):
                target.management(sample(), "1 2 3 22")

    def test_loader_can_flush_rules_on_reboot(self):
        with patch.object(worker_filter.subprocess, "run") as run:
            for state, active, allowed in (("disabled", "inactive", True), ("enabled", "inactive", False),
                                           ("disabled", "active", False)):
                run.return_value = SimpleNamespace(returncode=0, stdout=(
                    f"UnitFileState={state}\nActiveState={active}\nLoadState=loaded\n"))
                self.assertEqual(worker_filter.exclusive_filter(), allowed)

    def test_busy_and_drift(self):
        self.enterContext(patch.object(worker_filter, "exclusive_filter", return_value=True))
        with patch.object(target, "run", side_effect=["", "", "one connection"]):
            with self.assertRaisesRegex(Stop, "DEPLOY_SESSION_ACTIVE"):
                target.empty(sample())
        with patch.object(target, "run", side_effect=["", "volume"]):
            with self.assertRaisesRegex(Stop, "WORKER_BUSY"):
                target.empty(sample())
        with patch.object(target, "account_keys"), patch.object(os, "listdir", return_value=[]), patch.object(
                os.path, "lexists", side_effect=lambda path: path in (target.BASE, "/usr/bin/docker")):
            with self.assertRaisesRegex(Stop, "DEDICATED_HOST_REQUIRED"):
                target.clean(sample(), "secure", False)


class JournalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "managed/operation-guard/reservation.json"
        self.enterContext(patch.object(target, "RESERVATION", self.path))
        path = operator_worker.ROOT / "ansible/module_utils/solo_vps_guard.py"
        spec = importlib.util.spec_from_file_location("worker_test_guard", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        # Isolated uid substitution only. All directory, lock and receipt operations are real.
        uid = os.getuid()
        self.guard = SimpleNamespace(
            _reservation_directory=lambda path, owner, **kw: guard._reservation_directory(path, uid, **kw),
            _reservation_lock=lambda fd, name, owner, **kw: guard._reservation_lock(fd, name, uid, **kw),
            directory=lambda path, owner, **kw: guard.directory(path, uid, **kw),
            read_private_json=lambda fd, name, owner: guard.read_private_json(fd, name, uid),
            read_private=lambda fd, name, owner: guard.read_private(fd, name, uid),
            _exists=guard._exists, encode_json=guard.encode_json)
        self.library = guard
        self.host = self.enterContext(patch.object(target, "identity", return_value=("a"*64, "b"*64)))
        for name in ("ssh_layout", "clean", "empty", "quiet", "management", "policy", "regular"):
            self.enterContext(patch.object(target, name))
        self.keys = self.enterContext(patch.object(target, "account_keys"))
        self.enterContext(patch.object(target, "managed", return_value={}))
        self.enterContext(patch.object(agent_guide, "preflight"))
        self.enterContext(patch.object(agent_guide, "publish"))
        self.args = dict(profile=sample(), stage="prepare", lab=False, bootstrap="1"*64, code="c"*64, owner="d"*64)

    def request(self, action="show", **changes):
        return target.dispatch({**self.args, "action": action, **changes}, "", self.guard)

    def claim(self):
        plan = self.request()
        self.assertEqual(self.request("claim", approval=plan["plan_id"])["reason_code"], "CLAIMED")

    def test_crash_before_first_claim(self):
        plan = self.request()
        self.assertFalse(self.path.parent.parent.exists())
        self.path.parent.parent.mkdir()
        self.assertEqual(plan, self.request())
        self.path.parent.mkdir(mode=0o700)
        self.assertEqual(plan, self.request())
        with patch.object(os, "link", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.claim()
        self.assertEqual(plan, self.request())
        self.claim()
        with self.assertRaises(self.library.GuardError):
            self.library.validate_reservation(json.loads(self.path.read_bytes()))

    def test_pending_exclusive_reboot_and_unknown_member(self):
        self.claim()
        old = self.path.read_bytes()
        self.assertTrue(self.request(stage="status")["restart_needed"])
        with self.assertRaisesRegex(Stop, "REBOOT_REQUIRED"):
            self.request()
        with self.assertRaisesRegex(Stop, "CLAIM_MISMATCH"):
            self.request("finish", owner="e"*64)
        with self.assertRaisesRegex(Stop, "OPERATION_PENDING"):
            self.request(stage="secure")
        with self.assertRaisesRegex(Stop, "MEMBERSHIP_DRIFT"):
            self.request(profile=dict(sample(), name="other"))
        self.host.return_value = ("a"*64, "f"*64)
        with self.assertRaisesRegex(Stop, "OPERATION_PENDING"):
            self.request(code="f"*64)
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(self.request()["reason_code"], "RESUME")
        self.claim()
        self.assertEqual(self.request("finish")["phase"], "PREPARED")

    def test_bootstrap_bound_until_verified_handoff(self):
        plan = self.request()["plan_id"]
        other = "2"*64
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.request("claim", approval=plan, bootstrap=other)
        self.claim()
        with self.assertRaisesRegex(Stop, "BOOTSTRAP_KEY"):
            self.request("finish", bootstrap=other)
        self.request("finish")
        before = self.path.read_bytes()
        for value in (other, None):
            with self.assertRaisesRegex(Stop, "BOOTSTRAP_KEY"):
                self.request(stage="secure", bootstrap=value)
        self.keys.side_effect = Stop("ADMIN_DRIFT")
        for stage in ("status", "prepare", "secure"):
            with self.assertRaisesRegex(Stop, "ADMIN_DRIFT"):
                self.request(stage=stage)
        self.assertEqual(before, self.path.read_bytes())
        self.keys.side_effect = None
        self.args["stage"] = "secure"
        self.claim()
        self.request("finish")
        self.assertEqual(self.request(bootstrap=None)["reason_code"], "NO_OP")

    def test_interrupted_commit_and_retry(self):
        self.claim()
        old = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.request("finish")
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(self.request(stage="status")["reason_code"], "OPERATION_PENDING")
        self.host.return_value = ("a"*64, "f"*64)
        self.claim()
        self.request("finish")
        self.assertEqual(self.request()["changes"], 0)
        self.assertEqual(set(p.name for p in self.path.parent.iterdir()), {self.path.name, ".reservation.json.lock"})

    def test_interrupted_claim_preserves_the_last_approved_stage(self):
        self.claim()
        self.request("finish")
        self.args["stage"] = "secure"
        old = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.claim()
        self.assertEqual(old, self.path.read_bytes())
        self.assertEqual(self.request(stage="status")["phase"], "PREPARED")
        self.claim()
        self.request("finish")
        self.assertEqual(self.request()["changes"], 0)

    def test_pause_retire_and_stale_approval(self):
        for step in ("prepare", "secure", "pause", "unpause"):
            self.args["stage"] = step
            if step == "pause":
                original = self.request()["plan_id"]
            self.claim()
            self.request("finish")
            before = self.path.stat()
            self.assertEqual(self.request()["changes"], 0)
            self.assertEqual(before.st_ino, self.path.stat().st_ino)
        self.assertNotEqual(original, self.request(stage="pause")["plan_id"])
        with self.assertRaisesRegex(Stop, "PLAN_CHANGED"):
            self.request("claim", stage="pause", approval=original)
        self.args["stage"] = "retire"
        self.claim()
        self.assertEqual(self.request("finish")["reason_code"], "RETIRED")
        with self.assertRaisesRegex(Stop, "WRONG_PHASE"):
            self.request(stage="unpause")

    def test_reject_wrong_stage_and_unowned_files(self):
        self.claim()
        extra = self.path.parent / ".worker-unowned.next"
        extra.write_bytes(b"owner")
        with self.assertRaisesRegex(Stop, "OPERATION_CONFLICT"):
            self.request("finish")
        self.assertEqual(extra.read_bytes(), b"owner")
