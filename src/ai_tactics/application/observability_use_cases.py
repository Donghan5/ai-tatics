"""Application use cases for Milestone 5 observability (`orch history`, `orch report`)."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.application.ports import ClockPort, HistoryStorePort, ProjectScannerPort
from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.observability import (
    HISTORY_SCHEMA_VERSION,
    VALID_JUDGEMENTS,
    FindingJudgementEvent,
    HistoryEntry,
    TacticalReport,
    build_history_entry_from_run,
    compute_tactical_report,
)
from ai_tactics.domain.orchestration import RunState


@dataclass(frozen=True)
class HistoryQueryResult:
    """Result of `orch history`."""

    repo_root: str
    entries: tuple[HistoryEntry, ...]
    total_available: int
    corrupt_lines: int
    status_filter: str | None = None


@dataclass(frozen=True)
class TacticalReportResult:
    """Result of `orch report`."""

    repo_root: str
    report: TacticalReport
    corrupt_lines: int


class ObservabilityUseCases:
    """Record run completions, record human finding judgements, and compute tactical reports."""

    def __init__(
        self,
        scanner: ProjectScannerPort,
        history_store: HistoryStorePort,
        clock: ClockPort,
    ) -> None:
        self._scanner = scanner
        self._history_store = history_store
        self._clock = clock

    def _resolve_repo_root(self, working_dir: str) -> str:
        scan = self._scanner.scan_directory(working_dir)
        if scan.vcs.git_error:
            raise ConfigValidationError(f"Git probe failed: {scan.vcs.git_error}")
        if not scan.vcs.is_git_repo or not scan.vcs.repo_root:
            raise ConfigValidationError("Observability commands require a Git repository.")
        return scan.vcs.repo_root

    def record_run_completion(
        self,
        state: RunState,
        reported_tokens: dict[str, int] | None = None,
    ) -> bool:
        """Persist a terminal RunState into history.jsonl idempotently."""
        entry = build_history_entry_from_run(
            state,
            recorded_at=self._clock.now_utc_iso(),
            reported_tokens=reported_tokens,
        )
        return self._history_store.save_entry(state.repo_root, entry)

    def record_finding_judgement(
        self, working_dir: str, run_id: str, finding_ref: str, judgement: str
    ) -> FindingJudgementEvent:
        """Record a human-confirmed judgement ('valid' or 'false_positive') for a finding."""
        if judgement not in VALID_JUDGEMENTS:
            raise ConfigValidationError(f"Judgement must be one of {sorted(VALID_JUDGEMENTS)}.")
        if ":" not in finding_ref:
            raise ConfigValidationError("Finding reference must have the form '<slot_id>:<finding_id>'.")
        slot_id, finding_id = finding_ref.split(":", 1)
        if not slot_id.strip() or not finding_id.strip():
            raise ConfigValidationError("Finding reference must have non-empty '<slot_id>:<finding_id>'.")
        repo_root = self._resolve_repo_root(working_dir)
        loaded = self._history_store.load_history(repo_root)
        target_run = next((e for e in loaded.entries if e.run_id == run_id), None)
        if target_run is None:
            raise ConfigValidationError(f"Run '{run_id}' not found in local history.")
        if not any(f.slot_id == slot_id and f.finding_id == finding_id for f in target_run.findings):
            raise ConfigValidationError(f"Finding '{slot_id}:{finding_id}' not found in run '{run_id}'.")
        event = FindingJudgementEvent(
            HISTORY_SCHEMA_VERSION, run_id, slot_id.strip(), finding_id.strip(), judgement, self._clock.now_utc_iso()
        )
        self._history_store.append_judgement(repo_root, event)
        return event

    def get_history(
        self,
        working_dir: str,
        limit: int = 20,
        status_filter: str | None = None,
    ) -> HistoryQueryResult:
        """Return recent local execution history entries (newest first)."""
        if limit < 1:
            raise ConfigValidationError("--limit must be a positive integer.")
        repo_root = self._resolve_repo_root(working_dir)
        loaded = self._history_store.load_history(repo_root)
        filtered = list(loaded.entries)
        if status_filter:
            filtered = [e for e in filtered if e.status == status_filter]
        filtered.reverse()
        return HistoryQueryResult(repo_root, tuple(filtered[:limit]), len(loaded.entries), loaded.corrupt_lines, status_filter)

    def generate_report(self, working_dir: str) -> TacticalReportResult:
        """Aggregate tactical performance and workflow comparison metrics."""
        repo_root = self._resolve_repo_root(working_dir)
        loaded = self._history_store.load_history(repo_root)
        return TacticalReportResult(repo_root, compute_tactical_report(loaded.entries, loaded.judgements), loaded.corrupt_lines)
