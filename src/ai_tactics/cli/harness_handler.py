"""CLI command handlers for Milestone 2: init, interview, validate, regenerate, preset."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from typing import TextIO

from ai_tactics.application.harness_use_cases import HarnessApplyResult, HarnessUseCases
from ai_tactics.application.integration_use_cases import IntegrationUseCases
from ai_tactics.cli.envelope import build_error_envelope, build_success_envelope, dump_envelope
from ai_tactics.cli.harness_renderer import (
    apply_result_to_dict,
    integration_result_to_dict,
    render_apply_result_text,
    render_integration_text,
    render_preset_list_text,
    render_preset_show_text,
    render_validation_text,
    validation_result_to_dict,
)
from ai_tactics.cli.interview_text import SETUP_TEXTS, SetupText
from ai_tactics.cli.interview_ui import (
    confirm_save,
    prompt_agent_launch,
    prompt_check_command,
    prompt_init_mode,
    prompt_setup_language,
    render_handoff_outcome,
    render_orchestration_steps,
    run_interactive_interview,
)
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, ExitCode, TacticsError
from ai_tactics.domain.interview import InterviewSession, create_default_session
from ai_tactics.domain.orchestrator_template import (
    ORCHESTRATOR_PATH,
    OrchestrationSetup,
    enable_orchestration,
    has_reliable_checks,
    parse_check_command,
    select_check_facts,
)
from ai_tactics.domain.preset import preset_to_dict
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.scan import ProjectScanReport


def _emit(json_mode: bool, command: str, status: str, data: dict[str, object], text: str, out: TextIO) -> int:
    if json_mode:
        print(dump_envelope(build_success_envelope(command, status, data)), file=out)
    else:
        print(text, file=out)
    return int(ExitCode.SUCCESS)


def _can_prompt(args: argparse.Namespace) -> bool:
    return not args.non_interactive and not args.json_output and sys.stdin.isatty()


def _choose_setup_text(args: argparse.Namespace, profile: ProjectProfile | None = None) -> SetupText:
    """Reuse the language already chosen in this command or saved in the profile; otherwise ask once."""
    chosen = getattr(args, "setup_text", None)
    if chosen is None and profile is not None:
        chosen = SETUP_TEXTS.get(profile.communication.user_language)
    if chosen is None:
        locale = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
        chosen = prompt_setup_language("ko" if locale.startswith("ko") else "en")
    args.setup_text = chosen
    return chosen


def _require_interactive(args: argparse.Namespace) -> None:
    if args.non_interactive or not sys.stdin.isatty():
        raise TacticsError(
            "INTERACTIVE_REQUIRED",
            "Interactive interview requires a terminal and cannot run with --non-interactive.",
            ExitCode.INPUT_ERROR,
        )
    if args.json_output:
        raise TacticsError(
            "INTERACTIVE_JSON_CONFLICT",
            "Interactive prompts cannot be combined with --json.",
            ExitCode.INPUT_ERROR,
        )


def _apply_with_tty_confirmation(
    args: argparse.Namespace,
    harness: HarnessUseCases,
    root: str,
    scan: ProjectScanReport,
    profile: ProjectProfile,
    mode: str,
    allow_existing: bool,
    setup: OrchestrationSetup | None = None,
) -> HarnessApplyResult:
    if not args.dry_run and _can_prompt(args):
        preview = harness.apply_profile_offline(
            root, scan, profile, mode, dry_run=True, force=args.force, allow_existing_profile=allow_existing, setup=setup
        )
        if not confirm_save(preview, _choose_setup_text(args, profile)):
            raise TacticsError("CANCELLED", "Aborted without modifying files.", ExitCode.INTERRUPTED)
    return harness.apply_profile_offline(
        root, scan, profile, mode, args.dry_run, args.force, allow_existing_profile=allow_existing, setup=setup
    )


def _build_starting_profile(scan: ProjectScanReport, text: SetupText) -> ProjectProfile:
    profile = create_default_session(scan).build_profile(scan)
    return replace(profile, communication=replace(profile.communication, user_language=text.language))


def _offer_handoff(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, text: SetupText) -> str:
    """Offer to open an installed agent; return the message that closes the setup."""
    agents = harness.list_launchable_agents(working_dir) if _can_prompt(args) and sys.stdout.isatty() else ()
    agent = prompt_agent_launch(agents, text) if agents else None
    if agent is None:
        return text.handoff_steps
    print(text.launch_opening.format(agent.label), flush=True)
    try:
        outcome = harness.open_handoff_session(working_dir, agent)
    except ExecutionError as exc:
        return f"\n{exc.message}\n{text.handoff_steps}"
    return render_handoff_outcome(outcome, agent, text)


def _finish_guided_setup(
    args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, res: HarnessApplyResult, text: SetupText, out: TextIO
) -> int:
    """Close an interactive setup by guiding the user through the handoff."""
    if not res.written:
        print(render_apply_result_text(res), file=out)
        return int(ExitCode.SUCCESS)
    print(text.saved, file=out, flush=True)
    print(_offer_handoff(args, harness, working_dir, text) if res.needs_handoff else text.guide_kept, file=out)
    extra = render_orchestration_steps(res, text)
    if extra:
        print(extra, file=out)
    return int(ExitCode.SUCCESS)


def _run_interview_flow(
    args: argparse.Namespace,
    harness: HarnessUseCases,
    working_dir: str,
    out: TextIO,
    section: str | None,
    allow_existing: bool,
    setup: OrchestrationSetup | None = None,
) -> int:
    _require_interactive(args)
    if getattr(args, "provider", None):
        raise ConfigValidationError(
            "'--provider' is not supported with the interview.",
            ("Finish the interview, then ask your coding agent to run 'orch handoff'.",),
        )
    root, scan = harness.resolve_target_root(working_dir)
    existing = harness.load_optional_profile(root) if allow_existing else None
    if section and existing is None:
        existing = harness.load_existing_profile(root)
    draft = harness.load_interview_draft(root) if getattr(args, "resume", False) and not section else None
    text = _choose_setup_text(args, existing)
    base_profile = existing or _build_starting_profile(scan, text)
    if setup is not None:
        base_profile = enable_orchestration(base_profile)
    if draft is not None:
        session = InterviewSession.from_draft_dict(base_profile, draft)
    else:
        session = InterviewSession(base_profile, section_filter=section, include_advanced=getattr(args, "advanced", False))
    save_cb = None if args.dry_run else (lambda d: harness.save_interview_draft(root, d))
    profile = run_interactive_interview(session, scan, on_save_draft=save_cb, text=text)
    if profile is None:
        raise TacticsError("INTERRUPTED", "Interview cancelled.", ExitCode.INTERRUPTED)
    mode = f"interview:{section}" if section else "interview"
    res = _apply_with_tty_confirmation(args, harness, root, scan, profile, mode, allow_existing, setup)
    if not args.dry_run and res.written:
        harness.clear_interview_draft(root)
    return _finish_guided_setup(args, harness, working_dir, res, text, out)


def _resolve_init_mode(args: argparse.Namespace) -> str | None:
    flags = (("defaults", args.defaults), ("interview", args.interview), ("preset", bool(args.preset)), ("manual", args.manual))
    chosen = [name for name, is_set in flags if is_set]
    if len(chosen) > 1:
        raise ConfigValidationError(f"Specify only one init mode, got: {', '.join(chosen)}.")
    return chosen[0] if chosen else None


def _prompt_required_init_mode(args: argparse.Namespace) -> str:
    if not _can_prompt(args):
        raise TacticsError(
            "NON_INTERACTIVE_MODE_REQUIRED",
            "Non-interactive init requires --defaults or --preset <name>.",
            ExitCode.INPUT_ERROR,
            ("Re-run with 'orch init --defaults --offline --non-interactive'.",),
        )
    return prompt_init_mode(_choose_setup_text(args))


def _collect_orchestration_setup(
    args: argparse.Namespace, harness: HarnessUseCases, working_dir: str
) -> OrchestrationSetup | None:
    """Gather explicit check commands, prompting only when the scan is not reliable."""
    if not args.with_orchestration:
        if args.check:
            raise ConfigValidationError("'--check' requires '--with-orchestration'.")
        return None
    if args.check:
        return OrchestrationSetup(tuple(parse_check_command(text) for text in args.check))
    _, scan = harness.resolve_target_root(working_dir)
    if ORCHESTRATOR_PATH in scan.existing_configs or has_reliable_checks(scan) or not _can_prompt(args):
        return OrchestrationSetup()
    suggested = tuple(fact.value for fact in select_check_facts(scan))
    return OrchestrationSetup(prompt_check_command(suggested, text=_choose_setup_text(args)))


def _has_existing_profile(harness: HarnessUseCases, working_dir: str) -> bool:
    root, _ = harness.resolve_target_root(working_dir)
    return harness.load_optional_profile(root) is not None


def handle_init(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch init` across defaults, interview, preset, manual, and TTY menu modes."""
    mode = _resolve_init_mode(args)
    if args.offline and args.provider:
        raise ConfigValidationError("Cannot combine '--offline' and '--provider'.")
    setup = _collect_orchestration_setup(args, harness, working_dir)
    if mode is None and setup is not None and _has_existing_profile(harness, working_dir):
        res = harness.regenerate_offline(
            working_dir, args.dry_run, args.force, args.provider, explicit_offline=args.offline, setup=setup
        )
        return _emit(args.json_output, "init", "ok", apply_result_to_dict(res), render_apply_result_text(res), out)
    mode = mode or _prompt_required_init_mode(args)
    if mode == "defaults":
        res = harness.init_defaults(working_dir, args.dry_run, args.force, args.provider, setup)
    elif mode == "preset":
        preset_name = args.preset
        if not preset_name:
            _require_interactive(args)
            preset_name = input("Preset name> ").strip()
        res = harness.init_preset(working_dir, preset_name, args.dry_run, args.force, args.provider, setup)
    else:
        return _run_interview_flow(args, harness, working_dir, out, None, allow_existing=False, setup=setup)
    chosen_text = getattr(args, "setup_text", None)
    if chosen_text is not None:
        return _finish_guided_setup(args, harness, working_dir, res, chosen_text, out)
    return _emit(args.json_output, "init", "ok", apply_result_to_dict(res), render_apply_result_text(res), out)


