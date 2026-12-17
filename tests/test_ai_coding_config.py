from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "scripts/validate_ai_coding.py"


class AICodingConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copy(ROOT / "AGENTS.md", self.root)
        shutil.copytree(ROOT / ".codex", self.root / ".codex")
        shutil.copytree(ROOT / ".agents/skills", self.root / ".agents/skills")

    def validate(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATOR), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )

    def set_string(self, relative_path: str, key: str, value: str) -> None:
        path = self.root / relative_path
        config, replaced = re.subn(
            rf"^{key} = .*", f'{key} = "{value}"', path.read_text(), flags=re.MULTILINE
        )
        self.assertEqual(replaced, 1)
        path.write_text(config)

    def test_project_defaults_to_sol_high_and_validates(self) -> None:
        config = tomllib.loads((self.root / ".codex/config.toml").read_text())
        self.assertEqual(config["agents"]["default_subagent_model"], "gpt-6.2-sol")
        self.assertEqual(config["agents"]["default_subagent_reasoning_effort"], "high")
        self.assertEqual(config["review_model"], "gpt-6.2-sol")
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_validator_rejects_wrong_effort_for_both_route_types(self) -> None:
        self.set_string(".codex/agents/architect.toml", "model_reasoning_effort", "high")
        self.set_string(".codex/agents/reviewer.toml", "model_reasoning_effort", "xhigh")
        result = self.validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("architect.toml: expected model_reasoning_effort='xhigh'", result.stderr)
        self.assertIn("reviewer.toml: expected model_reasoning_effort='high'", result.stderr)

    def test_validator_rejects_astra_on_a_non_planning_role(self) -> None:
        self.set_string(".codex/agents/release-guard.toml", "model", "gpt-6.2-astra")
        result = self.validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("release-guard.toml: expected model='gpt-6.2-sol'", result.stderr)
