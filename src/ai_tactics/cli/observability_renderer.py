"""Human-readable and JSON renderers for Milestone 5 `orch history` and `orch report`."""

from __future__ import annotations

from ai_tactics.application.observability_use_cases import HistoryQueryResult, TacticalReportResult


def history_result_to_dict(res: HistoryQueryResult) -> dict[str, object]:
    """Serialize HistoryQueryResult for `orch history --json`."""
    return {
        "repo_root": res.repo_root,
        "total_available": res.total_available,
        "corrupt_lines": res.corrupt_lines,
        "entries": [
            {
                "run_id": e.run_id,
                "recorded_at": e.recorded_at,
                "status": e.status,
                "formation": e.formation,
                "providers_used": list(e.providers_used),
                "attempts": e.attempts,
                "fix_cycles_used": e.fix_cycles_used,
                "debugger_calls_used": e.debugger_calls_used,
                "first_check_passed": e.first_check_passed,
                "quota_usage": dict(e.quota_usage),
                "quota_exhaustion_events": e.quota_exhaustion_events,
                "reported_tokens": dict(e.reported_tokens) if e.reported_tokens is not None else None,
                "accepted_exceptions": e.accepted_exceptions,
                "pause_reason": e.pause_reason,
                "findings_count": len(e.findings),
            }
            for e in res.entries
        ],
    }


def render_history_text(res: HistoryQueryResult) -> str:
    lines: list[str] = []
    if not res.entries:
        if res.status_filter and res.total_available > 0:
            lines.append(f"No history entries matched status '{res.status_filter}' ({res.total_available} total).")
        else:
            lines.append("No execution history recorded yet for this repository.")
    else:
        lines.append(f"Execution History ({res.repo_root}):")
        for e in res.entries:
            provs = ",".join(e.providers_used) or "none"
            lines.append(
                f"  - {e.recorded_at}  {e.run_id}  [{e.status:<9}]  {e.formation} ({provs})  fixes={e.fix_cycles_used}"
            )
    if res.corrupt_lines:
        lines.append(f"  [WARN] Skipped {res.corrupt_lines} corrupt line(s) in history.jsonl.")
    return "\n".join(lines)


def _summary_to_dict(res: TacticalReportResult) -> dict[str, object]:
    r = res.report
    return {
        "total_runs": r.total_runs,
        "committed_runs": r.committed_runs,
        "rejected_runs": r.rejected_runs,
        "failed_runs": r.failed_runs,
        "commit_rate": r.commit_rate,
        "first_check_pass_rate": r.first_check_pass_rate,
        "first_check_eligible_runs": r.first_check_eligible_runs,
        "avg_fix_cycles": r.avg_fix_cycles,
        "total_debugger_calls": r.total_debugger_calls,
        "quota_exhaustions": r.quota_exhaustions,
        "total_exceptions": r.total_exceptions,
        "calls_by_quota": dict(r.calls_by_quota),
        "reported_tokens_total": dict(r.reported_tokens_total) if r.reported_tokens_total is not None else None,
    }


def report_result_to_dict(res: TacticalReportResult) -> dict[str, object]:
    """Serialize TacticalReportResult for `orch report --json`."""
    r = res.report
    return {
        "repo_root": res.repo_root,
        "corrupt_lines": res.corrupt_lines,
        "summary": _summary_to_dict(res),
        "reviewer_metrics": [
            {
                "slot_id": m.slot_id,
                "total_findings": m.total_findings,
                "unique_findings": m.unique_findings,
                "duplicate_findings": m.duplicate_findings,
                "unique_rate": m.unique_rate,
                "duplicate_rate": m.duplicate_rate,
                "judged_count": m.judged_count,
                "false_positive_count": m.false_positive_count,
                "false_positive_rate": m.false_positive_rate,
            }
            for m in r.reviewer_metrics
        ],
        "workflow_comparisons": [
            {
                "workflow_key": w.workflow_key,
                "runs": w.runs,
                "committed": w.committed,
                "commit_rate": w.commit_rate,
                "avg_fix_cycles": w.avg_fix_cycles,
                "total_calls": w.total_calls,
            }
            for w in r.workflow_comparisons
        ],
    }


def _fmt_pct(val: float | None) -> str:
    return f"{val:.1%}" if val is not None else "n/a"


def render_report_text(res: TacticalReportResult, show_compare: bool = False) -> str:
    r = res.report
    avg_fix = f"{r.avg_fix_cycles}" if r.avg_fix_cycles is not None else "n/a"
    toks = str(r.reported_tokens_total) if r.reported_tokens_total is not None else "not reported"
    lines = [
        f"Tactical Performance Report ({res.repo_root})",
        f"  Runs: {r.total_runs} (committed={r.committed_runs}, rejected={r.rejected_runs}, failed={r.failed_runs})",
        f"  Commit rate: {_fmt_pct(r.commit_rate)} | First-check pass rate: {_fmt_pct(r.first_check_pass_rate)} (n={r.first_check_eligible_runs}) | Avg fix cycles: {avg_fix}",
        f"  Debugger calls: {r.total_debugger_calls} | Quota exhaustions: {r.quota_exhaustions} | Exceptions: {r.total_exceptions}",
        f"  Calls by quota: {r.calls_by_quota} | Reported tokens: {toks}",
    ]
    if r.reviewer_metrics:
        lines.append("  Reviewer Effectiveness:")
        for m in r.reviewer_metrics:
            fp = _fmt_pct(m.false_positive_rate) if m.false_positive_rate is not None else "n/a (unjudged)"
            lines.append(
                f"    - {m.slot_id}: total={m.total_findings}, unique={m.unique_findings} ({m.unique_rate:.1%}), dup={m.duplicate_findings} ({m.duplicate_rate:.1%}), fp_rate={fp}"
            )
    if show_compare and r.workflow_comparisons:
        lines.append("  Workflow Comparison:")
        for w in r.workflow_comparisons:
            lines.append(f"    - {w.workflow_key}: runs={w.runs}, commit_rate={w.commit_rate:.1%}, avg_fix={w.avg_fix_cycles}, calls={w.total_calls}")
    if res.corrupt_lines:
        lines.append(f"  [WARN] Skipped {res.corrupt_lines} corrupt line(s) in history.jsonl.")
    return "\n".join(lines)
