"""Offline unit tests for Milestone 4 tactical policies: diversity, scope, decisions, escalation."""

from __future__ import annotations

import unittest

from ai_tactics.adapters.check_runner import SubprocessCheckRunnerAdapter
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, TacticsError
from ai_tactics.domain.orchestration import (
    CheckResult,
    FailureKind,
    FileChange,
    FindingSeverity,
    ReviewFinding,
    ReviewResult,
    RunState,
    RunStatus,
    parse_plan_json,
    parse_review_json,
)
from ai_tactics.domain.project_config import parse_orchestrator_config
from ai_tactics.domain.roster import build_single_tool_roster, parse_roster_config
from ai_tactics.domain.tactics_policy import (
    ToolCapability,
    assign_roles,
    evaluate_review_decision,
    should_escalate_to_debugger,
    summarize_review_feedback,
    validate_approval_gate,
    validate_changed_paths,
)


def _sample_orch(diversity: str = "prefer_distinct", extra_slot: bool = False):
    slots = [
        {"id": "correctness", "focus": "requirements"},
        {"id": "reliability", "focus": "recovery"},
    ]
    if extra_slot:
        slots.append({"id": "security", "focus": "auth"})
    return parse_orchestrator_config({
        "schema_version": 3,
        "review": {"diversity": diversity, "slots": slots},
        "setup": {"commands": []},
        "checks": {"commands": [["pytest"]], "timeout_seconds": 60},
        "paths": {"allowed": ["src/**", "tests/**"], "protected": ["Makefile", "orchestrator.toml"], "existing_tests": ["tests/**"]},
        "limits": {"max_fix_cycles": 2, "max_debugger_calls": 1, "repeat_failures": 2, "agent_timeout_seconds": 120},
    })


