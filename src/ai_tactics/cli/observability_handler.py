"""CLI command handlers for Milestone 5: `orch history` and `orch report`."""

from __future__ import annotations

import argparse
from typing import TextIO

from ai_tactics.application.observability_use_cases import ObservabilityUseCases
from ai_tactics.cli.envelope import build_success_envelope, dump_envelope
from ai_tactics.cli.observability_renderer import (
    history_result_to_dict,
    render_history_text,
    render_report_text,
    report_result_to_dict,
)
from ai_tactics.domain.errors import ConfigValidationError, ExitCode


def handle_observability(
    args: argparse.Namespace, obs: ObservabilityUseCases, working_dir: str, out: TextIO
) -> int:
    """Dispatch `orch history`, `orch history judge`, and `orch report`."""
    if args.command == "history" and getattr(args, "history_action", None) == "judge":
        ev = obs.record_finding_judgement(working_dir, args.run_id, args.finding_ref, args.verdict)
        data = {"run_id": ev.run_id, "slot_id": ev.slot_id, "finding_id": ev.finding_id, "judgement": ev.judgement}
        if args.json_output:
            print(dump_envelope(build_success_envelope("history judge", "ok", data)), file=out)
        else:
            print(f"Recorded judgement '{ev.judgement}' for {ev.slot_id}:{ev.finding_id} on run {ev.run_id}.", file=out)
        return int(ExitCode.SUCCESS)
    if args.command == "history":
        res = obs.get_history(working_dir, limit=args.limit, status_filter=args.status)
        if args.json_output:
            print(dump_envelope(build_success_envelope("history", "ok", history_result_to_dict(res))), file=out)
        else:
            print(render_history_text(res), file=out)
        return int(ExitCode.SUCCESS)
    if args.command == "report":
        res = obs.generate_report(working_dir)
        if args.json_output:
            print(dump_envelope(build_success_envelope("report", "ok", report_result_to_dict(res))), file=out)
        else:
            print(render_report_text(res, show_compare=bool(getattr(args, "compare", False))), file=out)
        return int(ExitCode.SUCCESS)
    raise ConfigValidationError(f"Unknown observability command: {args.command}")
