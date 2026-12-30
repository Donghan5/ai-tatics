"""CLI command handlers for Milestone 4: run, status, show, resume, review, approve, reject, clean."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TextIO

from ai_tactics.application.orchestration_use_cases import OrchestrationUseCases
from ai_tactics.cli.envelope import ENVELOPE_SCHEMA_VERSION, build_success_envelope, dump_envelope
from ai_tactics.cli.orchestration_renderer import (
    exit_code_for_run,
    render_run_detail_text,
    render_run_list_text,
    run_state_summary_dict,
)
from ai_tactics.domain.errors import ConfigValidationError, ExitCode
from ai_tactics.domain.orchestration import RunState, RunStatus


def _emit_run_state(args: argparse.Namespace, command: str, state: RunState, out: TextIO, force_ok: bool = False) -> int:
    code = ExitCode.SUCCESS if force_ok else exit_code_for_run(state)
    if args.json_output:
        envelope: dict[str, object] = {
            "schema_version": ENVELOPE_SCHEMA_VERSION,
            "command": command,
            "ok": code == ExitCode.SUCCESS,
            "exit_code": int(code),
            "run_id": state.run_id,
            "status": state.status.value,
            "phase": state.phase,
            "requires_human_action": (not force_ok) and state.status in (RunStatus.AWAITING_APPROVAL, RunStatus.PAUSED),
            "error": (
                {"code": state.status.value.upper(), "message": state.pause_reason or state.status.value}
                if code != ExitCode.SUCCESS
                else None
            ),
            "next_actions": [] if force_ok else _next_actions_for(state),
            "data": run_state_summary_dict(state),
        }
        print(dump_envelope(envelope), file=out)
    else:
        print(render_run_detail_text(state), file=out)
    return int(code)


def _next_actions_for(state: RunState) -> list[str]:
    if state.status == RunStatus.AWAITING_APPROVAL:
        return [f"Inspect with 'orch show {state.run_id}' and approve with 'orch approve {state.run_id} -m \"...\"'."]
    if state.status == RunStatus.PAUSED:
        return [f"Resume with 'orch resume {state.run_id}' or re-run missing reviews with 'orch review {state.run_id}'."]
    return []


def _read_task_input(args: argparse.Namespace) -> str:
    if args.task and args.file:
        raise ConfigValidationError("Specify either --task or -f/--file, not both.")
    if args.task:
        return str(args.task)
    if args.file == "-":
        return sys.stdin.read()
    if args.file:
        path = Path(args.file)
        if not path.is_file():
            raise ConfigValidationError(f"Task file not found: {args.file}")
        return path.read_text(encoding="utf-8")
    raise ConfigValidationError("Provide a task via '--task \"...\"' or '-f task.md' (or '-f -' for stdin).")


def _parse_accept_findings(raw_items: list[str] | None, reasons: list[str] | None = None) -> dict[str, str]:
    accepted: dict[str, str] = {}
    reason_iter = iter(reasons or [])
    for item in raw_items or []:
        if "=" in item:
            key, reason = item.split("=", 1)
        else:
            key = item
            reason = next(reason_iter, "")
        if ":" not in key or not reason.strip():
            raise ConfigValidationError(
                f"Invalid --accept-finding '{item}'. Use '<slot>:<id>=<reason>' or pair with '--reason \"...\"'."
            )
        accepted[key.strip()] = reason.strip()
    return accepted


def _emit_dry_run(args: argparse.Namespace, cmd: str, detail: dict[str, object], out: TextIO) -> int:
    if args.json_output:
        print(dump_envelope(build_success_envelope(cmd, "dry_run", {"dry_run": True, **detail})), file=out)
    else:
        print(f"[dry-run] Would execute 'orch {cmd}': {detail}", file=out)
    return int(ExitCode.SUCCESS)


def handle_orchestration(
    args: argparse.Namespace, orch_uc: OrchestrationUseCases, working_dir: str, out: TextIO
) -> int:
    """Dispatch Milestone 4 tactical orchestration subcommands with full --dry-run support."""
    cmd = args.command
    if cmd == "status":
        runs = orch_uc.list_runs(working_dir)
        if args.json_output:
            print(dump_envelope(build_success_envelope("status", "ok", {"runs": [run_state_summary_dict(r) for r in runs]})), file=out)
        else:
            print(render_run_list_text(runs), file=out)
        return int(ExitCode.SUCCESS)
    if cmd == "show":
        return _emit_run_state(args, "show", orch_uc.show_run(working_dir, args.run_id), out, force_ok=True)
    if args.dry_run:
        info = {"run_id": getattr(args, "run_id", None), "task_provided": bool(getattr(args, "task", None) or getattr(args, "file", None))}
        return _emit_dry_run(args, cmd, info, out)
    if cmd == "run":
        return _emit_run_state(args, "run", orch_uc.run_task(working_dir, _read_task_input(args), from_head=args.from_head), out)
    if cmd == "resume":
        return _emit_run_state(args, "resume", orch_uc.resume_run(working_dir, args.run_id, message=args.message), out)
    if cmd == "review":
        return _emit_run_state(args, "review", orch_uc.review_run(working_dir, args.run_id), out)
    if cmd == "approve":
        accepted = _parse_accept_findings(args.accept_finding, getattr(args, "reason", None))
        return _emit_run_state(args, "approve", orch_uc.approve_run(working_dir, args.run_id, args.message, accepted), out)
    if cmd == "reject":
        return _emit_run_state(args, "reject", orch_uc.reject_run(working_dir, args.run_id, args.message), out, force_ok=True)
    if cmd == "clean":
        return _emit_run_state(args, "clean", orch_uc.clean_run(working_dir, args.run_id, force=args.force), out, force_ok=True)
    raise ConfigValidationError(f"Unknown orchestration command: {cmd}")
