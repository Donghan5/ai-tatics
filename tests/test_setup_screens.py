"""Tests for the beginner-facing setup screens in English and Korean."""

from __future__ import annotations

import unittest
from dataclasses import replace

from ai_tactics.application.harness_use_cases import HarnessApplyResult
from ai_tactics.cli.interview_text import ENGLISH, KOREAN, KOREAN_QUESTIONS, describe_answer, localize_question
from ai_tactics.cli.interview_ui import (
    confirm_save,
    prompt_setup_language,
    prompt_agent_launch,
    render_handoff_outcome,
    render_orchestration_steps,
    run_interactive_interview,
)
from ai_tactics.domain.handoff import LAUNCHABLE_AGENTS, HandoffOutcome
from ai_tactics.domain.harness import FileDiff
from ai_tactics.domain.interview import build_question_catalog, create_default_session
from ai_tactics.domain.profile import build_default_profile
from tests.test_interview import _python_scan

DIFFS = (
    FileDiff(".tactics/profile.json", "create", '+  "schema_version": 1'),
    FileDiff(".tactics/harness.md", "create", "+- a rule"),
)


def _result(**changes: object) -> HarnessApplyResult:
    profile = build_default_profile(_python_scan())
    base = HarnessApplyResult("/tmp/my-app", "interview", True, False, DIFFS, (), profile, needs_handoff=True)
    return replace(base, **changes)


class SetupScreenTests(unittest.TestCase):
    """Screens stay short, free of JSON, and complete in both languages."""

    def test_korean_covers_every_question_and_choice(self) -> None:
        catalog = build_question_catalog()
        self.assertEqual({q.qid for q in catalog}, set(KOREAN_QUESTIONS))
        for question in catalog:
            self.assertEqual(len(localize_question(question, KOREAN).choice_labels), len(question.choice_labels))

    def test_save_screen_hides_json_even_in_details(self) -> None:
        for text in (ENGLISH, KOREAN):
            shown: list[str] = []
            answers = iter(["", "d", "y"])
            self.assertTrue(confirm_save(_result(), text, lambda _: next(answers), shown.append))
            self.assertNotIn("schema_version", "\n".join(shown))
            self.assertNotIn("a rule", shown[0])
            self.assertIn("a rule", "\n".join(shown))
            self.assertFalse(confirm_save(_result(), text, lambda _: "n", shown.append))

    def test_save_screen_warns_before_replacing_manual_edits(self) -> None:
        shown: list[str] = []
        confirm_save(_result(manual_edits=(".tactics/harness.md",)), ENGLISH, lambda _: "n", shown.append)
        self.assertIn("replaces changes made by hand", shown[0])

    def test_next_steps_match_what_was_created(self) -> None:
        for text in (ENGLISH, KOREAN):
            for command in ("orch handoff", "orch validate", "orch integrate claude"):
                self.assertIn(command, text.handoff_steps)
            self.assertEqual(render_orchestration_steps(_result(), text), "")
            toml = FileDiff("orchestrator.toml", "create", "")
            self.assertIn("orch roster init", render_orchestration_steps(_result(diffs=(*DIFFS, toml)), text))

    def test_launch_requires_an_explicit_choice(self) -> None:
        agents = LAUNCHABLE_AGENTS[:2]
        for answers, expected in (([""], None), (["3"], None), (["y", "0", "2"], agents[1])):
            replies = iter(answers)
            self.assertIs(prompt_agent_launch(agents, KOREAN, lambda _: next(replies), lambda _: None), expected)

    def test_launch_outcomes_give_the_matching_next_step(self) -> None:
        claude, antigravity = LAUNCHABLE_AGENTS[0], LAUNCHABLE_AGENTS[2]
        for text in (ENGLISH, KOREAN):
            self.assertIn("orch integrate claude", render_handoff_outcome(HandoffOutcome.COMPLETED, claude, text))
            self.assertNotIn("integrate", render_handoff_outcome(HandoffOutcome.COMPLETED, antigravity, text))
            self.assertIn("orch handoff", render_handoff_outcome(HandoffOutcome.NOT_WRITTEN, claude, text))
            self.assertIn("--dry-run", render_handoff_outcome(HandoffOutcome.RULES_CHANGED, claude, text))

    def test_language_prompt_accepts_default_number_and_retries(self) -> None:
        for answers, expected in (([""], KOREAN), (["9", "2"], ENGLISH), (["1"], KOREAN)):
            replies = iter(answers)
            self.assertIs(prompt_setup_language("ko", lambda _: next(replies), lambda _: None), expected)

    def test_korean_interview_localizes_questions_errors_and_review(self) -> None:
        scan = _python_scan()
        shown: list[str] = []
        answers = iter(["예약 사이트", "", "", "", "99", "3", ":review", ""])
        session = create_default_session(scan)
        profile = run_interactive_interview(session, scan, lambda _: next(answers), shown.append, text=KOREAN)
        assert profile is not None
        self.assertEqual((profile.context.purpose, profile.philosophy.priority), ("예약 사이트", "reliability"))
        output = "\n".join(shown)
        for expected in ("어떤 프로젝트인가요?", "목록에 있는 번호를 입력하세요.", "고장 나지 않는 것", "(건너뜀)"):
            self.assertIn(expected, output)

    def test_answers_are_described_in_words(self) -> None:
        by_id = {q.qid: q for q in build_question_catalog()}
        self.assertEqual(describe_answer(by_id["perm.push"], False, KOREAN), "아니요")
        self.assertEqual(describe_answer(by_id["code.max_fn"], None, ENGLISH), "no limit")


if __name__ == "__main__":
    unittest.main()
