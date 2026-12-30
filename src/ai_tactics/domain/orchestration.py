"""Pure domain models and handoff parsers for Tactical Multi-Agent Orchestration (SPEC §17)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum

from ai_tactics.domain.errors import ExecutionError

RUN_STATE_SCHEMA_VERSION = 1


class RunStatus(str, Enum):
    PREPARING = "preparing"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    PAUSED = "paused"
    COMMITTED = "committed"
    REJECTED = "rejected"
    FAILED = "failed"


class FindingSeverity(str, Enum):
    HIGH = "high"
    MED = "med"
    NIT = "nit"


class FailureKind(str, Enum):
    CHECK_FAILED = "check_failed"
    SCOPE_VIOLATION = "scope_violation"
    PROVIDER_AUTH = "provider_auth_error"
    PROVIDER_QUOTA = "provider_quota_exhausted"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_MALFORMED = "provider_malformed_output"
    SNAPSHOT_MISMATCH = "snapshot_mismatch"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class FileChange:
    """Single file delta between base commit and candidate tree."""

    status: str  # A, M, D, R
    path: str
    old_path: str | None = None
    mode: str = "100644"
    old_mode: str = "000000"


@dataclass(frozen=True)
class PlanCriterion:
    criterion_id: str
    expected: str
    check: str


@dataclass(frozen=True)
class PlanArtifact:
    steps: tuple[str, ...]
    criteria: tuple[PlanCriterion, ...]
    questions: tuple[str, ...]


@dataclass(frozen=True)
class ReviewFinding:
    finding_id: str
    slot_id: str
    severity: FindingSeverity
    criterion: str | None
    file: str
    line: int | None
    evidence: str
    required_change: str
    verification: str


@dataclass(frozen=True)
class ReviewResult:
    slot_id: str
    session_id: str
    profile: str
    model: str
    verified_isolation: bool
    candidate_tree: str
    input_version: int
    findings: tuple[ReviewFinding, ...]
    valid: bool
    error: str | None = None


@dataclass(frozen=True)
class CheckResult:
    command: tuple[str, ...]
    returncode: int
    passed: bool
    failed_test_id: str | None = None
    output_tail: str = ""


@dataclass(frozen=True)
class RoleAssignment:
    role_id: str
    profile_name: str
    tool: str
    binding: str
    tier: str
    quota: str
    model_id: str


@dataclass(frozen=True)
class RunState:
    """Canonical durable state persisted atomically in run.json."""

    schema_version: int
    run_id: str
    repo_root: str
    base_commit: str
    branch_name: str
    worktree_path: str
    task: str
    status: RunStatus
    phase: str
    attempt: int
    fix_cycles_used: int
    debugger_calls_used: int
    input_version: int
    candidate_tree: str | None
    verified_tree: str | None
    reviewed_tree: str | None
    commit_sha: str | None
    pending_commit_sha: str | None
    assignments: dict[str, RoleAssignment]
    diversity_warnings: tuple[str, ...]
    quota_usage: dict[str, int]
    plan: PlanArtifact | None
    checks: tuple[CheckResult, ...]
    reviews: dict[str, ReviewResult]
    last_failure_key: str | None
    consecutive_failures: int
    accepted_findings: dict[str, str]
    pause_reason: str | None
    rejection_reason: str | None
    created_at: str
    updated_at: str
    configured_formation: str = "double_center_back"
    invoked_providers: tuple[str, ...] = ()
    first_check_passed: bool | None = None
    quota_exhaustion_events: int = 0
    recorded_findings: tuple[ReviewFinding, ...] = ()


def parse_plan_json(raw_text: str) -> PlanArtifact:
    """Strictly parse planner handoff JSON (plan.json)."""
    try:
        data = json.loads(raw_text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Malformed plan JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "plan.json must be a JSON object.")
    steps = data.get("steps")
    raw_criteria = data.get("criteria")
    questions = data.get("questions", [])
    if not isinstance(steps, list) or not all(isinstance(s, str) and s.strip() for s in steps):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "plan.steps must be a list of non-empty strings.")
    if not isinstance(raw_criteria, list):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "plan.criteria must be a list.")
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "plan.questions must be a list of strings.")
    criteria: list[PlanCriterion] = []
    for item in raw_criteria:
        if not isinstance(item, dict):
            raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Each plan criterion must be an object.")
        cid, exp, chk = item.get("id"), item.get("expected"), item.get("check", "")
        if not isinstance(cid, str) or not cid.strip() or not isinstance(exp, str) or not exp.strip():
            raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Plan criterion requires non-empty 'id' and 'expected'.")
        criteria.append(PlanCriterion(cid.strip(), exp.strip(), str(chk)))
    return PlanArtifact(tuple(steps), tuple(criteria), tuple(questions))


def _parse_single_finding(item: object, slot_id: str) -> ReviewFinding:
    if not isinstance(item, dict):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Each review finding must be an object.")
    fid = item.get("id")
    sev_raw = item.get("severity")
    if not isinstance(fid, str) or not fid.strip():
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Finding requires non-empty string 'id'.")
    if not isinstance(sev_raw, str) or sev_raw not in ("high", "med", "nit"):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Invalid finding severity: {sev_raw!r}")
    severity = FindingSeverity(sev_raw)
    criterion = item.get("criterion")
    if criterion is not None and not isinstance(criterion, str):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Finding 'criterion' must be string or null.")
    file_path = item.get("file", "")
    line = item.get("line")
    evidence = item.get("evidence", "")
    req_change = item.get("required_change", "")
    verif = item.get("verification", "")
    if line is not None and (type(line) is not int or line < 1):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Finding 'line' must be positive integer or null.")
    if severity == FindingSeverity.HIGH:
        for name, val in (("file", file_path), ("evidence", evidence), ("required_change", req_change), ("verification", verif)):
            if not isinstance(val, str) or not val.strip():
                raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"High finding '{fid}' missing required '{name}'.")
    return ReviewFinding(
        fid.strip(), slot_id, severity, criterion, str(file_path), line, str(evidence), str(req_change), str(verif)
    )


def parse_review_json(raw_text: str, slot_id: str) -> tuple[ReviewFinding, ...]:
    """Strictly parse reviewer handoff JSON (reviews/<slot>.json) with unique finding IDs."""
    try:
        data = json.loads(raw_text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Malformed review JSON for '{slot_id}': {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Review '{slot_id}' requires 'findings' list.")
    findings = tuple(_parse_single_finding(item, slot_id) for item in data["findings"])
    seen_ids: set[str] = set()
    for f in findings:
        if f.finding_id in seen_ids:
            raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Duplicate finding id '{f.finding_id}' in slot '{slot_id}'.")
        seen_ids.add(f.finding_id)
    return findings


def _normalize_for_json(obj: object) -> object:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, tuple):
        return [_normalize_for_json(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _normalize_for_json(v) for k, v in obj.items()}
    return obj


def serialize_run_state(state: RunState) -> str:
    """Serialize RunState deterministically as UTF-8 JSON."""
    data = _normalize_for_json(asdict(state))
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _deserialize_review(raw: dict[str, object]) -> ReviewResult:
    findings = tuple(
        ReviewFinding(
            str(f["finding_id"]), str(f["slot_id"]), FindingSeverity(str(f["severity"])),
            f.get("criterion") if isinstance(f.get("criterion"), str) else None,
            str(f["file"]), f.get("line") if type(f.get("line")) is int else None,
            str(f["evidence"]), str(f["required_change"]), str(f["verification"]),
        )
        for f in raw.get("findings", [])  # type: ignore[attr-defined]
    )
    return ReviewResult(
        str(raw["slot_id"]), str(raw["session_id"]), str(raw["profile"]), str(raw["model"]),
        bool(raw["verified_isolation"]), str(raw["candidate_tree"]), int(raw["input_version"]),  # type: ignore[arg-type]
        findings, bool(raw["valid"]), raw.get("error") if isinstance(raw.get("error"), str) else None,
    )


def _deserialize_plan_and_checks(raw: dict[str, object]) -> tuple[PlanArtifact | None, tuple[CheckResult, ...]]:
    raw_plan = raw.get("plan")
    plan = (
        PlanArtifact(
            tuple(raw_plan["steps"]),
            tuple(PlanCriterion(**c) for c in raw_plan["criteria"]),
            tuple(raw_plan["questions"]),
        )
        if isinstance(raw_plan, dict)
        else None
    )
    checks = tuple(
        CheckResult(tuple(c["command"]), int(c["returncode"]), bool(c["passed"]), c.get("failed_test_id"), str(c.get("output_tail", "")))
        for c in raw.get("checks", [])  # type: ignore[attr-defined]
    )
    return plan, checks


def _deserialize_obs_fields(raw: dict[str, object]) -> dict[str, object]:
    raw_fcp = raw.get("first_check_passed")
    raw_findings = raw.get("recorded_findings", [])
    findings = tuple(
        ReviewFinding(**f) for f in raw_findings if isinstance(f, dict)  # type: ignore[union-attr]
    ) if isinstance(raw_findings, list) else ()
    raw_inv = raw.get("invoked_providers", [])
    return {
        "configured_formation": str(raw.get("configured_formation", "double_center_back")),
        "invoked_providers": tuple(str(p) for p in raw_inv) if isinstance(raw_inv, list) else (),
        "first_check_passed": raw_fcp if isinstance(raw_fcp, bool) else None,
        "quota_exhaustion_events": int(raw.get("quota_exhaustion_events", 0)),  # type: ignore[arg-type]
        "recorded_findings": findings,
    }


def deserialize_run_state(raw: dict[str, object]) -> RunState:
    """Reconstruct RunState from persisted run.json dictionary."""
    assignments = {k: RoleAssignment(**v) for k, v in raw.get("assignments", {}).items()}  # type: ignore[union-attr]
    plan, checks = _deserialize_plan_and_checks(raw)
    reviews = {k: _deserialize_review(v) for k, v in raw.get("reviews", {}).items()}  # type: ignore[union-attr]
    obs = _deserialize_obs_fields(raw)
    return RunState(
        schema_version=int(raw["schema_version"]),  # type: ignore[arg-type]
        run_id=str(raw["run_id"]), repo_root=str(raw["repo_root"]), base_commit=str(raw["base_commit"]),
        branch_name=str(raw["branch_name"]), worktree_path=str(raw["worktree_path"]), task=str(raw["task"]),
        status=RunStatus(str(raw["status"])), phase=str(raw["phase"]), attempt=int(raw["attempt"]),  # type: ignore[arg-type]
        fix_cycles_used=int(raw["fix_cycles_used"]), debugger_calls_used=int(raw["debugger_calls_used"]),  # type: ignore[arg-type]
        input_version=int(raw["input_version"]),  # type: ignore[arg-type]
        candidate_tree=raw.get("candidate_tree") if isinstance(raw.get("candidate_tree"), str) else None,
        verified_tree=raw.get("verified_tree") if isinstance(raw.get("verified_tree"), str) else None,
        reviewed_tree=raw.get("reviewed_tree") if isinstance(raw.get("reviewed_tree"), str) else None,
        commit_sha=raw.get("commit_sha") if isinstance(raw.get("commit_sha"), str) else None,
        pending_commit_sha=raw.get("pending_commit_sha") if isinstance(raw.get("pending_commit_sha"), str) else None,
        assignments=assignments, diversity_warnings=tuple(raw.get("diversity_warnings", [])),  # type: ignore[arg-type]
        quota_usage={str(k): int(v) for k, v in raw.get("quota_usage", {}).items()},  # type: ignore[union-attr]
        plan=plan, checks=checks, reviews=reviews,
        last_failure_key=raw.get("last_failure_key") if isinstance(raw.get("last_failure_key"), str) else None,
        consecutive_failures=int(raw.get("consecutive_failures", 0)),  # type: ignore[arg-type]
        accepted_findings={str(k): str(v) for k, v in raw.get("accepted_findings", {}).items()},  # type: ignore[union-attr]
        pause_reason=raw.get("pause_reason") if isinstance(raw.get("pause_reason"), str) else None,
        rejection_reason=raw.get("rejection_reason") if isinstance(raw.get("rejection_reason"), str) else None,
        created_at=str(raw["created_at"]), updated_at=str(raw["updated_at"]),
        **obs,  # type: ignore[arg-type]
    )
