"""Argument parser for Milestone 1 `orch` commands."""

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
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=default,
        help="Emit a single versioned JSON envelope on stdout.",
    )
    parser.add_argument(
        "--non-interactive",
        dest="non_interactive",
        action="store_true",
        default=default,
        help="Never prompt or wait for interactive input.",
    )
    parser.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        default=default,
        help="Preview changes without modifying files.",
    )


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

    doc_p = sub.add_parser("doctor", help="Check environment, providers, repo, and configurations.")
    _add_common_flags(doc_p, suppress_defaults=True)

    prov_p = sub.add_parser("providers", help="List detected local AI CLIs and capability status.")
    _add_common_flags(prov_p, suppress_defaults=True)

    cfg_p = sub.add_parser("config", help="Inspect or validate effective configuration.")
    _add_common_flags(cfg_p, suppress_defaults=True)
    cfg_sub = cfg_p.add_subparsers(dest="config_action")
    for action, help_text in (("show", "Show effective configuration."), ("validate", "Validate configs.")):
        p = cfg_sub.add_parser(action, help=help_text)
        _add_common_flags(p, suppress_defaults=True)

    ros_p = sub.add_parser("roster", help="Inspect or initialize ~/.config/orch/roster.toml.")
    _add_common_flags(ros_p, suppress_defaults=True)
    ros_sub = ros_p.add_subparsers(dest="roster_action")
    ros_init = ros_sub.add_parser("init", help="Initialize a single-tool roster.toml.")
    ros_init.add_argument("--tool", default=None, help="Explicit tool name (e.g., claude, codex).")
    ros_init.add_argument("--force", action="store_true", help="Overwrite existing roster.toml.")
    _add_common_flags(ros_init, suppress_defaults=True)
    return parser
