"""Pure observability models, finding fingerprinting, and tactical report aggregation (SPEC §19)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from ai_tactics.domain.orchestration import ReviewFinding, RunState

HISTORY_SCHEMA_VERSION = 1
VALID_TERMINAL_STATUSES = frozenset({"committed", "rejected", "failed"})
VALID_JUDGEMENTS = frozenset({"valid", "false_positive"})


@dataclass(frozen=True)
class FindingOutcome:
    """Single review finding recorded in local history for effectiveness analysis."""

    slot_id: str
    finding_id: str
    severity: str
    file: str
    line: int | None
    fingerprint: str
    judgement: str | None = None  # "valid", "false_positive", or None (unjudged)


@dataclass(frozen=True)
class FindingJudgementEvent:
    """Human-confirmed finding judgement appended to history.jsonl."""

    schema_version: int
    run_id: str
    slot_id: str
    finding_id: str
    judgement: str  # "valid" or "false_positive"
    recorded_at: str


@dataclass(frozen=True)
class HistoryEntry:
    """Single append-only run record stored in ~/.local/state/orch/<repo-id>/history.jsonl."""

    schema_version: int
    run_id: str
    recorded_at: str
    status: str
    formation: str
    providers_used: tuple[str, ...]
    attempts: int
    fix_cycles_used: int
    debugger_calls_used: int
    first_check_passed: bool | None
    quota_usage: dict[str, int]
    reported_tokens: dict[str, int] | None
    quota_exhaustion_events: int
    accepted_exceptions: int
    pause_reason: str | None
    findings: tuple[FindingOutcome, ...]


@dataclass(frozen=True)
class HistoryLoadResult:
    """Typed result returned by HistoryStorePort.load_history."""

    entries: tuple[HistoryEntry, ...]
    judgements: tuple[FindingJudgementEvent, ...]
    corrupt_lines: int


@dataclass(frozen=True)
class ReviewerEffectiveness:
    """Aggregated effectiveness metrics for one reviewer slot."""

    slot_id: str
    total_findings: int
    unique_findings: int
    duplicate_findings: int
    unique_rate: float
    duplicate_rate: float
    judged_count: int
    false_positive_count: int
    false_positive_rate: float | None


@dataclass(frozen=True)
class WorkflowComparison:
    """Cross-run comparison row grouped by formation and provider set."""

    workflow_key: str
    runs: int
    committed: int
    commit_rate: float
    avg_fix_cycles: float
    total_calls: int


@dataclass(frozen=True)
class TacticalReport:
    """Aggregated tactical metrics across local repository history."""

    total_runs: int
    committed_runs: int
    rejected_runs: int
    failed_runs: int
    commit_rate: float | None
    first_check_pass_rate: float | None
    first_check_eligible_runs: int
    avg_fix_cycles: float | None
    total_debugger_calls: int
    quota_exhaustions: int
    total_exceptions: int
    calls_by_quota: dict[str, int]
    reported_tokens_total: dict[str, int] | None
    reviewer_metrics: tuple[ReviewerEffectiveness, ...]
    workflow_comparisons: tuple[WorkflowComparison, ...]


def compute_finding_fingerprint(finding: ReviewFinding) -> str:
    """Compute a privacy-safe SHA-256 fingerprint without storing raw required_change text."""
    file_part = finding.file.strip()
    line_part = "" if finding.line is None else str(finding.line)
    change_part = finding.required_change.strip().lower()[:120]
    if not file_part and not line_part and not change_part:
        raw = f"id:{finding.slot_id}:{finding.finding_id}"
    else:
        raw = f"{file_part}:{line_part}:{change_part}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_history_entry_from_run(
    state: RunState,
    recorded_at: str,
    reported_tokens: dict[str, int] | None = None,
) -> HistoryEntry:
    """Convert a terminal RunState into a HistoryEntry without fabricating usage."""
    providers = state.invoked_providers or tuple(sorted({a.tool for a in state.assignments.values()}))
    source_findings: list[ReviewFinding] = list(state.recorded_findings)
    if not source_findings:
        for rev in state.reviews.values():
            if rev.valid:
                source_findings.extend(rev.findings)
    seen_keys: set[tuple[str, str]] = set()
    outcomes: list[FindingOutcome] = []
    for f in source_findings:
        key = (f.slot_id, f.finding_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        outcomes.append(
            FindingOutcome(f.slot_id, f.finding_id, f.severity, f.file, f.line, compute_finding_fingerprint(f), None)
        )
    return HistoryEntry(
        schema_version=HISTORY_SCHEMA_VERSION,
        run_id=state.run_id,
        recorded_at=recorded_at,
        status=state.status.value,
        formation=state.configured_formation,
        providers_used=tuple(sorted(set(providers))),
        attempts=state.attempt,
        fix_cycles_used=state.fix_cycles_used,
        debugger_calls_used=state.debugger_calls_used,
        first_check_passed=state.first_check_passed,
        quota_usage=dict(state.quota_usage),
        reported_tokens=dict(reported_tokens) if reported_tokens is not None else None,
        quota_exhaustion_events=state.quota_exhaustion_events,
        accepted_exceptions=len(state.accepted_findings),
        pause_reason=state.pause_reason,
        findings=tuple(outcomes),
    )


def deduplicate_entries(entries: tuple[HistoryEntry, ...]) -> tuple[HistoryEntry, ...]:
    """Deduplicate history entries by run_id (first record wins)."""
    seen: set[str] = set()
    unique: list[HistoryEntry] = []
    for entry in entries:
        if entry.run_id not in seen:
            seen.add(entry.run_id)
            unique.append(entry)
    return tuple(unique)


def _compute_reviewer_metrics(
    entries: tuple[HistoryEntry, ...], judgement_map: dict[tuple[str, str, str], str]
) -> tuple[ReviewerEffectiveness, ...]:
    stats: dict[str, dict[str, int]] = {}
    for entry in entries:
        fp_slots: dict[str, set[str]] = {}
        slot_fps: set[tuple[str, str]] = set()
        for f in entry.findings:
            fp_slots.setdefault(f.fingerprint, set()).add(f.slot_id)
        for f in entry.findings:
            bucket = stats.setdefault(f.slot_id, {"total": 0, "unique": 0, "dup": 0, "judged": 0, "fp": 0})
            if (f.slot_id, f.fingerprint) not in slot_fps:
                slot_fps.add((f.slot_id, f.fingerprint))
                bucket["total"] += 1
                bucket["dup" if len(fp_slots[f.fingerprint]) > 1 else "unique"] += 1
            verdict = judgement_map.get((entry.run_id, f.slot_id, f.finding_id), f.judgement)
            if verdict in VALID_JUDGEMENTS:
                bucket["judged"] += 1
                if verdict == "false_positive":
                    bucket["fp"] += 1
    out: list[ReviewerEffectiveness] = []
    for slot_id in sorted(stats):
        b = stats[slot_id]
        tot = b["total"]
        fp_rate = (b["fp"] / b["judged"]) if b["judged"] > 0 else None
        out.append(
            ReviewerEffectiveness(
                slot_id, tot, b["unique"], b["dup"],
                round(b["unique"] / tot, 4) if tot else 0.0,
                round(b["dup"] / tot, 4) if tot else 0.0,
                b["judged"], b["fp"], fp_rate,
            )
        )
    return tuple(out)


def _compute_workflow_comparisons(entries: tuple[HistoryEntry, ...]) -> tuple[WorkflowComparison, ...]:
    groups: dict[str, list[HistoryEntry]] = {}
    for e in entries:
        key = f"{e.formation} [{','.join(e.providers_used) or 'none'}]"
        groups.setdefault(key, []).append(e)
    rows: list[WorkflowComparison] = []
    for key in sorted(groups):
        grp = groups[key]
        committed = sum(1 for e in grp if e.status == "committed")
        avg_fix = sum(e.fix_cycles_used for e in grp) / len(grp)
        calls = sum(sum(e.quota_usage.values()) for e in grp)
        rows.append(WorkflowComparison(key, len(grp), committed, committed / len(grp), round(avg_fix, 2), calls))
    return tuple(rows)


def compute_tactical_report(
    entries: tuple[HistoryEntry, ...],
    judgements: tuple[FindingJudgementEvent, ...] = (),
) -> TacticalReport:
    """Aggregate tactical performance, reviewer effectiveness, and workflow comparisons."""
    deduped = deduplicate_entries(entries)
    judgement_map = {(j.run_id, j.slot_id, j.finding_id): j.judgement for j in judgements}
    total = len(deduped)
    committed = sum(1 for e in deduped if e.status == "committed")
    rejected = sum(1 for e in deduped if e.status == "rejected")
    failed = sum(1 for e in deduped if e.status == "failed")
    eligible_fcp = [e for e in deduped if e.first_check_passed is not None]
    fcp_rate = (sum(1 for e in eligible_fcp if e.first_check_passed) / len(eligible_fcp)) if eligible_fcp else None
    calls_by_quota: dict[str, int] = {}
    tokens_total: dict[str, int] = {}
    has_tokens = False
    for e in deduped:
        for q, count in e.quota_usage.items():
            calls_by_quota[q] = calls_by_quota.get(q, 0) + count
        if e.reported_tokens is not None:
            has_tokens = True
            for k, v in e.reported_tokens.items():
                tokens_total[k] = tokens_total.get(k, 0) + v
    return TacticalReport(
        total_runs=total,
        committed_runs=committed,
        rejected_runs=rejected,
        failed_runs=failed,
        commit_rate=(committed / total) if total else None,
        first_check_pass_rate=fcp_rate,
        first_check_eligible_runs=len(eligible_fcp),
        avg_fix_cycles=round(sum(e.fix_cycles_used for e in deduped) / total, 2) if total else None,
        total_debugger_calls=sum(e.debugger_calls_used for e in deduped),
        quota_exhaustions=sum(e.quota_exhaustion_events for e in deduped),
        total_exceptions=sum(e.accepted_exceptions for e in deduped),
        calls_by_quota=dict(sorted(calls_by_quota.items())),
        reported_tokens_total=dict(sorted(tokens_total.items())) if has_tokens else None,
        reviewer_metrics=_compute_reviewer_metrics(deduped, judgement_map),
        workflow_comparisons=_compute_workflow_comparisons(deduped),
    )
