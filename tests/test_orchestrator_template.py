"""Tests for `orch init --with-orchestration` and starter orchestrator.toml derivation."""

from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path

from ai_tactics.adapters.project_scanner import ProjectScannerAdapter
from ai_tactics.cli.interview_ui import prompt_check_command
from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.orchestrator_template import (
    OrchestrationSetup,
    build_orchestrator_draft,
    has_reliable_checks,
    parse_check_command,
    render_orchestrator_toml,
)
from ai_tactics.domain.profile import ProjectProfile, build_default_profile
from ai_tactics.domain.project_config import parse_orchestrator_config
from ai_tactics.domain.scan import ProjectScanReport
from tests.test_harness_cli import _make_git_repo, _run_orch

PY_FILES = {
    "pyproject.toml": "[tool.pytest.ini_options]\n",
    "src/app/main.py": "x = 1\n",
    "tests/test_main.py": "",
}
WITH_ORCH = ["init", "--defaults", "--offline", "--with-orchestration", "--json"]


def _scan_files(files: dict[str, str]) -> ProjectScanReport:
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        _make_git_repo(repo, files)
        return ProjectScannerAdapter().scan_directory(str(repo))


def _with_workflow(profile: ProjectProfile, **changes: object) -> ProjectProfile:
    return replace(profile, workflow=replace(profile.workflow, **changes))


class OrchestratorDraftTests(unittest.TestCase):
    """Pure derivation and rendering rules."""

    def test_rendered_toml_round_trips_for_each_reviewer_count(self) -> None:
        scan = _scan_files(PY_FILES)
        setup = OrchestrationSetup((("sh", "-c", 'echo "a\\b"'), ("make", "test")))
        for count in (0, 1, 2, 3):
            profile = _with_workflow(build_default_profile(scan), independent_reviewers=count, max_fix_cycles=count)
            draft = build_orchestrator_draft(profile, scan, setup)
            parsed = parse_orchestrator_config(tomllib.loads(render_orchestrator_toml(draft.config)))
            self.assertEqual(parsed, draft.config)
            self.assertEqual(len(parsed.review_slots), count)
            self.assertEqual(any("reviewer_3" in note for note in draft.notes), count == 3)

    def test_paths_follow_scanned_sources_and_protect_manifests(self) -> None:
        scan = _scan_files({"go.mod": "module ex\n", "main.go": "", "internal/a/a.go": "", ".github/x.py": ""})
        config = build_orchestrator_draft(build_default_profile(scan), scan, OrchestrationSetup()).config
        self.assertEqual(config.allowed_paths, ("*.go", "internal/**", "tests/**"))
        for path in ("orchestrator.toml", ".tactics/**", "go.mod", "go.sum"):
            self.assertIn(path, config.protected_paths)
        self.assertIn("**/*_test.go", config.existing_tests)
        self.assertEqual(config.check_commands, (("go", "test", "./..."),))

    def test_make_test_wins_and_debugger_follows_profile(self) -> None:
        scan = _scan_files({**PY_FILES, "Makefile": "test:\n\tpytest\n"})
        profile = _with_workflow(build_default_profile(scan), debugger_escalation=False)
        config = build_orchestrator_draft(profile, scan, OrchestrationSetup()).config
        self.assertEqual(config.check_commands, (("make", "test"),))
        self.assertEqual(config.max_debugger_calls, 0)

    def test_uncertain_facts_become_notes(self) -> None:
        scan = _scan_files({"pyproject.toml": "", "tests/test_a.py": ""})
        self.assertFalse(has_reliable_checks(scan))
        notes = build_orchestrator_draft(build_default_profile(scan), scan, OrchestrationSetup()).notes
        self.assertTrue(any("medium confidence" in note for note in notes))
        empty = _scan_files({"README.md": ""})
        draft = build_orchestrator_draft(build_default_profile(empty), empty, OrchestrationSetup((("true",),)))
        self.assertEqual(draft.config.allowed_paths, ("src/**", "tests/**"))
        self.assertTrue(any("placeholders" in note for note in draft.notes))

    def test_check_command_rejects_shell_syntax(self) -> None:
        self.assertEqual(parse_check_command("pytest -k 'a b'"), ("pytest", "-k", "a b"))
        for bad in ("", "a && b", "cd x; make", "CI=1 pytest", "a | b", "echo 'x", "a\nb"):
            with self.subTest(bad=bad), self.assertRaises(ConfigValidationError):
                parse_check_command(bad)

    def test_prompt_retries_and_accepts_suggestion(self) -> None:
        answers = iter(["", "a && b", "make check"])
        result = prompt_check_command((), lambda _: next(answers), lambda _: None)
        self.assertEqual(result, (("make", "check"),))
        self.assertEqual(prompt_check_command(("pytest -q",), lambda _: "", lambda _: None), (("pytest", "-q"),))


