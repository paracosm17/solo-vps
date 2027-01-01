from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts.prove_disposable_clean_target import (
    CONFIRMATION,
    LAB_GUEST,
    PROVIDER_RECOVERY_CONFIRMATION,
    ProofError,
    identity_witness,
    require_root_login_denied,
    configured_production_host,
    parse_recap,
    refuse_production_or_local_target,
    sanitize_failure,
    validate_inputs,
    write_evidence,
    remote_clean_preflight,
    system_label,
)


class DisposableCleanTargetUnitTests(unittest.TestCase):
    def args(self, root: Path) -> argparse.Namespace:
        identity = root / "bootstrap"
        identity.write_text("private-test-placeholder\n", encoding="utf-8")
        return argparse.Namespace(
            confirm=CONFIRMATION,
            provider_recovery_confirm=PROVIDER_RECOVERY_CONFIRMATION,
            target_id="clean-target-123456",
            host_key_sha256="SHA256:abcdefghijklmnopqrstuvwxyzABCDEFGH1234567890=",
            bootstrap_identity=identity,
            bootstrap_user="root",
            admin_user="ops",
        )

    def test_preflight_shell_rejects_existing_state_and_dangling_links(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            args = self.args(folder)
            args.target = "example.invalid"
            with mock.patch("scripts.prove_disposable_clean_target.run_capture", return_value="") as capture:
                with self.assertRaises(ProofError):
                    remote_clean_preflight(args, folder / "known_hosts")
            script = capture.call_args.args[1][-1]
            checks = script[script.index("require_absent()"):script.index("if getent passwd")]
            paths = re.findall(r"^require_absent (\S+)", checks, re.M)
            self.assertTrue({"/data/coolify", "/var/lib/solo-vps", "/etc/ssh/sshd_config.d/00-solo-vps-hardening.conf",
                             "/etc/ssh/sshd_config.d/99-solo-vps.conf"}.issubset(paths))
            isolated = "ROOT=''\n" + checks.replace("require_absent /", "require_absent ./")

            def probe():
                return subprocess.run(["/bin/sh", "-eu", "-c", isolated], cwd=folder, capture_output=True, timeout=5)

            self.assertEqual(probe().returncode, 0)
            for path in paths:
                with self.subTest(path=path):
                    target = folder / path.lstrip("/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch()
                    self.assertEqual(probe().returncode, 42)
                    target.unlink()
                    target.symlink_to("missing")
                    self.assertEqual(probe().returncode, 42)
                    target.unlink()

    def test_root_denial_requires_original_key_and_an_actual_authentication_failure(self):
        with tempfile.TemporaryDirectory() as work, mock.patch("subprocess.run") as run:
            key = self.args(Path(work)).bootstrap_identity
            known = Path(work) / "known_hosts"
            witness = identity_witness(key)
            denied = b"root@example.invalid: Permission denied (publickey).\n"
            run.return_value = subprocess.CompletedProcess([], 255, b"", denied)
            require_root_login_denied(key, known, "example.invalid", witness=witness)
            for code, error in ((0, b""), (255, b"Connection timed out"), (1, denied),
                                (255, b"Load key: missing\n" + denied), (255, b"Host key verification failed."),
                                (255, denied.replace(b"root@", b"ops@"))):
                run.return_value = subprocess.CompletedProcess([], code, b"", error)
                with self.subTest(code=code, error=error), self.assertRaises(ProofError):
                    require_root_login_denied(key, known, "example.invalid", witness=witness)
            run.reset_mock()
            key.write_text("other disposable identity")
            with self.assertRaises(ProofError):
                require_root_login_denied(key, known, "example.invalid", witness=witness)
            run.assert_not_called()

    def test_inputs_accept_explicit_safety_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            validate_inputs(self.args(Path(tmp)))

    def test_extended_wait_only_applies_to_the_private_lab_guest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.tcg_lab = True
            args.target = LAB_GUEST
            with self.assertRaisesRegex(ProofError, "emulation"):
                validate_inputs(args)
            args.target_id = "svlab-" + "0" * 16
            validate_inputs(args)
            args.target = "example.invalid"
            with self.assertRaisesRegex(ProofError, "emulation"):
                validate_inputs(args)
            args.target = LAB_GUEST
            args.provider_recovery_confirm = ""
            with self.assertRaisesRegex(ProofError, "recovery confirmation"):
                validate_inputs(args)

    def test_clean_preflight_accepts_supported_ubuntu_lts_releases(self) -> None:
        known_hosts = Path("known_hosts")
        for version, codename in (("24.04", "noble"), ("26.04", "resolute")):
            output = (
                f"OS_ID=ubuntu\nOS_VERSION={version}\nOS_CODENAME={codename}\n"
                "ARCH=x86_64\nDPKG_ARCH=amd64\nMARKER_VALUE=clean-target-123456\n"
                "MARKER_MODE=root:root:600\nCLEAN=YES\n"
            )
            args = argparse.Namespace(
                admin_user="ops",
                bootstrap_identity=Path("bootstrap"),
                bootstrap_user="root",
                target="example.invalid",
                target_id="clean-target-123456",
            )
            with self.subTest(version=version), mock.patch(
                "scripts.prove_disposable_clean_target.run_capture", return_value=output
            ):
                facts = remote_clean_preflight(args, known_hosts)
                self.assertEqual(facts["OS_VERSION"], version)

    def test_debian_preflight_and_sanitized_evidence_require_the_exact_native_profile(self) -> None:
        args = argparse.Namespace(admin_user="ops", bootstrap_identity=Path("bootstrap"), bootstrap_user="root",
                                  target="example.invalid", target_id="clean-target-123456")
        text = ("OS_ID=debian\nOS_VERSION=13\nOS_CODENAME=trixie\nARCH=x86_64\nDPKG_ARCH=amd64\n"
                "MARKER_VALUE=clean-target-123456\nMARKER_MODE=root:root:600\nCLEAN=YES\n")
        pins = Path("known_hosts")
        with mock.patch("scripts.prove_disposable_clean_target.run_capture", return_value=text) as probe:
            facts = remote_clean_preflight(args, pins)
            self.assertEqual(system_label(facts), "Debian 13")
            script = probe.call_args.args[1][-1]
            self.assertIn("dpkg --print-architecture", script)
            self.assertIn("Status: inactive", script)
            for old, new in (("debian", "ubuntu"), ("13", "12"), ("trixie", "bookworm"),
                             ("x86_64", "aarch64"), ("amd64", "i386"), ("DPKG_ARCH=amd64\n", ""),
                             ("600", "644"), ("YES", "NO")):
                probe.return_value = text.replace(old, new)
                with self.subTest(old=old), self.assertRaises(ProofError):
                    remote_clean_preflight(args, pins)

    def test_clean_preflight_rejects_ubuntu_release_outside_supported_lts_pair(self) -> None:
        args = argparse.Namespace(
            admin_user="ops",
            bootstrap_identity=Path("bootstrap"),
            bootstrap_user="root",
            target="example.invalid",
            target_id="clean-target-123456",
        )
        output = (
            "OS_ID=ubuntu\nOS_VERSION=25.04\nOS_CODENAME=plucky\n"
            "ARCH=x86_64\nDPKG_ARCH=amd64\nMARKER_VALUE=clean-target-123456\n"
            "MARKER_MODE=root:root:600\nCLEAN=YES\n"
        )
        with mock.patch("scripts.prove_disposable_clean_target.run_capture", return_value=output):
            with self.assertRaises(ProofError):
                remote_clean_preflight(args, Path("known_hosts"))

    def test_clean_preflight_rejects_codename_that_does_not_match_release(self) -> None:
        args = argparse.Namespace(
            admin_user="ops",
            bootstrap_identity=Path("bootstrap"),
            bootstrap_user="root",
            target="example.invalid",
            target_id="clean-target-123456",
        )
        output = (
            "OS_ID=ubuntu\nOS_VERSION=26.04\nOS_CODENAME=noble\n"
            "ARCH=x86_64\nDPKG_ARCH=amd64\nMARKER_VALUE=clean-target-123456\n"
            "MARKER_MODE=root:root:600\nCLEAN=YES\n"
        )
        with mock.patch("scripts.prove_disposable_clean_target.run_capture", return_value=output):
            with self.assertRaises(ProofError):
                remote_clean_preflight(args, Path("known_hosts"))

    def test_inputs_reject_missing_disposable_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.confirm = "yes"
            with self.assertRaises(ProofError):
                validate_inputs(args)

    def test_inputs_reject_missing_provider_recovery_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.provider_recovery_confirm = "yes"
            with self.assertRaises(ProofError):
                validate_inputs(args)

    def test_inputs_reject_short_target_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.target_id = "short"
            with self.assertRaises(ProofError):
                validate_inputs(args)

    def test_inputs_reject_bad_host_key_fingerprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.host_key_sha256 = "not-a-fingerprint"
            with self.assertRaises(ProofError):
                validate_inputs(args)

    def test_inputs_reject_missing_bootstrap_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.args(Path(tmp))
            args.bootstrap_identity = Path(tmp) / "missing"
            with self.assertRaises(ProofError):
                validate_inputs(args)

    def test_parse_recap_reads_last_ansible_summary(self) -> None:
        output = """
PLAY RECAP ****
solo_vps : ok=90 changed=12 unreachable=0 failed=0 skipped=2 rescued=0 ignored=0
"""
        self.assertEqual(
            parse_recap(output, "bootstrap"),
            {"ok": 90, "changed": 12, "unreachable": 0, "failed": 0},
        )

    def test_parse_recap_rejects_missing_summary(self) -> None:
        with self.assertRaises(ProofError):
            parse_recap("no recap here", "bootstrap")

    def test_sanitize_failure_redacts_target_and_private_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "private-key"
            raw = f"host 198.51.100.4 key {key}\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakePayload comment\n"
            clean = sanitize_failure(raw, "198.51.100.4", [key])
            self.assertNotIn("198.51.100.4", clean)
            self.assertNotIn(str(key), clean)
            self.assertNotIn("AAAAC3NzaC1lZDI1NTE5AAAAIFakePayload", clean)
            self.assertIn("<disposable-target>", clean)
            self.assertIn("<private-key-path>", clean)

    def test_evidence_writer_uses_private_file_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = write_evidence(Path(tmp) / "evidence", {"public_safe": True})
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            self.assertEqual(dest.parent.stat().st_mode & 0o777, 0o700)

    def test_refuses_target_that_is_controller_local(self) -> None:
        with mock.patch("scripts.prove_disposable_clean_target.resolve_ips", return_value={__import__("ipaddress").ip_address("127.0.0.1")}), mock.patch(
            "scripts.prove_disposable_clean_target.local_ips",
            return_value={__import__("ipaddress").ip_address("127.0.0.1")},
        ):
            with self.assertRaises(ProofError):
                refuse_production_or_local_target("127.0.0.1")

    def test_refuses_configured_production_host(self) -> None:
        import ipaddress

        mapping = {
            "clean.example": {ipaddress.ip_address("203.0.113.40")},
            "prod.example": {ipaddress.ip_address("203.0.113.40")},
        }
        with mock.patch("scripts.prove_disposable_clean_target.local_ips", return_value={ipaddress.ip_address("127.0.0.1")}), mock.patch(
            "scripts.prove_disposable_clean_target.configured_production_host", return_value="prod.example"
        ), mock.patch("scripts.prove_disposable_clean_target.resolve_ips", side_effect=lambda host: mapping[host]):
            with self.assertRaises(ProofError):
                refuse_production_or_local_target("clean.example")

    def test_allows_distinct_remote_nonproduction_target(self) -> None:
        import ipaddress

        mapping = {
            "clean.example": {ipaddress.ip_address("203.0.113.40")},
            "prod.example": {ipaddress.ip_address("203.0.113.41")},
        }
        with mock.patch("scripts.prove_disposable_clean_target.local_ips", return_value={ipaddress.ip_address("127.0.0.1")}), mock.patch(
            "scripts.prove_disposable_clean_target.configured_production_host", return_value="prod.example"
        ), mock.patch("scripts.prove_disposable_clean_target.resolve_ips", side_effect=lambda host: mapping[host]):
            refuse_production_or_local_target("clean.example")

    def test_configured_production_host_reads_external_state_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = base / "solo-vps/config/config.yml"
            config.parent.mkdir(parents=True)
            config.write_text("server:\n  host: prod.example\n", encoding="utf-8")
            with mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(base)}, clear=True):
                self.assertEqual(configured_production_host(), "prod.example")


if __name__ == "__main__":
    unittest.main()
