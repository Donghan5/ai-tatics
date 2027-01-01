"""CLI command dispatcher mapping arguments to application use cases and exit codes."""

from __future__ import annotations

import argparse
import sys
from typing import TextIO

from ai_tactics.application.harness_use_cases import HarnessUseCases
from ai_tactics.application.integration_use_cases import IntegrationUseCases
from ai_tactics.application.observability_use_cases import ObservabilityUseCases
from ai_tactics.application.orchestration_use_cases import OrchestrationUseCases
from ai_tactics.application.use_cases import FoundationUseCases
from ai_tactics.cli.envelope import build_error_envelope, build_success_envelope, dump_envelope
from ai_tactics.cli.harness_handler import (
    handle_handoff,
    handle_init,
    handle_integrate,
    handle_interview,
    handle_preset,
    handle_regenerate,
    handle_validate,
)
from ai_tactics.cli.observability_handler import handle_observability
from ai_tactics.cli.orchestration_handler import handle_orchestration
from ai_tactics.cli.parser import build_parser
from ai_tactics.cli.renderer import (
    doctor_to_dict,
    effective_config_to_dict,
    providers_to_dict,
    render_config_text,
    render_doctor_text,
    render_providers_text,
    render_roster_init_text,
    render_roster_text,
    roster_to_dict,
)
from ai_tactics.domain.doctor import CheckStatus
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, ExitCode, TacticsError
from ai_tactics.domain.version import APP_VERSION


def _infer_command_name(argv: list[str]) -> str:
    for token in argv:
        if not token.startswith("-"):
            return token
    return "orch"


def _emit(
    json_mode: bool,
    command: str,
    status: str,
    data: dict[str, object],
    text: str,
    out: TextIO,
) -> int:
    if json_mode:
        print(dump_envelope(build_success_envelope(command, status, data)), file=out)
    else:
        print(text, file=out)
    return int(ExitCode.SUCCESS)


def _handle_config(
    args: argparse.Namespace,
    use_cases: FoundationUseCases,
    working_dir: str,
    out: TextIO,
) -> int:
    action = getattr(args, "config_action", None) or "show"
    cfg = use_cases.load_effective_config(working_dir)
    if action == "validate" and not cfg.is_valid:
        raise ConfigValidationError("; ".join(cfg.errors))
    status = "valid" if cfg.is_valid else "invalid"
    return _emit(args.json_output, f"config {action}", status, effective_config_to_dict(cfg), render_config_text(cfg), out)


def _handle_roster(
    args: argparse.Namespace,
    use_cases: FoundationUseCases,
    out: TextIO,
) -> int:
    action = getattr(args, "roster_action", None)
    if action == "init":
        result = use_cases.init_roster(tool=args.tool, dry_run=args.dry_run, force=args.force)
        data = {"path": result.path, "tool": result.tool, "written": result.written, "dry_run": result.dry_run}
        return _emit(args.json_output, "roster init", "ok", data, render_roster_init_text(result), out)
    path, roster = use_cases.show_roster()
    return _emit(args.json_output, "roster", "ok", roster_to_dict(path, roster), render_roster_text(path, roster), out)


def _handle_doctor(
    args: argparse.Namespace,
    use_cases: FoundationUseCases,
    working_dir: str,
    out: TextIO,
) -> int:
    report = use_cases.run_doctor(working_dir)
    data = doctor_to_dict(report)
    if not report.ok:
        failed_names = {i.name for i in report.items if i.status == CheckStatus.FAIL}
        exit_code = ExitCode.INPUT_ERROR if failed_names == {"configuration"} else ExitCode.EXECUTION_FAILURE
        code = "CONFIG_VALIDATION_ERROR" if exit_code == ExitCode.INPUT_ERROR else "DOCTOR_CHECK_FAILED"
        err = TacticsError(code, "One or more doctor checks failed.", exit_code)
        if args.json_output:
            print(dump_envelope(build_error_envelope("doctor", err, data)), file=out)
        else:
            print(render_doctor_text(report), file=out)
        return int(exit_code)
    return _emit(args.json_output, "doctor", "ok", data, render_doctor_text(report), out)


ORCHESTRATION_COMMANDS = frozenset({"run", "status", "show", "resume", "review", "approve", "reject", "clean"})
OBSERVABILITY_COMMANDS = frozenset({"history", "report"})


