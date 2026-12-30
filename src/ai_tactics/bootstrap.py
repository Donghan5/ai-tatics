"""Composition root wiring concrete adapters to application use cases and CLI."""

from __future__ import annotations

import os
import sys

from ai_tactics.adapters.ai_harness_provider import SubprocessHarnessProviderAdapter
from ai_tactics.adapters.artifact_store import HarnessStoreAdapter
from ai_tactics.adapters.clock import SystemClockAdapter
from ai_tactics.adapters.draft_store import DraftStoreAdapter
from ai_tactics.adapters.preset_store import PresetStoreAdapter
from ai_tactics.adapters.project_scanner import ProjectScannerAdapter
from ai_tactics.adapters.provider_detector import ProviderDetectorAdapter
from ai_tactics.adapters.system_info import SystemInfoAdapter
from ai_tactics.adapters.toml_config_store import TomlConfigStoreAdapter
from ai_tactics.application.harness_use_cases import HarnessUseCases
from ai_tactics.application.integration_use_cases import IntegrationUseCases
from ai_tactics.application.use_cases import FoundationUseCases
from ai_tactics.cli.handler import execute_cli


def build_use_cases() -> tuple[FoundationUseCases, HarnessUseCases, IntegrationUseCases]:
    """Construct Milestone 1–3 use cases with concrete standard-library adapters."""
    scanner = ProjectScannerAdapter()
    config_store = TomlConfigStoreAdapter()
    harness_store = HarnessStoreAdapter()
    clock = SystemClockAdapter()
    foundation = FoundationUseCases(
        system_info=SystemInfoAdapter(),
        scanner=scanner,
        provider_detector=ProviderDetectorAdapter(),
        config_store=config_store,
    )
    harness = HarnessUseCases(
        scanner=scanner,
        config_store=config_store,
        harness_store=harness_store,
        preset_store=PresetStoreAdapter(),
        draft_store=DraftStoreAdapter(),
        clock=clock,
        ai_provider=SubprocessHarnessProviderAdapter(),
    )
    integration = IntegrationUseCases(
        scanner=scanner,
        config_store=config_store,
        harness_store=harness_store,
        clock=clock,
    )
    return foundation, harness, integration


def run_cli(argv: list[str] | None = None) -> int:
    """Entry point invoked by __main__.py."""
    args = sys.argv[1:] if argv is None else argv
    try:
        cwd: str | None = os.getcwd()
    except OSError:
        cwd = None
    foundation, harness, integration = build_use_cases()
    is_worker = os.environ.get("AI_TACTICS_WORKER_SESSION") == "1"
    return execute_cli(args, foundation, cwd, harness=harness, integration=integration, is_worker_session=is_worker)
