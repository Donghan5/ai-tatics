"""Composition root wiring concrete adapters to application use cases and CLI."""

from __future__ import annotations

import os
import sys

from ai_tactics.adapters.project_scanner import ProjectScannerAdapter
from ai_tactics.adapters.provider_detector import ProviderDetectorAdapter
from ai_tactics.adapters.system_info import SystemInfoAdapter
from ai_tactics.adapters.toml_config_store import TomlConfigStoreAdapter
from ai_tactics.application.use_cases import FoundationUseCases
from ai_tactics.cli.handler import execute_cli


def build_use_cases() -> FoundationUseCases:
    """Construct FoundationUseCases with concrete standard-library adapters."""
    return FoundationUseCases(
        system_info=SystemInfoAdapter(),
        scanner=ProjectScannerAdapter(),
        provider_detector=ProviderDetectorAdapter(),
        config_store=TomlConfigStoreAdapter(),
    )


def run_cli(argv: list[str] | None = None) -> int:
    """Entry point invoked by __main__.py."""
    args = sys.argv[1:] if argv is None else argv
    try:
        cwd: str | None = os.getcwd()
    except OSError:
        cwd = None
    return execute_cli(args, build_use_cases(), cwd)