def _dispatch(
    args: argparse.Namespace,
    use_cases: FoundationUseCases,
    harness: HarnessUseCases | None,
    integration: IntegrationUseCases | None,
    orchestration: OrchestrationUseCases | None,
    observability: ObservabilityUseCases | None,
    working_dir: str,
    out: TextIO,
) -> int:
    if args.command == "doctor":
        return _handle_doctor(args, use_cases, working_dir, out)
    if args.command == "providers":
        detected = use_cases.list_providers()
        return _emit(args.json_output, "providers", "ok", providers_to_dict(detected), render_providers_text(detected), out)
    if args.command == "config":
        return _handle_config(args, use_cases, working_dir, out)
    if args.command == "roster":
        return _handle_roster(args, use_cases, out)
    if args.command == "integrate" and integration is not None:
        return handle_integrate(args, integration, working_dir, out)
    if args.command in ORCHESTRATION_COMMANDS and orchestration is not None:
        return handle_orchestration(args, orchestration, working_dir, out)
    if args.command in OBSERVABILITY_COMMANDS and observability is not None:
        return handle_observability(args, observability, working_dir, out)
    if harness is not None:
        m2_map = {
            "init": handle_init,
            "interview": handle_interview,
            "validate": handle_validate,
            "regenerate": handle_regenerate,
            "handoff": handle_handoff,
            "preset": handle_preset,
        }
        handler = m2_map.get(args.command)
        if handler is not None:
            return handler(args, harness, working_dir, out)
    raise TacticsError("NO_COMMAND", "No command provided. Run 'orch --help' for usage.", ExitCode.INPUT_ERROR)


def _emit_error(want_json: bool, cmd_name: str, exc: TacticsError, stdout: TextIO, stderr: TextIO) -> int:
    if want_json:
        print(dump_envelope(build_error_envelope(cmd_name, exc)), file=stdout)
    else:
        print(f"Error [{exc.code}]: {exc.message}", file=stderr)
        for hint in exc.next_actions:
            print(f"  Hint: {hint}", file=stderr)
    return int(exc.exit_code)


RECURSION_BLOCKED_COMMANDS = frozenset({
    "init", "interview", "regenerate", "integrate",
    "run", "resume", "review", "approve", "reject", "clean",
})


def _check_recursion_guard(args: argparse.Namespace, is_worker_session: bool) -> None:
    if not is_worker_session:
        return
    if args.command in RECURSION_BLOCKED_COMMANDS:
        raise TacticsError(
            "RECURSIVE_INVOCATION",
            f"Refusing recursive invocation of 'orch {args.command}' inside a worker session.",
            ExitCode.INPUT_ERROR,
        )
    if args.command == "history" and getattr(args, "history_action", None) == "judge":
        raise TacticsError(
            "RECURSIVE_INVOCATION",
            "Refusing human-only 'orch history judge' inside a worker session.",
            ExitCode.INPUT_ERROR,
        )


def execute_cli(
    argv: list[str],
    use_cases: FoundationUseCases,
    working_dir: str | None,
    out: TextIO | None = None,
    err_out: TextIO | None = None,
    harness: HarnessUseCases | None = None,
    integration: IntegrationUseCases | None = None,
    orchestration: OrchestrationUseCases | None = None,
    observability: ObservabilityUseCases | None = None,
    is_worker_session: bool = False,
) -> int:
    """Parse arguments, run the requested use case, and return an ExitCode int."""
    stdout, stderr = (out or sys.stdout), (err_out or sys.stderr)
    want_json, cmd_name = ("--json" in argv), _infer_command_name(argv)
    parser = build_parser()
    try:
        if not argv:
            if want_json:
                raise TacticsError("NO_COMMAND", "No command specified.", ExitCode.INPUT_ERROR)
            parser.print_help(file=stdout)
            return int(ExitCode.SUCCESS)
        if working_dir is None:
            raise ExecutionError("WORKING_DIR_UNAVAILABLE", "Current working directory is not accessible.")
        args = parser.parse_args(argv)
        if getattr(args, "show_version", False):
            return _emit(args.json_output, "version", "ok", {"version": APP_VERSION}, f"orch {APP_VERSION}", stdout)
        _check_recursion_guard(args, is_worker_session)
        return _dispatch(args, use_cases, harness, integration, orchestration, observability, working_dir, stdout)
    except TacticsError as exc:
        return _emit_error(want_json, cmd_name, exc, stdout, stderr)
    except (KeyboardInterrupt, EOFError):
        err = TacticsError("INTERRUPTED", "Operation interrupted by user.", ExitCode.INTERRUPTED)
        return _emit_error(want_json, cmd_name, err, stdout, stderr)
    except Exception as exc:
        err = ExecutionError("INTERNAL_ERROR", f"Unexpected error: {exc}")
        return _emit_error(want_json, cmd_name, err, stdout, stderr)
