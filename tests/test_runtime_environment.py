"""Per-release Ansible runtime environment preparation tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import json
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from scripts import operator_environment


COMMIT_A = "89abcdef0123456789abcdef0123456789abcdef"
COMMIT_B = "0123456789abcdef0123456789abcdef01234567"


class FakeRunner:
    def __init__(self, *, fail_pip: bool = False, python_version: str = "3.14.4"):
        self.fail_pip = fail_pip
        self.python_version = python_version
        self.calls: list[tuple[list[str], dict]] = []
        self.lock = threading.Lock()
        self.active_prepares = 0
        self.max_active_prepares = 0
        self.versions: dict[Path, str] = {}

    def __call__(self, argv, **kwargs):
        argv = [str(value) for value in argv]
        with self.lock:
            self.calls.append((argv, kwargs))
        if len(argv) >= 3 and argv[1:3] == ["-c", operator_environment.PYTHON_IDENTITY_CODE]:
            identity = {
                "version": self.python_version,
                "abi": "cp" + self.python_version.replace(".", ""),
                "implementation": "cpython",
            }
            import json
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(identity), stderr="")
        if "-m" in argv and "venv" in argv:
            destination = Path(argv[-1])
            (destination / "bin").mkdir(parents=True)
            for name in ("python", "ansible-galaxy", "ansible-doc", "ansible-playbook"):
                binary = destination / "bin" / name
                binary.write_text("#!/bin/sh\nexit 0\n")
                binary.chmod(0o755)
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        if "pip" in argv and "install" in argv:
            if self.fail_pip:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="disk full")
            requirement_file = Path(argv[-1])
            match = __import__("re").search(r"ansible-core==([0-9.]+)", requirement_file.read_text())
            self.versions[requirement_file.parents[1] / "venv"] = match.group(1)
        if "pip" in argv and "show" in argv:
            env_root = Path(argv[0]).parent.parent
            version = self.versions.get(env_root, "2.21.3")
            return subprocess.CompletedProcess(argv, 0, stdout=f"Name: ansible-core\nVersion: {version}\n", stderr="")
        if "collection" in argv and "install" in argv:
            self.active_prepares += 1
            self.max_active_prepares = max(self.max_active_prepares, self.active_prepares)
            time.sleep(0.02)
            collection_root = Path(kwargs["env"]["ANSIBLE_COLLECTIONS_PATH"])
            collection = collection_root / "ansible_collections/community/general"
            collection.mkdir(parents=True, exist_ok=True)
            self.active_prepares -= 1
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        if "collection" in argv and "list" in argv:
            path = kwargs["env"]["ANSIBLE_COLLECTIONS_PATH"]
            return subprocess.CompletedProcess(
                argv, 0, stdout=f"# {path}\ncommunity.general 13.0.1\n", stderr=""
            )
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


class RuntimeEnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="solo-vps-runtime-env-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "tools").mkdir()
        (self.source / "ansible").mkdir()
        (self.source / "tools/runtime-requirements.txt").write_text("ansible-core==2.21.3\n")
        (self.source / "ansible/requirements.yml").write_text(
            "---\ncollections:\n  - name: community.general\n    version: \"13.0.1\"\n"
        )
        self.toolchains = self.root / "toolchains"

    def prepare(self, runner: FakeRunner, release: str = COMMIT_A) -> dict:
        return operator_environment.prepare_environment(
            self.source,
            self.toolchains,
            release,
            python_executable="python3",
            runner=runner,
        )

    def test_same_fingerprint_reuses_complete_environment(self) -> None:
        runner = FakeRunner()
        first = self.prepare(runner)
        calls_after_first = len(runner.calls)
        second = self.prepare(runner)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertEqual(first["path"], second["path"])
        self.assertEqual(len(runner.calls), calls_after_first + 4)

    def test_releases_and_dependency_inputs_have_separate_environments(self) -> None:
        runner = FakeRunner()
        first = self.prepare(runner, COMMIT_A)
        second_release = self.prepare(runner, COMMIT_B)
        (self.source / "tools/runtime-requirements.txt").write_text("ansible-core==2.21.2\n")
        third = self.prepare(runner, COMMIT_A)
        self.assertNotEqual(first["path"], second_release["path"])
        self.assertNotEqual(first["fingerprint"], third["fingerprint"])
        self.assertNotEqual(first["path"], third["path"])
        self.assertNotEqual(first["collections"], second_release["collections"])

    def test_python_identity_changes_environment_fingerprint(self) -> None:
        first = self.prepare(FakeRunner(python_version="3.12.3"))
        second = self.prepare(FakeRunner(python_version="3.14.4"))
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])
        self.assertNotEqual(first["venv"], second["venv"])

    def test_failed_candidate_keeps_previous_environment_usable(self) -> None:
        good_runner = FakeRunner()
        previous = self.prepare(good_runner)
        previous_playbook = Path(previous["venv"]) / "bin/ansible-playbook"
        self.assertTrue(previous_playbook.is_file())

        (self.source / "tools/runtime-requirements.txt").write_text("ansible-core==2.21.2\n")
        with self.assertRaises(operator_environment.RuntimeEnvironmentError):
            operator_environment.prepare_environment(
                self.source,
                self.toolchains,
                COMMIT_A,
                python_executable="python3",
                runner=FakeRunner(fail_pip=True),
            )
        failed_fingerprint = operator_environment.fingerprint_for(
            self.source, COMMIT_A, python_executable="python3", runner=FakeRunner()
        )
        failed_path = self.toolchains / "releases" / COMMIT_A / failed_fingerprint
        self.assertFalse(failed_path.exists())
        self.assertTrue(previous_playbook.is_file())
        self.assertTrue(Path(previous["path"]).is_dir())
        self.assertFalse(failed_path.exists())

    def test_concurrent_preparation_for_same_release_serializes_and_reuses(self) -> None:
        runner = FakeRunner()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.prepare(runner), range(2)))
        self.assertEqual(results[0]["path"], results[1]["path"])
        self.assertEqual(sum(not item["reused"] for item in results), 1)
        self.assertEqual(runner.max_active_prepares, 1)

    def test_partial_environment_without_completion_marker_is_refused(self) -> None:
        runner = FakeRunner()
        first = self.prepare(runner)
        marker = Path(first["path"]) / operator_environment.COMPLETE_MARKER
        marker.unlink()
        foreign_file = Path(first["path"]) / "foreign"
        foreign_file.write_text("preserve this file")
        with self.assertRaises(operator_environment.RuntimeEnvironmentError):
            self.prepare(runner)
        self.assertEqual(foreign_file.read_text(), "preserve this file")

    def test_interruption_before_preparation_marker_does_not_claim_fingerprint_path(self) -> None:
        runner = FakeRunner()
        fingerprint = operator_environment.fingerprint_for(
            self.source, COMMIT_A, python_executable="python3", runner=runner
        )
        candidate = self.toolchains / "releases" / COMMIT_A / fingerprint

        def interrupted_marker(path, _marker):
            self.assertFalse(candidate.exists())
            self.assertEqual(path.parent.parent, candidate.parent)
            raise KeyboardInterrupt

        with patch.object(operator_environment, "_atomic_json", side_effect=interrupted_marker):
            with self.assertRaises(KeyboardInterrupt):
                self.prepare(runner)

        self.assertFalse(candidate.exists())
        self.assertEqual(list(candidate.parent.iterdir()), [])
        prepared = self.prepare(runner)
        self.assertEqual(prepared["path"], str(candidate))
        venv_creations = [argv[-1] for argv, _ in runner.calls if argv[1:3] == ["-m", "venv"]]
        self.assertEqual(venv_creations, [str(candidate / "venv")])

    def test_failure_writing_preparation_marker_cleans_owned_staging_directory(self) -> None:
        error = operator_environment.RuntimeEnvironmentError("fixture marker write failed")
        with patch.object(operator_environment, "_atomic_json", side_effect=error):
            with self.assertRaisesRegex(operator_environment.RuntimeEnvironmentError, str(error)):
                self.prepare(FakeRunner())

        release_dir = self.toolchains / "releases" / COMMIT_A
        self.assertEqual(list(release_dir.iterdir()), [])
        self.assertTrue(self.prepare(FakeRunner())["ready"])

    def test_interrupted_owned_candidate_is_removed_and_rebuilt(self) -> None:
        runner = FakeRunner()
        fingerprint = operator_environment.fingerprint_for(
            self.source, COMMIT_A, python_executable="python3", runner=runner
        )
        candidate = self.toolchains / "releases" / COMMIT_A / fingerprint

        def interrupted_runner(argv, **kwargs):
            if argv[1:3] == ["-m", "venv"]:
                self.assertEqual(argv[-1], str(candidate / "venv"))
                raise KeyboardInterrupt
            return runner(argv, **kwargs)

        with self.assertRaises(KeyboardInterrupt):
            self.prepare(interrupted_runner)
        marker = candidate / operator_environment.PREPARING_MARKER
        self.assertEqual(json.loads(marker.read_text())["fingerprint"], fingerprint)
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        prepared = self.prepare(runner)
        self.assertEqual(prepared["path"], str(candidate))
        self.assertTrue((candidate / operator_environment.COMPLETE_MARKER).is_file())

    def test_interruption_while_removing_owned_candidate_leaves_fingerprint_reusable(self) -> None:
        remove_directory = shutil.rmtree

        def interrupted_removal(path, **kwargs):
            marker = next(Path(path).rglob(operator_environment.PREPARING_MARKER), None)
            if marker is not None:
                marker.unlink()
                raise KeyboardInterrupt
            return remove_directory(path, **kwargs)

        with patch.object(shutil, "rmtree", side_effect=interrupted_removal):
            with self.assertRaises(KeyboardInterrupt):
                self.prepare(FakeRunner(fail_pip=True))

        fingerprint = operator_environment.fingerprint_for(
            self.source, COMMIT_A, python_executable="python3", runner=FakeRunner()
        )
        candidate = self.toolchains / "releases" / COMMIT_A / fingerprint
        self.assertFalse(candidate.exists())
        self.assertEqual(self.prepare(FakeRunner())["path"], str(candidate))

    def test_failed_cleanup_sync_preserves_retired_ownership_marker(self) -> None:
        sync_directory = operator_environment._sync_directory
        runner = FakeRunner()

        def interrupted_runner(argv, **kwargs):
            if argv[1:3] == ["-m", "venv"]:
                raise KeyboardInterrupt
            return runner(argv, **kwargs)

        for release, failing_directory in ((COMMIT_A, "retired"), (COMMIT_B, "release")):
            with self.subTest(failing_directory=failing_directory):
                release_dir = self.toolchains / "releases" / release
                fingerprint = operator_environment.fingerprint_for(
                    self.source, release, python_executable="python3", runner=runner
                )
                candidate = release_dir / fingerprint
                with self.assertRaises(KeyboardInterrupt):
                    self.prepare(interrupted_runner, release)

                def fail_cleanup_sync(path):
                    if (
                        failing_directory == "retired" and path.name.startswith(".discard-")
                        or failing_directory == "release" and path == release_dir
                    ):
                        raise OSError("fixture directory sync failed")
                    sync_directory(path)

                with patch.object(operator_environment, "_sync_directory", side_effect=fail_cleanup_sync):
                    with self.assertRaisesRegex(
                        operator_environment.RuntimeEnvironmentError,
                        "cannot remove the owned incomplete per-release runtime",
                    ) as error:
                        self.prepare(runner, release)
                self.assertIsInstance(error.exception.__cause__, OSError)
                self.assertEqual(str(error.exception.__cause__), "fixture directory sync failed")

                possible_candidates = [candidate, *release_dir.glob(f".discard-*/{fingerprint}")]
                markers = [path / operator_environment.PREPARING_MARKER for path in possible_candidates if path.is_dir()]
                self.assertEqual(len(markers), 1)
                self.assertEqual(json.loads(markers[0].read_text())["fingerprint"], fingerprint)
                self.assertEqual(markers[0].stat().st_mode & 0o777, 0o600)
                self.assertEqual(self.prepare(runner, release)["path"], str(candidate))
                self.assertTrue((candidate / operator_environment.COMPLETE_MARKER).is_file())

    def test_wrong_ansible_or_collection_pin_fails_and_cleans_candidate(self) -> None:
        runner = WrongVersionRunner()
        with self.assertRaises(operator_environment.RuntimeEnvironmentError):
            self.prepare(runner)
        release_dir = self.toolchains / "releases" / COMMIT_A
        self.assertFalse(list(release_dir.glob(".candidate-*")))
        self.assertFalse(list(release_dir.glob("*/")))

    def test_legacy_runtime_tools_entrypoint_keeps_three_argument_contract(self) -> None:
        script = (Path(__file__).resolve().parents[1] / "scripts/runtime_tools.sh").read_text()
        self.assertIn('PYTHON_BIN="$1"', script)
        self.assertIn('RUNTIME_VENV="$2"', script)
        self.assertIn('COLLECTIONS_DIR="$3"', script)
        self.assertIn("pinned Ansible runtime already installed", script)


class WrongVersionRunner(FakeRunner):
    def __call__(self, argv, **kwargs):
        result = super().__call__(argv, **kwargs)
        argv = [str(value) for value in argv]
        if "pip" in argv and "show" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="Version: 2.21.2\n", stderr="")
        return result


if __name__ == "__main__":
    unittest.main()
