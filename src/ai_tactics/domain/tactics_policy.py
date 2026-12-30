"""Pure tactical orchestration policies: assignment, scope, decisions, escalation, approval."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError, ExitCode, TacticsError
from ai_tactics.domain.orchestration import (
    FailureKind,
    FileChange,
    FindingSeverity,
    ReviewFinding,
    ReviewResult,
    RoleAssignment,
    RunState,
    RunStatus,
)
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.roster import RosterConfig

MAX_FEEDBACK_BYTES = 12 * 1024


@dataclass(frozen=True)
class ToolCapability:
    """Verified capability metadata for a configured tool/binding."""

    read_only_verified: bool
    model_id: str | None  # None means unverified model identity


@dataclass(frozen=True)
class DecisionOutcome:
    """Deterministic decision produced by SPEC §17.6 precedence rules."""

    action: str  # "awaiting_approval", "fix", "paused", "blocked_exceptions", "halt"
    reason: str
    missing_slots: tuple[str, ...] = ()
    high_findings: tuple[ReviewFinding, ...] = ()


def _match_glob_segments(path_parts: list[str], pat_parts: list[str]) -> bool:
    if not pat_parts:
        return not path_parts
    if pat_parts[0] == "**":
        if _match_glob_segments(path_parts, pat_parts[1:]):
            return True
        return bool(path_parts) and _match_glob_segments(path_parts[1:], pat_parts)
    if not path_parts:
        return False
    return fnmatch.fnmatchcase(path_parts[0], pat_parts[0]) and _match_glob_segments(path_parts[1:], pat_parts[1:])


def _match_any_glob(path: str, patterns: tuple[str, ...]) -> bool:
    p_parts = [p for p in path.split("/") if p]
    return any(_match_glob_segments(p_parts, [s for s in pat.split("/") if s]) for pat in patterns)


def validate_changed_paths(
    changes: tuple[FileChange, ...],
    orch: OrchestratorConfig,
    approved_existing_tests: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Enforce protected paths, allowed scope, existing-test protection, symlinks, and .env*."""
    violations: list[str] = []
    for ch in changes:
        paths = [ch.path] + ([ch.old_path] if ch.old_path else [])
        if "120000" in (ch.mode, ch.old_mode):
            violations.append(f"Symlink change blocked: {ch.path}")
            continue
        if "160000" in (ch.mode, ch.old_mode):
            violations.append(f"Submodule change blocked: {ch.path}")
            continue
        for p in paths:
            base = p.rsplit("/", 1)[-1]
            if base.startswith(".env"):
                violations.append(f"Environment file change blocked: {p}")
            elif _match_any_glob(p, orch.protected_paths):
                violations.append(f"Protected path modified: {p}")
            elif not _match_any_glob(p, orch.allowed_paths):
                violations.append(f"Change outside allowed paths: {p}")
            elif ch.status != "A" and _match_any_glob(p, orch.existing_tests) and p not in approved_existing_tests:
                violations.append(f"Existing test modified/deleted without pre-approval: {p}")
    return tuple(violations)


def _pick_assignment(
    role_id: str,
    roster: RosterConfig,
    caps: dict[tuple[str, str], ToolCapability],
    require_read_only: bool,
    avoid_models: set[str],
    require_distinct: bool,
) -> RoleAssignment:
    candidates = roster.roles.get(role_id, ())
    eligible: list[tuple[str, str]] = []
    for prof_name in candidates:
        prof = roster.profiles[prof_name]
        cap = caps.get((prof.tool, prof.binding), ToolCapability(False, None))
        if require_read_only and not cap.read_only_verified:
            continue
        model = cap.model_id or "unverified"
        if require_distinct and (cap.model_id is None or model in avoid_models):
            continue
        eligible.append((prof_name, model))
    if not eligible:
        raise ConfigValidationError(f"Cannot satisfy role '{role_id}' with verified roster candidates.")
    # Prefer a distinct verified model if available; tie-break by configured candidate order.
    for prof_name, model in eligible:
        if model != "unverified" and model not in avoid_models:
            p = roster.profiles[prof_name]
            return RoleAssignment(role_id, prof_name, p.tool, p.binding, p.tier, p.quota, model)
    prof_name, model = eligible[0]
    p = roster.profiles[prof_name]
    return RoleAssignment(role_id, prof_name, p.tool, p.binding, p.tier, p.quota, model)


