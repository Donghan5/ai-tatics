"""Argument parser for `orch` Milestone 1 & 2 commands."""

from __future__ import annotations

import argparse
from typing import NoReturn

from ai_tactics.domain.errors import ExitCode, TacticsError


class OrchArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises TacticsError on CLI usage errors."""

    def error(self, message: str) -> NoReturn:
        raise TacticsError("INVALID_ARGUMENTS", message, ExitCode.INPUT_ERROR)


def _add_common_flags(parser: argparse.ArgumentParser, suppress_defaults: bool) -> None:
    default = argparse.SUPPRESS if suppress_defaults else False
    parser.add_argument("--json", dest="json_output", action="store_true", default=default, help="Emit versioned JSON envelope on stdout.")
    parser.add_argument("--non-interactive", dest="non_interactive", action="store_true", default=default, help="Never prompt for input.")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", default=default, help="Preview changes without modifying files.")


def _add_m1_subparsers(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    for name, help_text in (("doctor", "Check environment, providers, repo, and configs."), ("providers", "List local AI CLIs.")):
        _add_common_flags(sub.add_parser(name, help=help_text), suppress_defaults=True)
    cfg_p = sub.add_parser("config", help="Inspect or validate effective configuration.")
    _add_common_flags(cfg_p, suppress_defaults=True)
    cfg_sub = cfg_p.add_subparsers(dest="config_action")
    for action, help_text in (("show", "Show effective configuration."), ("validate", "Validate configs.")):
        _add_common_flags(cfg_sub.add_parser(action, help=help_text), suppress_defaults=True)
    ros_p = sub.add_parser("roster", help="Inspect or initialize ~/.config/orch/roster.toml.")
    _add_common_flags(ros_p, suppress_defaults=True)
    ros_init = ros_p.add_subparsers(dest="roster_action").add_parser("init", help="Initialize a single-tool roster.toml.")
    ros_init.add_argument("--tool", default=None, help="Explicit tool name (e.g., claude, codex).")
    ros_init.add_argument("--force", action="store_true", help="Overwrite existing roster.toml.")
    _add_common_flags(ros_init, suppress_defaults=True)


def _add_preset_subparsers(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    preset_p = sub.add_parser("preset", help="Manage portable personal development presets.")
    _add_common_flags(preset_p, suppress_defaults=True)
    psub = preset_p.add_subparsers(dest="preset_action")
    _add_common_flags(psub.add_parser("list", help="List saved presets."), suppress_defaults=True)
    p_save = psub.add_parser("save", help="Save current project profile as a portable preset.")
    p_save.add_argument("name", help="Preset name.")
    p_save.add_argument("--force", action="store_true", help="Overwrite existing preset.")
    _add_common_flags(p_save, suppress_defaults=True)
    p_show = psub.add_parser("show", help="Display a saved preset.")
    p_show.add_argument("name", help="Preset name.")
    _add_common_flags(p_show, suppress_defaults=True)
    p_exp = psub.add_parser("export", help="Export a portable preset to stdout or file.")
    p_exp.add_argument("name", help="Preset name.")
    p_exp.add_argument("-o", "--output", default=None, help="Destination file path.")
    p_exp.add_argument("--force", action="store_true", help="Overwrite destination file.")
    _add_common_flags(p_exp, suppress_defaults=True)
    p_imp = psub.add_parser("import", help="Import a portable preset from a JSON file.")
    p_imp.add_argument("file", help="Source preset JSON file.")
    p_imp.add_argument("--name", default=None, help="Override imported preset name.")
    p_imp.add_argument("--force", action="store_true", help="Overwrite existing preset.")
    _add_common_flags(p_imp, suppress_defaults=True)


def _add_init_subparser(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    init_p = sub.add_parser("init", help="Scan project, build profile, and generate harness.")
    init_p.add_argument("--defaults", action="store_true", help="Use recommended defaults from scanner.")
    init_p.add_argument("--interview", action="store_true", help="Run interactive Python interview.")
    init_p.add_argument("--preset", default=None, help="Apply a saved personal preset.")
    init_p.add_argument("--manual", action="store_true", help="Configure settings manually.")
    init_p.add_argument("--offline", action="store_true", help="Use deterministic offline templates.")
    init_p.add_argument("--provider", default=None, help="Approved AI provider name from providers.toml.")
    init_p.add_argument("--resume", action="store_true", help="Resume saved interview draft.")
    init_p.add_argument("--advanced", action="store_true", help="Include advanced interview questions.")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing profile or manual edits.")
    init_p.add_argument(
        "--with-orchestration", action="store_true",
        help="Enable orchestration and create orchestrator.toml (never overwrites an existing one).",
    )
    init_p.add_argument(
        "--check", action="append", default=[], metavar="COMMAND",
        help="Check command for orchestrator.toml (repeatable; requires --with-orchestration).",
    )
    _add_common_flags(init_p, suppress_defaults=True)


def _add_m2_subparsers(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    _add_init_subparser(sub)
    int_p = sub.add_parser("interview", help="Run full or single-section profile interview.")
    int_p.add_argument("--section", default=None, help="Update a single profile section.")
    int_p.add_argument("--resume", action="store_true", help="Resume saved interview draft.")
    int_p.add_argument("--advanced", action="store_true", help="Include advanced interview questions.")
    int_p.add_argument("--force", action="store_true", help="Overwrite manually edited artifacts.")
    _add_common_flags(int_p, suppress_defaults=True)

    _add_common_flags(sub.add_parser("validate", help="Validate profile.json, orchestrator.toml, and manifest."), suppress_defaults=True)

    reg_p = sub.add_parser("regenerate", help="Regenerate derived harness artifacts from profile.json.")
    reg_p.add_argument("--offline", action="store_true", help="Regenerate using offline templates.")
    reg_p.add_argument("--provider", default=None, help="Approved AI provider name from providers.toml.")
    reg_p.add_argument("--force", action="store_true", help="Overwrite manually edited artifacts.")
    _add_common_flags(reg_p, suppress_defaults=True)

    hand_p = sub.add_parser("handoff", help="Print instructions for your coding agent to complete the harness.")
    _add_common_flags(hand_p, suppress_defaults=True)

    intg_p = sub.add_parser("integrate", help="Opt-in managed section or SKILL.md integration.")
    intg_p.add_argument("providers", nargs="*", help="Target(s): claude, codex, gemini, skill.")
    intg_p.add_argument("--remove", action="store_true", help="Remove only AI Tactics-owned sections.")
    intg_p.add_argument("--force", action="store_true", help="Overwrite or remove modified managed sections.")
    _add_common_flags(intg_p, suppress_defaults=True)
    _add_preset_subparsers(sub)


def _add_m4_subparsers(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    run_p = sub.add_parser("run", help="Run tactical multi-agent orchestration workflow.")
    run_p.add_argument("--task", default=None, help="Task description text.")
    run_p.add_argument("-f", "--file", default=None, help="Read task from file or '-' for stdin.")
    run_p.add_argument("--from-head", action="store_true", help="Ignore uncommitted changes and branch from HEAD.")
    _add_common_flags(run_p, suppress_defaults=True)

    _add_common_flags(sub.add_parser("status", help="List tactical orchestration runs."), suppress_defaults=True)

    show_p = sub.add_parser("show", help="Inspect a tactical orchestration run.")
    show_p.add_argument("run_id", help="Run identifier.")
    _add_common_flags(show_p, suppress_defaults=True)

    res_p = sub.add_parser("resume", help="Resume a paused run or request bounded follow-up.")
    res_p.add_argument("run_id", help="Run identifier.")
    res_p.add_argument("-m", "--message", default=None, help="Human answer or follow-up instruction.")
    _add_common_flags(res_p, suppress_defaults=True)

    rev_p = sub.add_parser("review", help="Re-run missing/invalid review slots on unchanged verified tree.")
    rev_p.add_argument("run_id", help="Run identifier.")
    _add_common_flags(rev_p, suppress_defaults=True)

    app_p = sub.add_parser("approve", help="Commit verified tree to orch/<id> after human review.")
    app_p.add_argument("run_id", help="Run identifier.")
    app_p.add_argument("-m", "--message", required=True, help="Approval commit reason.")
    app_p.add_argument("--accept-finding", action="append", default=[], help="Exception: <slot>:<id>[=<reason>].")
    app_p.add_argument("--reason", action="append", default=[], help="Reason paired with --accept-finding.")
    _add_common_flags(app_p, suppress_defaults=True)

    rej_p = sub.add_parser("reject", help="Reject run while preserving worktree.")
    rej_p.add_argument("run_id", help="Run identifier.")
    rej_p.add_argument("-m", "--message", required=True, help="Rejection reason.")
    _add_common_flags(rej_p, suppress_defaults=True)

    cln_p = sub.add_parser("clean", help="Remove worktree for a finished run.")
    cln_p.add_argument("run_id", help="Run identifier.")
    cln_p.add_argument("--force", action="store_true", help="Clean even if run is active.")
    _add_common_flags(cln_p, suppress_defaults=True)


def _add_m5_subparsers(sub: argparse._SubParsersAction[OrchArgumentParser]) -> None:
    hist_p = sub.add_parser("history", help="Inspect local tactical execution history or judge findings.")
    hist_p.add_argument("--limit", type=int, default=20, help="Maximum entries to show (default: 20).")
    hist_p.add_argument("--status", choices=["committed", "rejected", "failed"], default=None, help="Filter by status.")
    _add_common_flags(hist_p, suppress_defaults=True)
    hist_sub = hist_p.add_subparsers(dest="history_action")
    judge_p = hist_sub.add_parser("judge", help="Record a human-confirmed verdict for a review finding.")
    judge_p.add_argument("run_id", help="Run identifier.")
    judge_p.add_argument("finding_ref", help="Finding reference in '<slot_id>:<finding_id>' format.")
    judge_p.add_argument("--verdict", choices=["valid", "false_positive"], required=True, help="Human-confirmed verdict.")
    _add_common_flags(judge_p, suppress_defaults=True)

    rep_p = sub.add_parser("report", help="Display tactical effectiveness and workflow comparison report.")
    rep_p.add_argument("--compare", action="store_true", help="Include workflow comparison breakdown in text output.")
    _add_common_flags(rep_p, suppress_defaults=True)


def build_parser() -> OrchArgumentParser:
    """Create the top-level CLI parser for `orch`."""
    parser = OrchArgumentParser(
        prog="orch",
        description="AI Tactics — Personalized AI Harness Builder & Tactical Multi-Agent Orchestrator.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", dest="show_version", action="store_true", help="Show version and exit.")
    _add_common_flags(parser, suppress_defaults=False)
    sub = parser.add_subparsers(dest="command")
    _add_m1_subparsers(sub)
    _add_m2_subparsers(sub)
    _add_m4_subparsers(sub)
    _add_m5_subparsers(sub)
    return parser
