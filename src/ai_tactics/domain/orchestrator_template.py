"""Derive and render a starter orchestrator.toml from scanner facts and a validated profile."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, replace

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.profile import ProjectProfile, parse_profile, profile_to_dict
from ai_tactics.domain.project_config import (
    ORCHESTRATOR_SCHEMA_VERSION,
    OrchestratorConfig,
    ReviewSlot,
)
from ai_tactics.domain.roster import quote_toml_string
from ai_tactics.domain.scan import Confidence, DetectedFact, ProjectScanReport

ORCHESTRATOR_PATH = "orchestrator.toml"
CHECKS_TIMEOUT_SECONDS = 600
AGENT_TIMEOUT_SECONDS = 1800
REPEAT_FAILURES = 2

STANDARD_SLOTS: tuple[ReviewSlot, ...] = (
    ReviewSlot("correctness", "requirements, edge cases, regressions, test coverage"),
    ReviewSlot("reliability", "failure recovery, data integrity, permissions, concurrency, resource lifetimes"),
)
BASE_PROTECTED_PATHS: tuple[str, ...] = (
    ORCHESTRATOR_PATH, ".tactics/**", "AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/**",
)
DEFAULT_SOURCE_GLOBS: tuple[str, ...] = ("src/**",)
TEST_DIRECTORY_GLOBS: tuple[str, ...] = ("tests/**", "test/**")
JS_TEST_GLOBS: tuple[str, ...] = ("**/*.test.*", "**/*.spec.*", "**/__tests__/**")
LANGUAGE_TEST_GLOBS: dict[str, tuple[str, ...]] = {
    "python": ("**/test_*.py", "**/*_test.py", "**/conftest.py"),
    "go": ("**/*_test.go",),
    "javascript": JS_TEST_GLOBS,
    "typescript": JS_TEST_GLOBS,
}
SHELL_OPERATORS = frozenset({"&&", "||", "|", ";", "&", ">", ">>", "<", "2>&1"})
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


@dataclass(frozen=True)
class OrchestrationSetup:
    """Explicit user input for orchestrator.toml generation (empty means infer from the scan)."""

    check_commands: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class OrchestratorDraft:
    """Derived execution policy plus notes the user should review before committing it."""

    config: OrchestratorConfig
    notes: tuple[str, ...]


def parse_check_command(text: str) -> tuple[str, ...]:
    """Split one check command into a shell-free argument array."""
    if CONTROL_CHARS.search(text):
        raise ConfigValidationError("Check command must not contain control characters.")
    try:
        args = tuple(shlex.split(text))
    except ValueError as exc:
        raise ConfigValidationError(f"Invalid check command {text!r}: {exc}.") from exc
    if not args or not all(args):
        raise ConfigValidationError("Check command must not be empty or contain empty arguments.")
    has_operator = any(arg in SHELL_OPERATORS or arg.endswith(";") for arg in args)
    if has_operator or ENV_ASSIGNMENT.match(args[0]):
        raise ConfigValidationError(
            f"Check command {text!r} uses shell syntax, but checks run without a shell. "
            "Pass each command separately or wrap them in a script."
        )
    return args


def select_check_facts(scan: ProjectScanReport) -> tuple[DetectedFact, ...]:
    """Prefer the project's own `make test` entry point over the runners it usually wraps."""
    make_facts = tuple(fact for fact in scan.test_commands if fact.value == "make test")
    return make_facts or scan.test_commands


def has_reliable_checks(scan: ProjectScanReport) -> bool:
    """Return whether check commands were inferred with high confidence."""
    facts = select_check_facts(scan)
    return bool(facts) and all(fact.confidence == Confidence.HIGH for fact in facts)


def enable_orchestration(profile: ProjectProfile) -> ProjectProfile:
    """Return a revalidated profile with tactical orchestration turned on."""
    enabled = replace(profile, workflow=replace(profile.workflow, orchestration_enabled=True))
    return parse_profile(profile_to_dict(enabled))


def _resolve_checks(
    scan: ProjectScanReport, setup: OrchestrationSetup
) -> tuple[tuple[tuple[str, ...], ...], tuple[str, ...]]:
    if setup.check_commands:
        return setup.check_commands, ()
    facts = select_check_facts(scan)
    if not facts:
        raise ConfigValidationError(
            "No test command could be inferred for orchestrator.toml.",
            ("Re-run with '--check \"<command>\"' (repeatable).",),
        )
    notes = tuple(
        f"Check command '{fact.value}' was inferred with {fact.confidence.value} confidence; verify it."
        for fact in facts
        if fact.confidence != Confidence.HIGH
    )
    return tuple(parse_check_command(fact.value) for fact in facts), notes


def _resolve_allowed_paths(scan: ProjectScanReport) -> tuple[tuple[str, ...], tuple[str, ...]]:
    detected = tuple(fact.value for fact in scan.source_globs)
    notes = () if detected else ("No source files detected; [paths].allowed uses src/** and tests/** placeholders.",)
    allowed = detected or DEFAULT_SOURCE_GLOBS
    if not any(glob in allowed for glob in TEST_DIRECTORY_GLOBS):
        allowed = (*allowed, "tests/**")
    return allowed, notes


