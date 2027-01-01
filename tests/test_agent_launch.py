"""Tests for opening the user's own agent with the handoff task (fake CLIs only)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ai_tactics.adapters.agent_launcher import TerminalAgentLauncherAdapter
from ai_tactics.adapters.artifact_store import HarnessStoreAdapter
from ai_tactics.adapters.clock import SystemClockAdapter
from ai_tactics.adapters.draft_store import DraftStoreAdapter
from ai_tactics.adapters.preset_store import PresetStoreAdapter
from ai_tactics.adapters.project_scanner import ProjectScannerAdapter
from ai_tactics.adapters.toml_config_store import TomlConfigStoreAdapter
from ai_tactics.application.harness_use_cases import HarnessUseCases
from ai_tactics.domain.errors import ExecutionError
from ai_tactics.domain.handoff import LAUNCHABLE_AGENTS, HandoffOutcome, build_launch_command
from ai_tactics.domain.harness import HARNESS_PATH
from tests.test_harness_cli import _make_git_repo
from tests.test_orchestrator_template import PY_FILES

CLAUDE, _, ANTIGRAVITY = LAUNCHABLE_AGENTS


class AgentLaunchTests(unittest.TestCase):
    """Only trusted, enabled agents open, and the result is judged from the files."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo, self.bin, self.config = self.base / "repo", self.base / "bin", self.base / "config"
        self.bin.mkdir()
        self.config.mkdir()
        _make_git_repo(self.repo, PY_FILES)
        path = mock.patch.dict(os.environ, {"PATH": f"{self.bin}:/usr/bin:/bin"})
        path.start()
        self.addCleanup(path.stop)
        self.use_cases = HarnessUseCases(
            ProjectScannerAdapter(), TomlConfigStoreAdapter(self.config), HarnessStoreAdapter(),
            PresetStoreAdapter(), DraftStoreAdapter(), SystemClockAdapter(), None, TerminalAgentLauncherAdapter(),
        )
        self.use_cases.init_defaults(str(self.repo))

    def _write_fake_agent(self, directory: Path, body: str) -> None:
        script = directory / "claude"
        script.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\np = Path({HARNESS_PATH!r})\n{body}\n")
        script.chmod(0o755)

    def _open_fake_agent(self, body: str) -> HandoffOutcome:
        self._write_fake_agent(self.bin, body)
        return self.use_cases.open_handoff_session(str(self.repo), CLAUDE)

    def test_agent_receives_task_in_repo_and_outcome_is_detected(self) -> None:
        self.assertEqual(self._open_fake_agent("sys.exit(0)"), HandoffOutcome.NOT_WRITTEN)
        check = "assert len(sys.argv) == 2 and 'ai-tactics:policy:begin' in sys.argv[1]\n"
        rewrite = "p.write_text(p.read_text().replace('## Project guide', '## Commands'))"
        self.assertEqual(self._open_fake_agent(check + rewrite + "\nsys.exit(1)"), HandoffOutcome.COMPLETED)
        tamper = "p.write_text(p.read_text().replace('push to Git', 'rest'))"
        self.assertEqual(self._open_fake_agent(tamper), HandoffOutcome.RULES_CHANGED)

    def test_only_installed_enabled_and_external_agents_are_offered(self) -> None:
        list_agents = lambda: self.use_cases.list_launchable_agents(str(self.repo))  # noqa: E731
        self.assertEqual(list_agents(), ())
        self._write_fake_agent(self.repo, "")
        with mock.patch.dict(os.environ, {"PATH": f"{self.repo}:/usr/bin:/bin"}):
            self.assertEqual(list_agents(), ())
        self._write_fake_agent(self.bin, "")
        self.assertEqual(list_agents(), (CLAUDE,))
        (self.config / "providers.toml").write_text(
            'schema_version = 1\n[providers.claude]\nenabled = false\nexecutable = "claude"\n'
        )
        self.assertEqual(list_agents(), ())

    def test_command_shape_and_launch_failure(self) -> None:
        command = build_launch_command(ANTIGRAVITY, "/bin/agy", "# Task")
        self.assertEqual(command[:2], ("/bin/agy", "-i"))
        self.assertTrue(command[2].endswith("# Task"))
        with self.assertRaises(ExecutionError):
            TerminalAgentLauncherAdapter().open_session((str(self.base / "missing"),), str(self.repo))


if __name__ == "__main__":
    unittest.main()