def handle_interview(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch interview [--section <name>] [--resume]`."""
    return _run_interview_flow(args, harness, working_dir, out, section=args.section, allow_existing=True)


def handle_validate(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch validate`."""
    res = harness.validate_project(working_dir)
    data = validation_result_to_dict(res)
    if not res.valid:
        err = ConfigValidationError("; ".join(res.errors))
        if args.json_output:
            print(dump_envelope(build_error_envelope("validate", err, data)), file=out)
        else:
            print(render_validation_text(res), file=out)
        return int(ExitCode.INPUT_ERROR)
    return _emit(args.json_output, "validate", "valid", data, render_validation_text(res), out)


def handle_regenerate(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch regenerate [--offline | --provider <name>] [--dry-run] [--force]`."""
    if args.offline and args.provider:
        raise ConfigValidationError("Cannot combine '--offline' and '--provider'.")
    res = harness.regenerate_offline(
        working_dir,
        dry_run=args.dry_run,
        force=args.force,
        provider=args.provider,
        explicit_offline=args.offline,
    )
    return _emit(args.json_output, "regenerate", "ok", apply_result_to_dict(res), render_apply_result_text(res), out)


def handle_handoff(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch handoff`: print the task for the user's own coding agent."""
    prompt = harness.build_handoff(working_dir)
    return _emit(args.json_output, "handoff", "ok", {"prompt": prompt}, prompt.rstrip("\n"), out)


def handle_integrate(
    args: argparse.Namespace, integration: IntegrationUseCases, working_dir: str, out: TextIO
) -> int:
    """Handle `orch integrate [claude|codex|gemini|skill] [--dry-run] [--remove] [--force]`."""
    targets = tuple(args.providers) if args.providers else ()
    res = integration.integrate(working_dir, targets, dry_run=args.dry_run, remove=args.remove, force=args.force)
    return _emit(args.json_output, "integrate", "ok", integration_result_to_dict(res), render_integration_text(res), out)


def handle_preset(args: argparse.Namespace, harness: HarnessUseCases, working_dir: str, out: TextIO) -> int:
    """Handle `orch preset save|list|show|export|import` with full --dry-run support."""
    action = getattr(args, "preset_action", None) or "list"
    if action == "list":
        names = harness.preset_list()
        return _emit(args.json_output, "preset list", "ok", {"presets": list(names)}, render_preset_list_text(names), out)
    if action == "save":
        saved, preset = harness.preset_save(working_dir, args.name, force=args.force, dry_run=args.dry_run)
        text = f"[dry-run] Would save preset '{preset.name}'." if args.dry_run else f"Saved preset '{preset.name}' to {saved}."
        return _emit(args.json_output, "preset save", "ok", {"path": saved, "name": preset.name, "dry_run": args.dry_run}, text, out)
    if action == "show":
        preset = harness.preset_show(args.name)
        return _emit(args.json_output, "preset show", "ok", preset_to_dict(preset), render_preset_show_text(preset), out)
    if action == "export":
        preset, content, written = harness.preset_export(args.name, output_path=args.output, force=args.force, dry_run=args.dry_run)
        data: dict[str, object] = {"preset": preset_to_dict(preset), "written_path": written, "dry_run": args.dry_run}
        text = f"[dry-run] Would export '{preset.name}'." if args.dry_run else (f"Exported '{preset.name}' to {written}." if written else content.rstrip("\n"))
        return _emit(args.json_output, "preset export", "ok", data, text, out)
    if action == "import":
        saved, preset = harness.preset_import(args.file, name=args.name, force=args.force, dry_run=args.dry_run)
        text = f"[dry-run] Would import preset '{preset.name}'." if args.dry_run else f"Imported preset '{preset.name}' to {saved}."
        return _emit(args.json_output, "preset import", "ok", {"path": saved, "name": preset.name, "dry_run": args.dry_run}, text, out)
    raise ConfigValidationError(f"Unknown preset action: {action}")
