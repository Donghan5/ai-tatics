"""Human-readable and JSON renderers for Milestone 4 Tactical Orchestration commands."""

from __future__ import annotations

from ai_tactics.domain.errors import ExitCode
from ai_tactics.domain.orchestration import FindingSeverity, RunState, RunStatus


def exit_code_for_run(state: RunState) -> ExitCode:
    """Map RunStatus to standard SPEC §6.3 exit codes."""
    if state.status == RunStatus.AWAITING_APPROVAL:
        return ExitCode.APPROVAL_REQUIRED
    if state.status == RunStatus.PAUSED:
        return ExitCode.PAUSED
    if state.status == RunStatus.FAILED:
        return ExitCode.EXECUTION_FAILURE
    return ExitCode.SUCCESS


def run_state_summary_dict(state: RunState) -> dict[str, object]:
    """Serialize RunState into a concise machine-readable JSON dictionary."""
    high_findings = [
        f"{sid}:{f.finding_id}"
        for sid, rev in state.reviews.items()
        for f in rev.findings
        if f.severity == FindingSeverity.HIGH and f"{sid}:{f.finding_id}" not in state.accepted_findings
    ]
    return {
        "run_id": state.run_id,
        "status": state.status.value,
        "phase": state.phase,
        "branch_name": state.branch_name,
        "base_commit": state.base_commit,
        "candidate_tree": state.candidate_tree,
        "verified_tree": state.verified_tree,
        "reviewed_tree": state.reviewed_tree,
        "commit_sha": state.commit_sha,
        "attempt": state.attempt,
        "fix_cycles_used": state.fix_cycles_used,
        "debugger_calls_used": state.debugger_calls_used,
        "quota_usage": dict(state.quota_usage),
        "diversity_warnings": list(state.diversity_warnings),
        "reviews": {
            sid: {
                "valid": rev.valid,
                "session_id": rev.session_id,
                "model": rev.model,
                "verified_isolation": rev.verified_isolation,
                "high_count": sum(1 for f in rev.findings if f.severity == FindingSeverity.HIGH),
                "med_count": sum(1 for f in rev.findings if f.severity == FindingSeverity.MED),
                "nit_count": sum(1 for f in rev.findings if f.severity == FindingSeverity.NIT),
                "error": rev.error,
            }
            for sid, rev in sorted(state.reviews.items())
        },
        "unresolved_high_findings": high_findings,
        "pause_reason": state.pause_reason,
        "rejection_reason": state.rejection_reason,
    }


def render_run_detail_text(state: RunState) -> str:
    """Format RunState details for `orch show` and command summaries."""
    lines = [
        f"Run {state.run_id} [{state.status.value}] (phase={state.phase})",
        f"  Branch:  {state.branch_name} (base={state.base_commit[:10]})",
        f"  Cycles:  attempts={state.attempt}, fix_cycles={state.fix_cycles_used}, debugger_calls={state.debugger_calls_used}",
        f"  Quotas:  {state.quota_usage}",
    ]
    if state.commit_sha:
        lines.append(f"  Commit:  {state.commit_sha}")
    for warn in state.diversity_warnings:
        lines.append(f"  [WARN] {warn}")
    for sid, rev in sorted(state.reviews.items()):
        highs = sum(1 for f in rev.findings if f.severity == FindingSeverity.HIGH)
        meds = sum(1 for f in rev.findings if f.severity == FindingSeverity.MED)
        lines.append(
            f"  Review[{sid}]: valid={rev.valid}, model={rev.model}, isolated={rev.verified_isolation}, high={highs}, med={meds}"
        )
    if state.pause_reason:
        lines.append(f"  Reason:  {state.pause_reason}")
    return "\n".join(lines)


def render_run_list_text(runs: tuple[RunState, ...]) -> str:
    if not runs:
        return "No orchestration runs found for this repository."
    lines = ["Tactical Orchestration Runs:"]
    for r in runs:
        lines.append(f"  - {r.run_id}  [{r.status.value:<17}]  phase={r.phase:<17}  {r.task[:50]}")
    return "\n".join(lines)
