from __future__ import annotations

import pathlib
import tempfile
import unittest
from unittest.mock import patch

from scripts.validate_backup_runtime_contract import ContractError, validate

ROOT = pathlib.Path(__file__).resolve().parents[1]


class BackupRuntimeContractTests(unittest.TestCase):
    def test_committed_runtime_contract_is_valid(self) -> None:
        validate(ROOT)

    def test_backup_can_change_database_owner_with_only_the_expected_capabilities(self) -> None:
        original = pathlib.Path.read_text
        for change in (
            "User=root\n", "AmbientCapabilities=CAP_SETUID\n",
            "CapabilityBoundingSet=CAP_SYS_ADMIN\n", "missing-setuid", "missing-nnp",
        ):
            def read(path, *args, **kwargs):
                text = original(path, *args, **kwargs)
                if path.name != "solo-vps-backup.service.j2":
                    return text
                if change == "missing-setuid":
                    return text.replace(" CAP_SETUID\n", "\n")
                if change == "missing-nnp":
                    return text.replace("NoNewPrivileges=true", "NoNewPrivileges=false")
                return text.replace("Group=root", change + "Group=root")

            with self.subTest(change=change), patch.object(pathlib.Path, "read_text", read):
                with self.assertRaises(ContractError):
                    validate(ROOT)

    def test_operation_yaml_respects_m20_line_length(self) -> None:
        operation = (ROOT / "ansible/roles/backup/tasks/operation.yml").read_text(encoding="utf-8")
        overlong = [(number, len(line)) for number, line in enumerate(operation.splitlines(), 1) if len(line) > 240]
        self.assertEqual(overlong, [])

    def test_missing_retention_confirmation_boundary_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for relative in (
                "scripts/restic_runtime.py",
                "ansible/roles/backup/defaults/main.yml",
                "ansible/roles/backup/tasks/runtime.yml",
                "ansible/roles/backup/tasks/verify-runtime.yml",
                "ansible/roles/backup/tasks/operation.yml",
                "ansible/roles/backup/templates/solo-vps-backup.service.j2",
                "ansible/roles/backup/templates/solo-vps-backup.timer.j2",
                "ansible/roles/backup/templates/solo-vps-backup-maintenance.service.j2",
                "ansible/roles/backup/templates/solo-vps-backup-maintenance.timer.j2",
                "Makefile",
            ):
                src = ROOT / relative
                dst = root / relative
                dst.parent.mkdir(parents=True, exist_ok=True)
                text = src.read_text(encoding="utf-8")
                if relative == "scripts/restic_runtime.py":
                    text = text.replace("retention apply requires the exact reviewed-plan confirmation", "unsafe")
                dst.write_text(text, encoding="utf-8")
            with self.assertRaises(ContractError):
                validate(root)


if __name__ == "__main__":
    unittest.main()
