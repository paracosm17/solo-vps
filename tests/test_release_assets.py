"""Archives use the selected tree. Private inputs and existing outputs never join a release."""
from io import BytesIO
from pathlib import Path
import re
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import release_assets as assets


class ReleaseAssets(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.stamp = "b" * 40
        self.common = {name: f"test {name}".encode() for name in assets.NOTICES}

    def test_source_archive_folder_matches_release_in_each_locale(self):
        root = Path(__file__).resolve().parents[1]
        config = (root / "mkdocs.yml").read_text(encoding="utf-8")
        version, = re.findall(r"^  version: v(\d+\.\d+\.\d+)$", config, re.MULTILINE)
        folder = f"solo-vps-{version}"
        for suffix in ("", ".ru", ".zh"):
            with self.subTest(suffix=suffix):
                body = (root / "docs" / f"quick-start{suffix}.md").read_text(encoding="utf-8")
                self.assertIn(f"/archive/refs/tags/v{version}.zip", body)
                prepare = body.index("mkdir -m 700 /root/solo-vps-upload")
                self.assertLess(prepare, body.index("scp solo-vps.zip"))
                self.assertEqual(body.count(":/root/solo-vps-upload/solo-vps.zip"), 2)
                self.assertIn("unzip -q /root/solo-vps-upload/solo-vps.zip -d /root", body)
                self.assertNotIn(":/root/solo-vps.zip", body)
                self.assertEqual(set(re.findall(r"solo-vps-\d+\.\d+\.\d+", body)), {folder})
                self.assertIn(f"test ! -e /root/{folder} && test ! -L /root/{folder} &&", body)
                self.assertIn(f"mv -T /root/{folder} /root/solo-vps &&", body)

    def contents(self, kind, extra, *, link=None, omit=None):
        stream = BytesIO()
        with tarfile.open(fileobj=stream, mode="w:") as tar:
            for name, content in {**self.common, **extra}.items():
                if name == omit:
                    continue
                entry = tarfile.TarInfo(name)
                if name == link:
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "untrusted"
                else:
                    entry.size = len(content)
                tar.addfile(entry, BytesIO(content))
        with patch.object(assets.subprocess, "check_output", return_value=stream.getvalue()) as read:
            results = assets.payload(self.stamp, kind)
        self.assertIn(self.stamp, read.call_args.args[0])
        return results

    def test_complete_deterministic_archives_and_existing_output(self):
        for kind in assets.SKILLS:
            files = self.contents(kind, {f"skills/{kind}/SKILL.md": b"skill"})
            first = self.base / f"{kind}.zip"
            other = self.base / f"{kind}-other.zip"
            assets.write(kind, first, files)
            assets.write(kind, other, files)
            with self.assertRaises(FileExistsError):
                assets.write(kind, first, {})
            self.assertEqual(first.read_bytes(), other.read_bytes())
            with zipfile.ZipFile(first) as saved:
                self.assertEqual(set(saved.namelist()), {f"{kind}/{name}" for name in (*self.common, "RELEASE.txt", "SKILL.md")})
                self.assertIn(f"{kind}/LICENSES/Solo-VPS-grant.md", saved.namelist())
                self.assertIn(b"Apache-2.0", saved.read(f"{kind}/RELEASE.txt"))
                self.assertIn(b"LICENSES/Solo-VPS-grant.md", saved.read(f"{kind}/RELEASE.txt"))
                for name, value in self.common.items():
                    self.assertEqual(saved.read(f"{kind}/{name}"), value)
                self.assertIn(self.stamp, saved.read(f"{kind}/RELEASE.txt").decode())

    def test_notice_copy_precedes_site_validation_and_preserves_conflicts(self):
        files = self.contents("docs", {assets.UI_NOTICE: b"ui"})
        (self.base / "index.html").touch()
        link = self.base / "LICENSES"
        link.symlink_to(self.base)
        with self.assertRaises(ValueError):
            assets.write("docs", self.base, files)
        link.unlink()
        self.assertFalse((self.base / "LICENSE").exists())
        assets.write("docs", self.base, files)
        self.assertEqual((self.base / assets.UI_NOTICE).read_bytes(), b"ui")
        with self.assertRaises(ValueError):
            assets.write("docs", self.base, files)
        for name, value in self.common.items():
            self.assertEqual((self.base / name).read_bytes(), value)

    def test_refuse_missing_ambiguous_or_unrelated_content(self):
        kind = assets.SKILLS[0]
        prefix = f"skills/{kind}/"
        legal = {prefix + "SKILL.md": b"skill"}
        for extra in ({"private": b"x"}, {prefix + ".env": b"x"}, {prefix + "LICENSE": b"x"},
                      {prefix + "../other": b"x"}):
            with self.assertRaises(ValueError):
                self.contents(kind, {**legal, **extra})
        with self.assertRaises(ValueError):
            self.contents(kind, legal, link=prefix + "SKILL.md")
        with self.assertRaises(ValueError):
            self.contents(kind, legal, omit=assets.NOTICES[1])
        with self.assertRaises(ValueError):
            self.contents("docs", {})

    def test_refuse_unpinned_input(self):
        with patch.object(assets.subprocess, "check_output") as read:
            with self.assertRaises(ValueError):
                assets.payload("HEAD", "docs")
            read.assert_not_called()
