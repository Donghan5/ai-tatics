"""Tests for the single-file harness, agent handoff, and migration from the five-file layout."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.harness import HARNESS_PATH, LEGACY_HARNESS_PATHS, render_offline_harness
from ai_tactics.domain.interview import build_question_catalog, parse_question_answer
from ai_tactics.domain.manifest import compute_sha256
from ai_tactics.domain.preset import extract_preset_from_profile, preset_to_dict
from ai_tactics.domain.profile import ContextConfig, build_default_profile, parse_profile, profile_to_dict
from tests.test_harness_cli import _make_git_repo, _run_orch
from tests.test_orchestrator_template import PY_FILES, _scan_files

GUIDE_HEADING = "## Project guide"


class HarnessContentTests(unittest.TestCase):
    """Rules are instructions, and user knowledge reaches the document."""

    def test_rules_are_actionable_and_include_user_context(self) -> None:
        scan = _scan_files(PY_FILES)
        context = ContextConfig("A shop", "Edits too much", "Payments", "Checkout works")
        profile = replace(build_default_profile(scan), context=context)
        artifacts = render_offline_harness(profile, scan)
        self.assertEqual([a.path for a in artifacts], [HARNESS_PATH])
        text = artifacts[0].content or ""
        for expected in ("A shop", "Edits too much", "Payments", "Checkout works", "run `pytest`", "install dependencies"):
            self.assertIn(expected, text)
        for noise in ("`true`", "`false`", "unconstrained", "center_back", "unlimited"):
            self.assertNotIn(noise, text)

    def test_numeric_limits_and_allowed_actions_are_rendered(self) -> None:
        scan = _scan_files(PY_FILES)
        raw = profile_to_dict(build_default_profile(scan))
        raw["coding"]["max_function_lines"] = 60
        raw["permissions"]["git_push"] = True
        text = render_offline_harness(parse_profile(raw), scan)[0].content or ""
        self.assertIn("at most 60 lines per function", text)
        self.assertIn("You may do these when the task needs it: push to Git.", text)

    def test_context_is_optional_bounded_and_never_portable(self) -> None:
        profile = build_default_profile(_scan_files(PY_FILES))
        raw = profile_to_dict(profile)
        del raw["context"]
        self.assertEqual(parse_profile(raw), profile)
        for bad in ({"purpose": "x" * 2001}, {"purpose": 1}, {"other": "x"}):
            with self.assertRaises(ConfigValidationError):
                parse_profile({**raw, "context": bad})
        secret = replace(profile, context=ContextConfig(purpose="Client project"))
        self.assertNotIn("Client project", json.dumps(preset_to_dict(extract_preset_from_profile(secret, "mine"))))


class PlainInterviewTests(unittest.TestCase):
    """Default questions need no knowledge of AI Tactics vocabulary."""

    def test_default_questions_avoid_jargon_and_label_every_choice(self) -> None:
        for question in build_question_catalog():
            if question.choices:
                self.assertEqual(len(question.choices), len(question.choice_labels), question.qid)
            if question.advanced:
                continue
            shown = " ".join((question.prompt, *question.choice_labels)).lower()
            for jargon in ("formation", "center back", "goalkeeper", "escalation", "harness", "orchestration"):
                self.assertNotIn(jargon, shown)

    def test_text_answers_are_cleaned_and_checked_immediately(self) -> None:
        question = build_question_catalog()[0]
        self.assertEqual(parse_question_answer(question, "결제 `api`", ""), "결제 'api'")
        self.assertEqual(parse_question_answer(question, "none", "old"), "")
        with self.assertRaises(ConfigValidationError):
            parse_question_answer(question, "see /home/alice/app", "")


class HandoffCliTests(unittest.TestCase):
    """An agent can complete the guide without losing its work or changing the rules."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "repo"
        self.harness = self.repo / HARNESS_PATH
        _make_git_repo(self.repo, PY_FILES)

    def _orch(self, *args: str) -> tuple[int, dict[str, object]]:
        result = _run_orch([*args, "--json"], self.repo, self.base)
        return result.returncode, json.loads(result.stdout)

    def _write_agent_guide(self) -> None:
        rules = self.harness.read_text(encoding="utf-8").split(GUIDE_HEADING)[0]
        self.harness.write_text(rules + "## Commands\n\n- written by agent\n", encoding="utf-8")

    def _set_function_limit(self, limit: int) -> None:
        path = self.repo / ".tactics/profile.json"
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile["coding"]["max_function_lines"] = limit
        path.write_text(json.dumps(profile), encoding="utf-8")

    def test_handoff_requires_init_and_describes_the_task(self) -> None:
        self.assertEqual(self._orch("handoff")[0], 2)
        self.assertTrue(self._orch("init", "--defaults", "--offline")[1]["data"]["needs_handoff"])
        code, payload = self._orch("handoff")
        self.assertEqual(code, 0)
        for expected in (HARNESS_PATH, "ai-tactics:policy:begin", "orch validate", "not answered"):
            self.assertIn(expected, payload["data"]["prompt"])

    def test_agent_guide_survives_repeated_rule_updates(self) -> None:
        self._orch("init", "--defaults", "--offline")
        self._write_agent_guide()
        self.assertEqual(self._orch("validate")[1]["data"]["warnings"], [])
        for limit in (50, 70):
            self._set_function_limit(limit)
            code, payload = self._orch("regenerate", "--offline")
            self.assertEqual(code, 0)
            self.assertFalse(payload["data"]["needs_handoff"])
            text = self.harness.read_text(encoding="utf-8")
            self.assertIn("- written by agent", text)
            self.assertIn(f"at most {limit} lines per function", text)
        self.assertEqual(self._orch("init", "--with-orchestration")[0], 0)
        self.assertIn("- written by agent", self.harness.read_text(encoding="utf-8"))

    def test_changed_or_removed_rules_block_is_a_conflict(self) -> None:
        self._orch("init", "--defaults", "--offline")
        original = self.harness.read_text(encoding="utf-8")
        for tampered in (original.replace("push to Git", "rest"), original.replace("<!-- ai-tactics:policy:end -->", "")):
            self.harness.write_text(tampered, encoding="utf-8")
            self.assertEqual(self._orch("validate")[1]["data"]["manual_edits"], [HARNESS_PATH])
            self.assertEqual(self._orch("regenerate", "--offline")[0], 3)
            self.assertEqual(self.harness.read_text(encoding="utf-8"), tampered)

    def test_provider_generation_refuses_to_replace_agent_guide(self) -> None:
        self._orch("init", "--defaults", "--offline")
        self._write_agent_guide()
        code, payload = self._orch("regenerate", "--provider", "any")
        self.assertEqual((code, payload["error"]["code"]), (3, "MANUAL_EDIT_CONFLICT"))

    def _install_legacy_layout(self) -> None:
        self._orch("init", "--defaults", "--offline")
        self.harness.unlink()
        path = self.repo / ".tactics/manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["artifacts"] = []
        for legacy in sorted(LEGACY_HARNESS_PATHS):
            (self.repo / legacy).write_text("old\n", encoding="utf-8")
            manifest["artifacts"].append({"path": legacy, "sha256": compute_sha256("old\n"), "ownership": "generated"})
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_legacy_files_are_retired_unless_edited(self) -> None:
        self._install_legacy_layout()
        self.assertIn("five-file", self._orch("validate")[1]["data"]["warnings"][0])
        edited = self.repo / ".tactics/testing.md"
        edited.write_text("mine\n", encoding="utf-8")
        self.assertEqual(self._orch("regenerate", "--offline")[0], 3)
        self.assertEqual(edited.read_text(encoding="utf-8"), "mine\n")
        edited.write_text("old\n", encoding="utf-8")
        self.assertEqual(self._orch("regenerate", "--offline")[0], 0)
        self.assertTrue(self.harness.is_file())
        self.assertFalse(any((self.repo / legacy).exists() for legacy in LEGACY_HARNESS_PATHS))


if __name__ == "__main__":
    unittest.main()
