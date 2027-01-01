"""Offline tests for the deterministic Python interview engine and terminal UI."""

from __future__ import annotations

import unittest

from dataclasses import replace

from ai_tactics.cli.interview_ui import run_interactive_interview
from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.interview import InterviewSession, create_default_session, parse_question_answer
from ai_tactics.domain.profile import build_default_profile
from ai_tactics.domain.scan import Confidence, DetectedFact, ProjectScanReport, VcsInfo


def _python_scan() -> ProjectScanReport:
    return ProjectScanReport(
        working_dir="/tmp/my-app",
        vcs=VcsInfo(True, "/tmp/my-app", "main", False, "main", None),
        languages=(DetectedFact("language", "python", Confidence.HIGH, ("app.py",)),),
        build_systems=(),
        package_managers=(),
        test_frameworks=(),
        test_commands=(),
        architecture_indicators=(),
        existing_instructions=(),
        existing_configs=(),
        uncertainties=(),
    )


class InterviewEngineTests(unittest.TestCase):
    """Verify conditional questions, navigation, draft resume, and section updates."""

    def test_conditional_questions_appear_dynamically(self) -> None:
        session = create_default_session(_python_scan())
        initial_ids = [q.qid for q in session.visible_questions()]
        self.assertNotIn("wf.formation", initial_ids)
        self.assertNotIn("phil.custom", initial_ids)

        wf_q = next(q for q in session.visible_questions() if q.qid == "wf.orch")
        session.set_answer(wf_q, True)
        updated_ids = [q.qid for q in session.visible_questions()]
        self.assertIn("wf.formation", updated_ids)
        self.assertNotIn("wf.fix", updated_ids)

    def test_interactive_navigation_back_skip_edit_and_confirm(self) -> None:
        scan = _python_scan()
        session = create_default_session(scan)
        # Answer priority=code_quality, go :back, change to maintainability, jump :review,
        # edit coding section (set max_function_lines=60, skip optional params, defaults), then confirm.
        inputs = iter([
            "A shop",
            ":skip",
            "Payments",
            "",
            "code_quality",
            ":back",
            "maintainability",
            ":review",
            "edit coding",
            "recommended",
            "edit 99",
            "edit 1",
            "Uses `make run`",
            "confirm",
        ])
        profile = run_interactive_interview(session, scan, input_fn=lambda _: next(inputs), output_fn=lambda _: None)
        self.assertIsNotNone(profile)
        assert profile is not None
        self.assertEqual(profile.philosophy.priority, "maintainability")
        self.assertEqual(profile.coding.testing_requirement, "recommended")
        self.assertEqual(profile.context.purpose, "Uses 'make run'")
        self.assertEqual(profile.context.sensitive_areas, "Payments")

    def test_cancellation_saves_draft_and_resumes_cleanly(self) -> None:
        scan = _python_scan()
        session = create_default_session(scan)
        saved_drafts: list[dict[str, object]] = []
        inputs = iter(["A shop", "", "", "", "reliability", "required", ":quit"])
        result = run_interactive_interview(
            session,
            scan,
            input_fn=lambda _: next(inputs),
            output_fn=lambda _: None,
            on_save_draft=saved_drafts.append,
        )
        self.assertIsNone(result)
        self.assertEqual(len(saved_drafts), 1)

        resumed = InterviewSession.from_draft_dict(build_default_profile(scan), saved_drafts[0])
        self.assertEqual(resumed.answers["philosophy"]["priority"], "reliability")
        self.assertEqual(resumed.answers["context"]["purpose"], "A shop")
        self.assertEqual(resumed.index, 6)

    def test_partial_section_update_preserves_detected_clean_architecture(self) -> None:
        scan = replace(
            _python_scan(),
            architecture_indicators=(DetectedFact("architecture", "clean", Confidence.HIGH, ("domain/",)),),
        )
        base = build_default_profile(scan)
        self.assertTrue(base.project.preserve_existing_architecture)
        session = InterviewSession(base, section_filter="coding")
        qids = [q.qid for q in session.visible_questions()]
        self.assertTrue(all(q.startswith("code.") for q in qids))
        inputs = iter(["required", "--12", "80", "4", "required", "confirm"])
        updated = run_interactive_interview(session, scan, input_fn=lambda _: next(inputs), output_fn=lambda _: None)
        assert updated is not None
        self.assertEqual(updated.coding.max_function_lines, 80)
        self.assertTrue(updated.project.preserve_existing_architecture)
        self.assertEqual(updated.philosophy, base.philosophy)
        self.assertEqual(updated.architecture, base.architecture)
        int_q = next(q for q in session.visible_questions() if q.qid == "code.max_fn")
        with self.assertRaises(ConfigValidationError):
            parse_question_answer(int_q, "--12", None)


if __name__ == "__main__":
    unittest.main()