def assign_roles(
    orch: OrchestratorConfig,
    roster: RosterConfig,
    caps: dict[tuple[str, str], ToolCapability],
) -> tuple[dict[str, RoleAssignment], tuple[str, ...]]:
    """Deterministically assign all required roles honoring diversity policies and capabilities."""
    assignments: dict[str, RoleAssignment] = {}
    warnings: list[str] = []
    assignments["planner"] = _pick_assignment("planner", roster, caps, True, set(), False)
    assignments["implementer"] = _pick_assignment("implementer", roster, caps, False, set(), False)
    if roster.roles.get("debugger"):
        assignments["debugger"] = _pick_assignment("debugger", roster, caps, False, set(), False)
    used_review_models: set[str] = set()
    req_distinct = orch.diversity == "require_distinct"
    for slot in orch.review_slots:
        assigned = _pick_assignment(slot.slot_id, roster, caps, True, used_review_models, req_distinct)
        if orch.diversity == "prefer_distinct" and (
            assigned.model_id == "unverified" or assigned.model_id in used_review_models
        ):
            warnings.append(
                f"Reviewer '{slot.slot_id}' uses non-distinct or unverified model '{assigned.model_id}' "
                "(separate session enforced)."
            )
        if assigned.model_id != "unverified":
            used_review_models.add(assigned.model_id)
        assignments[slot.slot_id] = assigned
    return assignments, tuple(warnings)


def should_escalate_to_debugger(
    orch: OrchestratorConfig,
    has_debugger: bool,
    failure_kind: FailureKind,
    failure_key: str | None,
    last_failure_key: str | None,
    consecutive_failures: int,
    fix_cycles_used: int,
    debugger_calls_used: int,
) -> tuple[bool, int]:
    """Return (escalate_now, updated_consecutive_count) per SPEC §17.8."""
    if failure_kind != FailureKind.CHECK_FAILED or not failure_key:
        return False, 0
    new_count = consecutive_failures + 1 if failure_key == last_failure_key else 1
    can_escalate = (
        has_debugger
        and new_count >= orch.repeat_failures
        and fix_cycles_used < orch.max_fix_cycles
        and debugger_calls_used < orch.max_debugger_calls
    )
    return can_escalate, new_count


def _has_reused_session(reviews: dict[str, ReviewResult]) -> bool:
    seen: set[str] = set()
    for res in reviews.values():
        if res.valid:
            if not res.session_id or res.session_id in seen:
                return True
            seen.add(res.session_id)
    return False


def evaluate_review_decision(
    orch: OrchestratorConfig,
    reviews: dict[str, ReviewResult],
    fix_cycles_used: int,
    snapshot_matches: bool,
    checks_passed: bool,
) -> DecisionOutcome:
    """Apply SPEC §17.6 6-priority decision table deterministically."""
    if not snapshot_matches:
        return DecisionOutcome("halt", "Snapshot tree mismatch detected.")
    if not checks_passed:
        return DecisionOutcome("fix", "Automated checks failed.")
    slot_ids = tuple(s.slot_id for s in orch.review_slots)
    missing = tuple(
        sid
        for sid in slot_ids
        if sid not in reviews or not reviews[sid].valid or not reviews[sid].verified_isolation
    )
    if missing or _has_reused_session(reviews):
        return DecisionOutcome("paused", "Missing, invalid, or non-isolated review slot(s).", missing_slots=missing)
    highs = tuple(
        f
        for sid in slot_ids
        for f in reviews[sid].findings
        if f.severity == FindingSeverity.HIGH
    )
    if highs:
        if fix_cycles_used < orch.max_fix_cycles:
            return DecisionOutcome("fix", f"{len(highs)} high finding(s) require fixes.", high_findings=highs)
        return DecisionOutcome(
            "blocked_exceptions",
            f"{len(highs)} unresolved high finding(s) after fix budget exhausted.",
            high_findings=highs,
        )
    return DecisionOutcome("awaiting_approval", "All configured reviews valid with zero high findings.")