class OrchestrationPolicyTests(unittest.TestCase):
    """Verify pure tactical orchestration rules from SPEC §17."""

    def test_diversity_require_distinct_fails_on_same_or_unverified_model(self) -> None:
        orch = _sample_orch(diversity="require_distinct")
        roster = build_single_tool_roster("claude")
        same_caps = {
            ("claude", "local-strong"): ToolCapability(True, "claude-4"),
            ("claude", "local-standard"): ToolCapability(True, "claude-4"),
        }
        with self.assertRaises(ConfigValidationError):
            assign_roles(orch, roster, same_caps)

        # prefer_distinct succeeds with explicit warning
        orch_pref = _sample_orch(diversity="prefer_distinct")
        assignments, warnings = assign_roles(orch_pref, roster, same_caps)
        self.assertEqual(set(assignments), {"planner", "implementer", "debugger", "correctness", "reliability"})
        self.assertTrue(any("non-distinct" in w for w in warnings))

    def test_scope_blocks_protected_env_symlink_submodule_and_existing_test_edits(self) -> None:
        orch = _sample_orch()
        changes = (
            FileChange("M", "Makefile"),
            FileChange("A", ".env.local"),
            FileChange("A", "src/link", mode="120000"),
            FileChange("D", "src/old_link", mode="000000", old_mode="120000"),
            FileChange("M", "submod", mode="160000"),
            FileChange("M", "tests/test_old.py"),
            FileChange("A", "tests/test_new.py"),  # New test is allowed!
            FileChange("M", "src/app.py"),  # Allowed!
        )
        violations = validate_changed_paths(changes, orch)
        self.assertEqual(len(violations), 6)
        self.assertFalse(any("test_new.py" in v or "src/app.py" in v for v in violations))

    def test_decision_precedence_and_debugger_escalation_rules(self) -> None:
        orch = _sample_orch()
        high_f = ReviewFinding("R1", "reliability", FindingSeverity.HIGH, "AC1", "src/a.py", 10, "ev", "fix", "test")
        rev_a = ReviewResult("correctness", "s1", "deep", "m1", True, "t1", 1, (), True)
        rev_b = ReviewResult("reliability", "s2", "deep", "m2", True, "t1", 1, (high_f,), True)

        # Independent blocking: B blocks alone -> fix when budget remains, blocked_exceptions when exhausted
        self.assertEqual(evaluate_review_decision(orch, {"correctness": rev_a, "reliability": rev_b}, 0, True, True).action, "fix")
        self.assertEqual(evaluate_review_decision(orch, {"correctness": rev_a, "reliability": rev_b}, 2, True, True).action, "blocked_exceptions")

        # Reused session ID -> paused
        rev_b_reused = ReviewResult("reliability", "s1", "deep", "m2", True, "t1", 1, (), True)
        self.assertEqual(evaluate_review_decision(orch, {"correctness": rev_a, "reliability": rev_b_reused}, 0, True, True).action, "paused")

        # Debugger escalation: 2 consecutive identical check+test IDs -> True; auth/unknown -> False
        esc1, c1 = should_escalate_to_debugger(orch, True, FailureKind.CHECK_FAILED, "pytest::test_x", None, 0, 0, 0)
        self.assertFalse(esc1)
        esc2, c2 = should_escalate_to_debugger(orch, True, FailureKind.CHECK_FAILED, "pytest::test_x", "pytest::test_x", c1, 1, 0)
        self.assertTrue(esc2)
        esc_auth, _ = should_escalate_to_debugger(orch, True, FailureKind.PROVIDER_AUTH, "pytest::test_x", "pytest::test_x", 1, 1, 0)
        self.assertFalse(esc_auth)
        esc_none, _ = should_escalate_to_debugger(orch, True, FailureKind.CHECK_FAILED, None, None, 2, 1, 0)
        self.assertFalse(esc_none)

    def test_handoff_parsers_and_approval_gate_non_bypassable_invariants(self) -> None:
        plan = parse_plan_json('{"steps":["s1"],"criteria":[{"id":"AC1","expected":"ok","check":"t1"}],"questions":[]}')
        self.assertEqual(len(plan.criteria), 1)
        findings = parse_review_json(
            '{"findings":[{"id":"R1","severity":"high","criterion":null,"file":"a.py","line":1,"evidence":"e","required_change":"r","verification":"v"}]}',
            "reliability",
        )
        self.assertEqual(len(findings), 1)
        # Duplicate finding IDs rejected
        with self.assertRaises(ExecutionError):
            parse_review_json(
                '{"findings":[{"id":"R1","severity":"nit","criterion":null,"file":"a.py","line":1,"evidence":"e","required_change":"r","verification":"v"},'
                '{"id":"R1","severity":"nit","criterion":null,"file":"a.py","line":2,"evidence":"e","required_change":"r","verification":"v"}]}',
                "reliability",
            )
        # Feedback strictly capped at <= 12288 bytes even with huge findings
        big_f = ReviewFinding("H1", "reliability", FindingSeverity.HIGH, None, "src/a.py", 1, "e", "x" * 13000, "v")
        fb = summarize_review_feedback({"reliability": ReviewResult("reliability", "s1", "p", "m", True, "t", 1, (big_f,), True)})
        self.assertIn("reliability:H1", fb)
        self.assertLessEqual(len(fb.encode("utf-8")), 12288)

        orch = _sample_orch()
        rev_a = ReviewResult("correctness", "s1", "p", "m", True, "tree1", 1, (), True)
        rev_b = ReviewResult("reliability", "s2", "p", "m", True, "tree1", 1, findings, True)
        state = RunState(
            1, "run-1", "/repo", "base1", "orch/run-1", "/wt", "task", RunStatus.AWAITING_APPROVAL,
            "awaiting_approval", 1, 2, 0, 1, "tree1", "tree1", "tree1", None, None, {}, (), {}, plan,
            (CheckResult(("pytest",), 0, True),), {"correctness": rev_a, "reliability": rev_b},
            None, 0, {}, None, None, "t", "t",
        )
        # Missing exception fails; moved branch fails; reused session fails; valid exception passes
        with self.assertRaises(TacticsError):
            validate_approval_gate(state, orch, {}, "base1")
        with self.assertRaises(TacticsError):
            validate_approval_gate(state, orch, {"reliability:R1": "accepted"}, "other_commit")
        reused = RunState(**{**state.__dict__, "reviews": {"correctness": rev_a, "reliability": ReviewResult("reliability", "s1", "p", "m", True, "tree1", 1, (), True)}})
        with self.assertRaises(TacticsError):
            validate_approval_gate(reused, orch, {}, "base1")
        validate_approval_gate(state, orch, {"reliability:R1": "accepted risk"}, "base1")


if __name__ == "__main__":
    unittest.main()
