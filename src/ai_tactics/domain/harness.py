"""Deterministic offline harness template renderer and unified diff builder."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.scan import ProjectScanReport

ALLOWED_HARNESS_PATHS = frozenset({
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


@dataclass(frozen=True)
class FileDiff:
    """Unified diff preview for one planned file change."""

    path: str
    status: str  # "create", "update", "delete", "unchanged"
    unified_diff: str


def _policy_block(lines: list[str]) -> str:
    body = "\n".join(lines)
    return f"<!-- ai-tactics:policy:begin -->\n{body}\n<!-- ai-tactics:policy:end -->\n"


def extract_policy_block(rendered_md: str) -> str:
    """Extract the deterministic mandatory policy block from a rendered offline document."""
    begin = "<!-- ai-tactics:policy:begin -->"
    end = "<!-- ai-tactics:policy:end -->"
    start = rendered_md.find(begin)
    stop = rendered_md.find(end)
    if start == -1 or stop == -1 or stop < start:
        return ""
    return rendered_md[start : stop + len(end)] + "\n"


def _render_architecture_md(profile: ProjectProfile) -> str:
    arch = profile.architecture
    preserve = profile.project.preserve_existing_architecture
    policy = _policy_block([
        f"- Architecture style: `{arch.style}`",
        f"- Preserve existing architecture: `{str(preserve).lower()}`",
        f"- Dependency direction: `{arch.dependency_direction}`",
        f"- Principles: {', '.join(f'`{p}`' for p in arch.principles) or 'none'}",
        f"- Separation of concerns: `{str(arch.separation_of_concerns).lower()}`",
    ])
    rule = (
        "- Preserve existing module boundaries unless architectural refactoring is explicitly requested.\n"
        if preserve
        else f"- Align module boundaries toward `{arch.style}` architecture.\n"
    )
    return (
        f"# Architecture Guidelines — {profile.project.name}\n\n"
        f"{policy}\n"
        "## Guidance\n\n"
        f"- Follow the `{arch.style}` architecture with `{arch.dependency_direction}` dependencies.\n"
        f"{rule}"
    )


def _render_clean_code_md(profile: ProjectProfile) -> str:
    c = profile.coding
    fn_limit = str(c.max_function_lines) if c.max_function_lines is not None else "unlimited"
    param_limit = str(c.max_parameters) if c.max_parameters is not None else "unlimited"
    local_limit = str(c.max_local_variables) if c.max_local_variables is not None else "unlimited"
    policy = _policy_block([
        f"- Priority: `{profile.philosophy.priority}` (strictness: `{profile.philosophy.strictness}`)",
        f"- Max function lines: `{fn_limit}`",
        f"- Max parameters: `{param_limit}`",
        f"- Max local variables: `{local_limit}`",
        f"- Type annotations: `{c.type_annotations}`",
        f"- Error handling: `{c.error_handling}`",
        f"- Documentation policy: `{c.documentation_policy}`",
    ])
    return (
        f"# Clean Code Standards — {profile.project.name}\n\n"
        f"{policy}\n"
        "## Conventions\n\n"
        f"- Descriptive naming: `{str(c.descriptive_naming).lower()}`\n"
        f"- Minimal meaningful comments: `{str(c.minimal_comments).lower()}`\n"
        f"- Prefer early returns: `{str(c.early_return).lower()}`\n"
    )


def _render_testing_md(
    profile: ProjectProfile, scan: ProjectScanReport | None, orch: OrchestratorConfig | None = None
) -> str:
    if orch is not None and orch.check_commands:
        cmds = [" ".join(c) for c in orch.check_commands]
        label = "Configured check commands"
    else:
        cmds = [f.value for f in scan.test_commands] if scan else []
        label = "Detected test commands"
    cmd_str = ", ".join(f"`{cmd}`" for cmd in cmds) if cmds else "not auto-detected (configure explicitly)"
    policy = _policy_block([
        f"- Testing requirement: `{profile.coding.testing_requirement}`",
        f"- Automated testing gate: `{str(profile.workflow.automated_testing).lower()}`",
        f"- {label}: {cmd_str}",
    ])
    return (
        f"# Testing Policy — {profile.project.name}\n\n"
        f"{policy}\n"
        "## Verification Rules\n\n"
        "- Cover both happy paths and failure modes for new or modified behavior.\n"
        "- Do not weaken or delete existing tests to make checks pass.\n"
    )


def _render_permissions_md(profile: ProjectProfile, orch: OrchestratorConfig | None = None) -> str:
    p = profile.permissions
    merged_protected = list(p.protected_paths)
    if orch is not None:
        merged_protected.extend(orch.protected_paths)
    protected = ", ".join(f"`{path}`" for path in dict.fromkeys(merged_protected)) or "none"
    policy = _policy_block([
        f"- Protected paths: {protected}",
        f"- Modify environment / `.env*`: `{str(p.modify_environment).lower()}`",
        f"- Modify database: `{str(p.modify_database).lower()}`",
        f"- Install dependencies: `{str(p.install_dependencies).lower()}`",
        f"- Network access: `{str(p.network_access).lower()}`",
        f"- Git push: `{str(p.git_push).lower()}`",
        f"- Deploy: `{str(p.deploy).lower()}`",
        f"- Human approval required: `{str(p.human_approval).lower()}`",
    ])
    return (
        f"# Permissions & Safety — {profile.project.name}\n\n"
        f"{policy}\n"
        "## Enforcement\n\n"
        "- Mandatory permission boundaries are enforced deterministically by `orch`.\n"
    )


def _render_workflow_md(profile: ProjectProfile) -> str:
    w = profile.workflow
    comm = profile.communication
    custom = ", ".join(f"`{c}`" for c in profile.philosophy.custom_priorities)
    lines = [
        f"- Orchestration enabled: `{str(w.orchestration_enabled).lower()}`",
        f"- Planning required: `{str(w.planning_required).lower()}`",
        f"- Formation: `{w.formation}` (independent reviewers: `{w.independent_reviewers}`)",
        f"- Max fix cycles: `{w.max_fix_cycles}`",
        f"- Debugger escalation: `{str(w.debugger_escalation).lower()}`",
        f"- Communication: user=`{comm.user_language}`, docs=`{comm.docs_language}`, depth=`{comm.explanation_depth}`, progress=`{comm.progress_reporting}`, learning=`{str(comm.learning_mode).lower()}`, review=`{comm.review_verbosity}`",
    ]
    if custom:
        lines.append(f"- Custom priorities: {custom}")
    policy = _policy_block(lines)
    return (
        f"# Development Workflow — {profile.project.name}\n\n"
        f"{policy}\n"
        "## Process\n\n"
        "- Follow the configured planning, verification, and review formation before final approval.\n"
    )


def render_offline_harness(
    profile: ProjectProfile,
    scan: ProjectScanReport | None = None,
    orch: OrchestratorConfig | None = None,
) -> tuple[PlannedArtifact, ...]:
    """Deterministically render offline .tactics/*.md documents from a validated profile."""
    return (
        PlannedArtifact(".tactics/architecture.md", _render_architecture_md(profile)),
        PlannedArtifact(".tactics/clean-code.md", _render_clean_code_md(profile)),
        PlannedArtifact(".tactics/testing.md", _render_testing_md(profile, scan, orch)),
        PlannedArtifact(".tactics/permissions.md", _render_permissions_md(profile, orch)),
        PlannedArtifact(".tactics/workflow.md", _render_workflow_md(profile)),
    )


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
