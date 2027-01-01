from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.validate_community_policy import ContractError, validate_community_policy


ROOT = Path(__file__).resolve().parents[1]


class CommunityPolicyTests(unittest.TestCase):
    def make_fixture(self) -> Path:
        temp = Path(tempfile.mkdtemp(prefix="solo-vps-community-policy-test-"))
        self.addCleanup(shutil.rmtree, temp, ignore_errors=True)
        for path in (
            "SECURITY.md",
            "CONTRIBUTING.md",
            "README.en.md",
            "PROJECT_PASSPORT.md",
            "ROADMAP.md",
            "LICENSE",
            "LICENSES/Apache-2.0.txt",
            "docs/license-choice.md",
            "docs/license-choice.zh.md",
            "docs/license-choice.ru.md",
            "docs-ui/COSS-LICENSE",
            "LICENSES/Solo-VPS-grant.md",
            "docs/index.md",
            "docs/architecture.md",
            "docs/dependency-hygiene.md",
            "docs/command-reference.md",
            ".agents/skills/solo-vps-project-engineer/ROADMAP_PROTOCOL.md",
        ):
            src = ROOT / path
            dst = temp / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return temp

    def mutate(self, root: Path, relative: str, old: str, new: str) -> None:
        path = root / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_current_contract_passes(self) -> None:
        validate_community_policy(ROOT)

    def test_placeholder_security_email_is_rejected(self) -> None:
        root = self.make_fixture()
        with (root / "SECURITY.md").open("a", encoding="utf-8") as handle:
            handle.write("\nContact: security@example.com\n")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_missing_private_reporting_boundary_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "SECURITY.md", "Private vulnerability reporting", "Security reports")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_contributing_without_apache_terms_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "CONTRIBUTING.md", "Existing Apache-2.0 rights remain intact", "compatible with another license")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_modified_license_file_is_rejected(self) -> None:
        root = self.make_fixture()
        with (root / "LICENSE").open("a", encoding="utf-8") as handle:
            handle.write("modified\n")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_unfilled_copyright_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "LICENSES/Apache-2.0.txt", "Copyright 2026 Alex (paracosm17)",
                    "Copyright [yyyy] [name of copyright owner]")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_modified_license_terms_are_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "LICENSES/Apache-2.0.txt", "Version 2.0, January 2004", "Version 2.0, January 2026")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_both_copies_must_preserve_standard_apache_terms(self) -> None:
        root = self.make_fixture()
        for path in ("LICENSE", "LICENSES/Apache-2.0.txt"):
            self.mutate(root, path, "January 2004", "January 2005")
        with self.assertRaisesRegex(ContractError, "canonical"):
            validate_community_policy(root)

    def test_grant_and_third_party_notices_are_preserved(self) -> None:
        for path in ("LICENSES/Solo-VPS-grant.md", "docs-ui/COSS-LICENSE"):
            with self.subTest(path=path):
                root = self.make_fixture()
                (root / path).write_text("replaced", encoding="utf-8")
                with self.assertRaisesRegex(ContractError, "notice"):
                    validate_community_policy(root)

    def test_localized_license_guidance_preserves_effective_date(self) -> None:
        for suffix in ("", ".ru", ".zh"):
            root = self.make_fixture()
            self.mutate(root, f"docs/license-choice{suffix}.md", "2027-01-01", "2026-01-01")
            with self.assertRaises(ContractError):
                validate_community_policy(root)

    def test_redistribution_must_not_gain_a_private_only_restriction(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "LICENSE", "Grant of Copyright License", "Only noncommercial use")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_missing_prior_license_is_rejected(self) -> None:
        root = self.make_fixture()
        (root / "LICENSES/Apache-2.0.txt").unlink()
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_license_note_without_baseline_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "docs/license-choice.md", "946328835aa679201f3e7e78720eb9c066c86303", "unknown")
        with self.assertRaises(ContractError):
            validate_community_policy(root)

    def test_readme_without_security_link_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "[`SECURITY.md`](SECURITY.md)", "[`security policy`](SECURITY-POLICY.md)")
        with self.assertRaises(ContractError):
            validate_community_policy(root)


if __name__ == "__main__":
    unittest.main()
