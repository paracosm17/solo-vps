from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.validate_readme_contract import ContractError, link_targets, validate_readme


ROOT = Path(__file__).resolve().parents[1]


class ReadmeContractTests(unittest.TestCase):
    def make_fixture(self) -> Path:
        temp = Path(tempfile.mkdtemp(prefix="solo-vps-readme-test-"))
        self.addCleanup(shutil.rmtree, temp, ignore_errors=True)

        seed_paths = (
            "README.md",
            "README.en.md",
            "README.zh-CN.md",
            "Makefile",
            "docs/quick-start.md",
            "docs/command-reference.md",
        )
        for relative in seed_paths:
            src = ROOT / relative
            dst = temp / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        # Copy the direct local link targets used by the documents that the
        # validator checks. The fixture stays representative as navigation evolves.
        for relative in seed_paths:
            if relative == "Makefile":
                continue
            source_path = ROOT / relative
            for target in link_targets(source_path.read_text(encoding="utf-8")):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                clean = target.split("#", 1)[0]
                if not clean:
                    continue
                src = (source_path.parent / clean).resolve()
                try:
                    rel = src.relative_to(ROOT)
                except ValueError:
                    continue
                if not src.is_file():
                    continue
                dst = temp / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        return temp

    def mutate(self, root: Path, relative: str, old: str, new: str, *, all_matches: bool = False) -> None:
        path = root / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, -1 if all_matches else 1), encoding="utf-8")

    def test_current_contract_passes(self) -> None:
        validate_readme(ROOT)
        validate_readme(self.make_fixture())

    def test_localized_contract(self) -> None:
        changes = (
            ("README.md", "Проект студии смысла.нет", "Solo VPS"),
            ("README.en.md", "](README.zh-CN.md)", "](README.zh.md)"),
            ("README.zh-CN.md", "验证管理员登录", "跳过登录验证"),
            ("README.zh-CN.md", "](docs/rebuild.zh.md)", "](docs/missing.md)"),
            ("README.md", "make platform", "make other"),
            ("README.zh-CN.md", "bin/solo-vps agent --task worker", "bin/solo-vps agent"),
            ("docs/assets/brand/solo-vps-banner.zh-CN.svg", ">smisla.net 工作室出品</text>", ">Solo VPS</text>"),
        )
        for name, old, new in changes:
            with self.subTest(name=name, old=old):
                root = self.make_fixture()
                self.mutate(root, name, old, new)
                with self.assertRaises(ContractError):
                    validate_readme(root)

    def test_supported_ubuntu_releases_prioritize_2604(self) -> None:
        readme = (ROOT / "README.en.md").read_text(encoding="utf-8")
        quick_start = (ROOT / "docs/quick-start.md").read_text(encoding="utf-8")
        self.assertIn("Ubuntu 26.04 LTS", readme)
        self.assertIn("Ubuntu 24.04 LTS", readme)
        self.assertLess(readme.index("Ubuntu 26.04 LTS"), readme.index("Ubuntu 24.04 LTS"))
        self.assertIn("Ubuntu 26.04 LTS", quick_start)
        self.assertIn("Ubuntu 24.04 LTS", quick_start)
        self.assertLess(quick_start.index("Ubuntu 26.04 LTS"), quick_start.index("Ubuntu 24.04 LTS"))

    def test_missing_minimum_resources_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "2 vCPU, 2 GiB RAM and 30 GiB free disk", "any resources")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_quick_start_rejects_missing_ubuntu_24_target(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "docs/quick-start.md", "Ubuntu 24.04 LTS", "Ubuntu 22.04 LTS")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_readme_rejects_missing_experimental_scope(self) -> None:
        root = self.make_fixture()
        self.mutate(
            root,
            "README.en.md",
            "setup skill and Coolify Stable require Ubuntu 24.04 amd64",
            "setup skill and Coolify Stable support both releases",
        )
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_unknown_make_target_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "docs/quick-start.md", "make platform\n", "make platform\nmake imaginary-target\n")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_missing_automated_setup_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "make setup", "make help")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_missing_apply_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "make apply", "make help", all_matches=True)
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_missing_canonical_quick_start_link_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "https://docs.solo-vps.smisla.net/quick-start/", "https://docs.solo-vps.smisla.net/preflight/", all_matches=True)
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_primary_lifecycle_order_is_enforced(self) -> None:
        root = self.make_fixture()
        path = root / "README.en.md"
        text = path.read_text(encoding="utf-8")
        start = text.index("## Quick Start")
        end = text.index("## Documentation")
        section = text[start:end]
        apply = section.index("make apply")
        secure = section.index("make secure")
        section = section[:apply] + "make secure" + section[apply + len("make apply"):secure] + "make apply" + section[secure + len("make secure"):]
        path.write_text(text[:start] + section + text[end:], encoding="utf-8")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_missing_detailed_admin_key_step_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "docs/quick-start.md", "make human-admin-key-stdin", "make help", all_matches=True)
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_missing_data_rollback_boundary_is_rejected(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", "does not undo database migrations or data changes", "undoes all changes")
        with self.assertRaises(ContractError):
            validate_readme(root)

    def test_banner_requires_accessible_project_title(self) -> None:
        root = self.make_fixture()
        self.mutate(root, "README.en.md", 'alt="Solo VPS · Ubuntu and Coolify"', 'alt=""')
        with self.assertRaisesRegex(ContractError, "accessible title"):
            validate_readme(root)

    def test_missing_header_asset_is_rejected(self) -> None:
        root = self.make_fixture()
        (root / "docs/assets/brand/solo-vps-banner.svg").unlink()
        with self.assertRaises(ContractError):
            validate_readme(root)


if __name__ == "__main__":
    unittest.main()