def _resolve_protected_paths(profile: ProjectProfile, scan: ProjectScanReport) -> tuple[str, ...]:
    manifests = [path for fact in (*scan.build_systems, *scan.package_managers) for path in fact.evidence]
    if "go.mod" in manifests:
        manifests.append("go.sum")
    return tuple(dict.fromkeys((*BASE_PROTECTED_PATHS, *manifests, *profile.permissions.protected_paths)))


def _resolve_test_globs(scan: ProjectScanReport) -> tuple[str, ...]:
    by_language = [glob for fact in scan.languages for glob in LANGUAGE_TEST_GLOBS.get(fact.value, ())]
    return tuple(dict.fromkeys((*TEST_DIRECTORY_GLOBS, *by_language)))


def _resolve_review_slots(reviewer_count: int) -> tuple[tuple[ReviewSlot, ...], tuple[str, ...]]:
    extra = tuple(
        ReviewSlot(f"reviewer_{number}", "overall correctness, security, and maintainability")
        for number in range(len(STANDARD_SLOTS) + 1, reviewer_count + 1)
    )
    notes = tuple(f"Add a '{slot.slot_id}' role to ~/.config/orch/roster.toml." for slot in extra)
    return (*STANDARD_SLOTS[:reviewer_count], *extra), notes


def _find_dependency_notes(scan: ProjectScanReport) -> tuple[str, ...]:
    if not any(fact.value == "node" for fact in scan.build_systems):
        return ()
    return ("Checks run in a clean copy without node_modules; make sure they can resolve dependencies there.",)


def build_orchestrator_draft(
    profile: ProjectProfile, scan: ProjectScanReport, setup: OrchestrationSetup
) -> OrchestratorDraft:
    """Combine scanner facts, profile policy, and defaults into a starter execution policy."""
    checks, check_notes = _resolve_checks(scan, setup)
    allowed, path_notes = _resolve_allowed_paths(scan)
    slots, slot_notes = _resolve_review_slots(profile.workflow.independent_reviewers)
    config = OrchestratorConfig(
        schema_version=ORCHESTRATOR_SCHEMA_VERSION,
        diversity="prefer_distinct",
        review_slots=slots,
        setup_commands=(),
        check_commands=checks,
        checks_timeout_seconds=CHECKS_TIMEOUT_SECONDS,
        allowed_paths=allowed,
        protected_paths=_resolve_protected_paths(profile, scan),
        existing_tests=_resolve_test_globs(scan),
        max_fix_cycles=profile.workflow.max_fix_cycles,
        max_debugger_calls=1 if profile.workflow.debugger_escalation else 0,
        repeat_failures=REPEAT_FAILURES,
        agent_timeout_seconds=AGENT_TIMEOUT_SECONDS,
    )
    return OrchestratorDraft(config, (*check_notes, *path_notes, *slot_notes, *_find_dependency_notes(scan)))


def _render_string_array(values: tuple[str, ...]) -> str:
    return "[" + ", ".join(quote_toml_string(value) for value in values) + "]"


def _render_multiline_array(key: str, rendered_items: list[str]) -> list[str]:
    if not rendered_items:
        return [f"{key} = []"]
    return [f"{key} = [", *(f"    {item}," for item in rendered_items), "]"]


def _render_review_lines(config: OrchestratorConfig) -> list[str]:
    lines = ["[review]", f"diversity = {quote_toml_string(config.diversity)}", ""]
    for slot in config.review_slots:
        lines.extend([
            "[[review.slots]]",
            f"id = {quote_toml_string(slot.slot_id)}",
            f"focus = {quote_toml_string(slot.focus)}",
            "",
        ])
    return lines


def render_orchestrator_toml(config: OrchestratorConfig) -> str:
    """Deterministically render an OrchestratorConfig as commented, committable TOML."""
    lines = [
        "# AI Tactics execution policy. Yours to edit; orch never overwrites this file.",
        f"schema_version = {config.schema_version}",
        "",
        *_render_review_lines(config),
        "[setup]",
        *_render_multiline_array("commands", [_render_string_array(cmd) for cmd in config.setup_commands]),
        "",
        "[checks]",
        "# Argument arrays, run without a shell. Every command must pass.",
        *_render_multiline_array("commands", [_render_string_array(cmd) for cmd in config.check_commands]),
        f"timeout_seconds = {config.checks_timeout_seconds}",
        "",
        "[paths]",
        "# Agents may only change allowed paths; protected paths always win.",
        *_render_multiline_array("allowed", [quote_toml_string(path) for path in config.allowed_paths]),
        *_render_multiline_array("protected", [quote_toml_string(path) for path in config.protected_paths]),
        "# Matching tests that already exist cannot be modified or deleted; new ones may be added.",
        *_render_multiline_array("existing_tests", [quote_toml_string(path) for path in config.existing_tests]),
        "",
        "[limits]",
        f"max_fix_cycles = {config.max_fix_cycles}",
        f"max_debugger_calls = {config.max_debugger_calls}",
        f"repeat_failures = {config.repeat_failures}",
        f"agent_timeout_seconds = {config.agent_timeout_seconds}",
    ]
    return "\n".join(lines) + "\n"