class WithOrchestrationCliTests(unittest.TestCase):
    """End-to-end behavior of the init flag."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "repo"
        self.toml = self.repo / "orchestrator.toml"

    def _orch(self, *args: str) -> tuple[int, dict[str, object]]:
        result = _run_orch(list(args), self.repo, self.base)
        return result.returncode, json.loads(result.stdout)

    def test_creates_valid_policy_and_dry_run_writes_nothing(self) -> None:
        _make_git_repo(self.repo, PY_FILES)
        code, payload = self._orch(*WITH_ORCH, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("orchestrator.toml", payload["data"]["diffs"])
        self.assertFalse(self.toml.exists() or (self.repo / ".tactics").exists())

        self.assertEqual(self._orch(*WITH_ORCH)[0], 0)
        self.assertEqual(tomllib.loads(self.toml.read_text())["checks"]["commands"], [["pytest"]])
        profile = json.loads((self.repo / ".tactics/profile.json").read_text())
        self.assertTrue(profile["workflow"]["orchestration_enabled"])
        self.assertNotIn("orchestrator.toml", (self.repo / ".tactics/manifest.json").read_text())
        self.assertEqual(self._orch("validate", "--json")[0], 0)

    def test_existing_file_is_never_overwritten(self) -> None:
        _make_git_repo(self.repo, PY_FILES)
        self._orch(*WITH_ORCH)
        custom = self.toml.read_text() + "# mine\n"
        self.toml.write_text(custom)
        code, payload = self._orch(*WITH_ORCH, "--force", "--check", "make other")
        self.assertEqual(code, 0)
        self.assertEqual(self.toml.read_text(), custom)
        self.assertIn("Kept existing", payload["data"]["notes"][0])

    def test_initialized_project_keeps_profile_answers(self) -> None:
        _make_git_repo(self.repo, PY_FILES)
        self._orch("init", "--defaults", "--offline", "--json")
        path = self.repo / ".tactics/profile.json"
        profile = json.loads(path.read_text())
        profile["workflow"]["max_fix_cycles"] = 4
        path.write_text(json.dumps(profile))
        self.assertEqual(self._orch("init", "--with-orchestration", "--json")[0], 0)
        self.assertEqual(json.loads(path.read_text())["workflow"]["max_fix_cycles"], 4)
        self.assertEqual(tomllib.loads(self.toml.read_text())["limits"]["max_fix_cycles"], 4)

    def test_missing_check_and_orphan_flag_fail_without_writes(self) -> None:
        _make_git_repo(self.repo, {"main.c": ""})
        self.assertEqual(self._orch(*WITH_ORCH)[0], 2)
        self.assertEqual(self._orch("init", "--defaults", "--check", "true", "--json")[0], 2)
        self.assertFalse((self.repo / ".tactics").exists())
        self.assertEqual(self._orch(*WITH_ORCH, "--check", "make a", "--check", "make b")[0], 0)
        self.assertEqual(tomllib.loads(self.toml.read_text())["checks"]["commands"], [["make", "a"], ["make", "b"]])


if __name__ == "__main__":
    unittest.main()