def summarize_review_feedback(reviews: dict[str, ReviewResult], max_bytes: int = MAX_FEEDBACK_BYTES) -> str:
    """Combine all reviewers' findings strictly <= 12 KiB, reserving space for every high ID first."""
    header = "Review findings to fix in this cycle:\n"
    high_lines: list[str] = []
    detail_lines: list[str] = []
    seen_remediation: set[tuple[str, int | None, str]] = set()
    for slot_id in sorted(reviews):
        for f in reviews[slot_id].findings:
            loc = f"{f.file}:{f.line}" if f.line else f.file
            tag = f"[{f.severity.value.upper()} {slot_id}:{f.finding_id}]"
            key = (f.file, f.line, f.required_change.strip().lower())
            if f.severity == FindingSeverity.HIGH:
                high_lines.append(f"- {tag} {loc}")
            if key in seen_remediation:
                continue
            seen_remediation.add(key)
            detail_lines.append(f"- {tag} {loc} — {f.required_change} (verify: {f.verification})")
    out = header
    for line in high_lines:
        cand = out + line + "\n"
        if len(cand.encode("utf-8")) <= max_bytes:
            out = cand
    for line in detail_lines:
        cand = out + line + "\n"
        if len(cand.encode("utf-8")) <= max_bytes:
            out = cand
    return out


def validate_approval_gate(
    state: RunState,
    orch: OrchestratorConfig,
    accepted_findings: dict[str, str],
    current_branch_ref: str | None,
) -> None:
    """Enforce non-bypassable approval invariants before committing to orch/<id>."""
    if state.status != RunStatus.AWAITING_APPROVAL:
        raise TacticsError("INVALID_RUN_STATE", f"Run '{state.run_id}' is in status '{state.status.value}' and cannot be approved.", ExitCode.INPUT_ERROR)
    if not state.candidate_tree or state.candidate_tree != state.verified_tree or state.verified_tree != state.reviewed_tree:
        raise TacticsError("SNAPSHOT_MISMATCH", "Candidate, verified, and reviewed Git trees do not match.", ExitCode.EXECUTION_FAILURE)
    if not state.checks or not all(c.passed for c in state.checks):
        raise TacticsError("CHECKS_NOT_PASSED", "Cannot approve a run with failing or missing checks.", ExitCode.EXECUTION_FAILURE)
    if current_branch_ref != state.base_commit:
        raise TacticsError("BRANCH_MOVED", f"Expected branch '{state.branch_name}' at {state.base_commit}, found {current_branch_ref}.", ExitCode.EXECUTION_FAILURE)
    if _has_reused_session(state.reviews):
        raise TacticsError("REUSED_REVIEW_SESSION", "Reviewers reused a session ID; independent review failed.", ExitCode.INPUT_ERROR)
    required_high_keys: set[str] = set()
    for slot in orch.review_slots:
        res = state.reviews.get(slot.slot_id)
        if res is None or not res.valid or not res.verified_isolation or res.candidate_tree != state.verified_tree or res.input_version != state.input_version:
            raise TacticsError("MISSING_REVIEW", f"Review slot '{slot.slot_id}' is missing, stale, or invalid; cannot waive.", ExitCode.INPUT_ERROR)
        for f in res.findings:
            if f.severity == FindingSeverity.HIGH:
                required_high_keys.add(f"{slot.slot_id}:{f.finding_id}")
    if required_high_keys and state.fix_cycles_used < orch.max_fix_cycles:
        raise TacticsError("FIX_BUDGET_REMAINING", "Unresolved high findings cannot be waived while fix cycles remain.", ExitCode.APPROVAL_REQUIRED)
    unknown_keys = set(accepted_findings) - required_high_keys
    if unknown_keys:
        raise ConfigValidationError(f"Unknown --accept-finding key(s): {sorted(unknown_keys)}")
    for key in sorted(required_high_keys):
        if not accepted_findings.get(key, "").strip():
            raise TacticsError("UNRESOLVED_HIGH_FINDING", f"Unresolved high finding '{key}' requires --accept-finding {key}=<reason>.", ExitCode.APPROVAL_REQUIRED)
