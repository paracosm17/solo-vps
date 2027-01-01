from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.create_app import ROOT, create_app


class AppStarterTests(unittest.TestCase):
    def test_generated_application_runs_its_complete_portable_suite(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory) / "app")
            self.assertIn("APP_DIR: .", (app / ".github/workflows/app.yml").read_text())
            self.assertFalse((app / ".git").exists())
            self.assertFalse((app / "config").exists())
            for path in ("LICENSE", "LICENSES/Apache-2.0.txt", "LICENSES/Solo-VPS-grant.md"):
                self.assertEqual((app / path).read_bytes(), (ROOT / path).read_bytes())
                self.assertIn(f"COPY --chmod=0444 {path} /app/{path}", (app / "Dockerfile").read_text())
                self.assertIn(f"]({path})", (app / "README.md").read_text())
            build = (app / "Dockerfile").read_text()
            search_mode = build.index("RUN chmod 0755 /app/LICENSES")
            self.assertLess(build.index("COPY --chmod=0444 LICENSES/Apache-2.0.txt"), search_mode)
            self.assertLess(build.index("COPY --chmod=0444 LICENSES/Solo-VPS-grant.md"), search_mode)
            self.assertLess(search_mode, build.index("USER 65532:65532"))
            result = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"],
                cwd=app, capture_output=True, text=True, timeout=60, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_existing_application_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "app"
            app.mkdir()
            (app / "app.py").write_text("user code")
            with self.assertRaises(ValueError):
                create_app(app)
            self.assertEqual((app / "app.py").read_text(), "user code")

    def test_checkout_destination_is_rejected_before_writing(self):
        with self.assertRaises(ValueError):
            create_app(ROOT / "generated-app-must-not-exist")
        self.assertFalse((ROOT / "generated-app-must-not-exist").exists())
