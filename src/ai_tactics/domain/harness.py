"""Deterministic offline harness template renderer and unified diff builder."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from ai_tactics.domain.harness_rules import render_harness_rules
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.scan import DetectedFact, ProjectScanReport

HARNESS_PATH = ".tactics/harness.md"
ALLOWED_HARNESS_PATHS = frozenset({HARNESS_PATH})
# Five-file layout written by earlier versions; still readable so `orch regenerate` can retire it.
LEGACY_HARNESS_PATHS = frozenset({
    ".tactics/architecture.md",
    ".tactics/clean-code.md",
    ".tactics/workflow.md",
    ".tactics/testing.md",
    ".tactics/permissions.md",
})


@dataclass(frozen=True)
class PlannedArtifact:
    """Single planned file change (content=None represents explicit deletion)."""

    path: str
    content: str | None
    is_customized: bool = False


@dataclass(frozen=True)
class FileDiff:
    """Unified diff preview for one planned file change."""

    path: str
    status: str  # "create", "update", "delete", "unchanged"
    unified_diff: str


POLICY_BEGIN = "<!-- ai-tactics:policy:begin -->"
POLICY_END = "<!-- ai-tactics:policy:end -->"


def _find_policy_bounds(text: str) -> tuple[int, int] | None:
    if text.count(POLICY_BEGIN) != 1 or text.count(POLICY_END) != 1:
        return None
    start, stop = text.index(POLICY_BEGIN), text.index(POLICY_END)
    return (start, stop + len(POLICY_END)) if start < stop else None


def extract_policy_block(text: str) -> str:
    """Return the single orch-owned rules block, or an empty string if it is missing or malformed."""
    bounds = _find_policy_bounds(text)
    return text[bounds[0] : bounds[1]] + "\n" if bounds else ""


def replace_policy_block(text: str, block: str) -> str:
    """Swap the rules block while keeping every other character of the document."""
    bounds = _find_policy_bounds(text)
    if bounds is None:
        return text
    return text[: bounds[0]] + block.rstrip("\n") + text[bounds[1] :]


def has_same_guide(left: str, right: str) -> bool:
    """Return whether two harness documents match outside the rules block."""
    return replace_policy_block(left, "") == replace_policy_block(right, "")


def _render_fact_line(label: str, facts: tuple[DetectedFact, ...]) -> list[str]:
    values = ", ".join(dict.fromkeys(f"`{fact.value}`" for fact in facts))
    return [f"- {label}: {values}"] if values else []


def _render_project_guide(scan: ProjectScanReport | None) -> str:
    lines = [
        "## Project guide",
        "",
        "_Draft from an automatic scan. Ask your coding agent to run `orch handoff` and complete this part._",
        "",
    ]
    if scan is not None:
        lines += _render_fact_line("Languages", scan.languages)
        lines += _render_fact_line("Build and package tools", (*scan.build_systems, *scan.package_managers))
        lines += _render_fact_line("Test tools", scan.test_frameworks)
        lines += _render_fact_line("Source locations", scan.source_globs)
        if scan.existing_instructions:
            lines.append(f"- Also read: {', '.join(f'`{path}`' for path in scan.existing_instructions)}")
    return "\n".join(lines).rstrip() + "\n"


def render_offline_harness(
    profile: ProjectProfile,
    scan: ProjectScanReport | None = None,
    orch: OrchestratorConfig | None = None,
) -> tuple[PlannedArtifact, ...]:
    """Deterministically render the single harness document from a validated profile."""
    rules = "\n".join(render_harness_rules(profile, scan, orch))
    content = (
        f"# Project Harness — {profile.project.name}\n\n"
        f"{POLICY_BEGIN}\n{rules}\n{POLICY_END}\n\n"
        f"{_render_project_guide(scan)}"
    )
    return (PlannedArtifact(HARNESS_PATH, content),)


def compute_file_diffs(
    planned: tuple[PlannedArtifact, ...],
    existing: dict[str, str | None],
) -> tuple[FileDiff, ...]:
    """Compute unified diffs for planned creates, updates, and deletions."""
    diffs: list[FileDiff] = []
    for item in planned:
        old_text = existing.get(item.path)
        if item.content is None:
            if old_text is None:
                diffs.append(FileDiff(item.path, "unchanged", ""))
            else:
                diff_lines = difflib.unified_diff(
                    old_text.splitlines(keepends=True), [], fromfile=f"a/{item.path}", tofile="/dev/null"
                )
                diffs.append(FileDiff(item.path, "delete", "".join(diff_lines)))
        elif old_text is None:
            diff_lines = difflib.unified_diff(
                [], item.content.splitlines(keepends=True), fromfile="/dev/null", tofile=f"b/{item.path}"
            )
            diffs.append(FileDiff(item.path, "create", "".join(diff_lines)))
        elif old_text == item.content:
            diffs.append(FileDiff(item.path, "unchanged", ""))
        else:
            diff_lines = difflib.unified_diff(
                old_text.splitlines(keepends=True),
                item.content.splitlines(keepends=True),
                fromfile=f"a/{item.path}",
                tofile=f"b/{item.path}",
            )
            diffs.append(FileDiff(item.path, "update", "".join(diff_lines)))
    return tuple(diffs)
