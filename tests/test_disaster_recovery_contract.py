from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from scripts import validate_disaster_recovery_contract as contract

ROOT = Path(__file__).resolve().parents[1]


class DisasterRecoveryContractTests(unittest.TestCase):
    def test_repository_contract_passes(self):
        contract.validate(ROOT)

    def test_recovery_plan_and_guides_preserve_distribution_and_release(self):
        for lang, suffix, guide_rule, plan_rule in (
            ("ru", ".ru", "той же системой и версией", "тем же дистрибутивом и версией"),
            ("en", "", "same distribution and release", "same distribution and release"),
            ("zh-CN", ".zh", "相同系统和版本", "发行版及版本相同"),
        ):
            with self.subTest(lang=lang):
                name = f"docs/disaster-recovery{suffix}.md"
                guide = (ROOT / name).read_text(encoding="utf-8")
                plan = subprocess.run(
                    ["make", "-s", "recover"], cwd=ROOT, env=dict(os.environ, SOLO_VPS_LANG=lang),
                    text=True, capture_output=True, check=True, timeout=15,
                ).stdout
                for release in ("Ubuntu 26.04", "Ubuntu 24.04", "Debian 13"):
                    self.assertIn(release, guide)
                    self.assertIn(release, plan)
                self.assertIn(guide_rule, guide)
                self.assertIn(plan_rule, plan)
                self.assertIn(name, plan)
                self.assertIn("make recovery-kit-verify", plan)

    @unittest.skipUnless(Path("/proc/sys/kernel/random/uuid").is_file(), "Linux UUID source required")
    def test_full_restore_example_leaves_directory_creation_to_ansible(self):
        paths = set()
        for suffix in ("", ".ru", ".zh"):
            with self.subTest(suffix=suffix):
                guide = (ROOT / f"docs/disaster-recovery{suffix}.md").read_text(encoding="utf-8")
                snippets = re.findall(r"^```bash\n(.*?)\n```$", guide, re.M | re.S)
                restore, = (s for s in snippets if "make backup-restore-staging " in s)
                setup = snippets[snippets.index(restore) - 1]
                snippet = setup + "\n" + restore
                self.assertNotIn("mktemp -d /var/tmp/solo-vps-disaster-recovery", guide)
                # Only shell builtins are available. No Ansible, sudo or real restore.
                stub = "make() { printf '%s\\n' \"$@\"; }\n"
                with tempfile.TemporaryDirectory() as folder:
                    output = subprocess.run(
                        ["/bin/bash", "--noprofile", "--norc", "-eu", "-c",
                         stub + snippet + '\nprintf "%s\\n" "$RECOVERY_STAGING_ROOT"'],
                        env={"PATH": folder}, cwd=folder, stdin=subprocess.DEVNULL, timeout=10,
                        capture_output=True, text=True, check=True,
                    )
                    self.assertFalse(list(Path(folder).iterdir()))
                command, target, consent, retained = output.stdout.splitlines()
                self.assertEqual(command, "backup-restore-staging")
                self.assertEqual(target, "RECOVERY_STAGING_ROOT=" + retained)
                self.assertRegex(retained, r"^/var/tmp/solo-vps-disaster-recovery/recovery-[0-9a-f-]{36}$")
                self.assertEqual(consent, "RECOVERY_STAGING_CONFIRM="
                                 "I_HAVE_VERIFIED_A_PRIVATE_DISASTER_RECOVERY_STAGING_DIRECTORY")
                paths.add(retained)
        self.assertEqual(len(paths), 3)

    def copy_repo_slice(self, target: Path) -> None:
        for rel in (
            "docs/contracts/disaster-recovery-policy.yml",
            "docs/disaster-recovery.md",
            "scripts/recovery_kit.py",
            "scripts/coolify_instance_restore.py",
            "scripts/restic_runtime.py",
            "ansible/roles/backup/defaults/main.yml",
            "Makefile",
        ):
            source = ROOT / rel
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)

    def test_contract_rejects_raw_database_tree_reintroduction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_repo_slice(root)
            path = root / "docs/contracts/disaster-recovery-policy.yml"
            text = path.read_text(encoding="utf-8").replace("    - /data/coolify/databases\n", "")
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(contract.DisasterRecoveryContractError):
                contract.validate(root)

    def test_contract_rejects_old_env_wholesale_restore_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_repo_slice(root)
            path = root / "docs/contracts/disaster-recovery-policy.yml"
            path.write_text(path.read_text(encoding="utf-8").replace("old_env_wholesale_copy: forbidden", "old_env_wholesale_copy: allowed"), encoding="utf-8")
            with self.assertRaises(contract.DisasterRecoveryContractError):
                contract.validate(root)

    def test_contract_rejects_missing_private_restic_staging_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_repo_slice(root)
            path = root / "scripts/restic_runtime.py"
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "I_HAVE_VERIFIED_A_PRIVATE_DISASTER_RECOVERY_STAGING_DIRECTORY",
                    "REMOVED_STAGING_CONFIRM",
                ),
                encoding="utf-8",
            )
            with self.assertRaises(contract.DisasterRecoveryContractError):
                contract.validate(root)

    def test_contract_rejects_missing_target_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_repo_slice(root)
            path = root / "scripts/coolify_instance_restore.py"
            path.write_text(path.read_text(encoding="utf-8").replace("I_HAVE_VERIFIED_THE_REPLACEMENT_VPS_FOR_COOLIFY_RESTORE", "REMOVED_CONFIRM"), encoding="utf-8")
            with self.assertRaises(contract.DisasterRecoveryContractError):
                contract.validate(root)

    def test_rejects_broad_local_authorization_of_recovered_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_repo_slice(root)
            policy = root / "docs/contracts/disaster-recovery-policy.yml"
            text = policy.read_text(encoding="utf-8").replace(
                "unrelated_recovered_keys_reauthorized_locally: false",
                "unrelated_recovered_keys_reauthorized_locally: true",
            )
            policy.write_text(text, encoding="utf-8")
            with self.assertRaises(contract.DisasterRecoveryContractError):
                contract.validate(root)


if __name__ == "__main__":
    unittest.main()
