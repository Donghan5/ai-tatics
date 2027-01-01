"""Build the instructions that let the user's own coding agent finish the project harness."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ai_tactics.domain.harness import HARNESS_PATH, POLICY_BEGIN, POLICY_END
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.scan import ProjectScanReport


@dataclass(frozen=True)
class LaunchableAgent:
    """Coding agent whose interactive start with a first message was verified from its --help output."""

    name: str
    label: str
    prompt_flags: tuple[str, ...] = ()
    integration: str | None = None


# Verified: claude 2.1.358, codex-cli 0.180.0, agy 1.6.7. Gemini CLI is unverified and therefore absent.
LAUNCHABLE_AGENTS: tuple[LaunchableAgent, ...] = (
    LaunchableAgent("claude", "Claude Code", integration="claude"),
    LaunchableAgent("codex", "Codex", integration="codex"),
    LaunchableAgent("agy", "Antigravity", prompt_flags=("-i",)),
)


class HandoffOutcome(str, Enum):
    """State of the harness after an agent session ends."""

    COMPLETED = "completed"
    NOT_WRITTEN = "not_written"
    RULES_CHANGED = "rules_changed"


def build_launch_command(agent: LaunchableAgent, executable: str, prompt: str) -> tuple[str, ...]:
    """Build the argument array that opens an interactive session with the handoff as first message."""
    return (executable, *agent.prompt_flags, f"Please complete this task.\n\n{prompt}")


def _render_user_answers(profile: ProjectProfile) -> list[str]:
    context = profile.context
    answers = (
        ("What the project does", context.purpose),
        ("Mistakes AI agents make here", context.pitfalls),
        ("Areas that need extra care", context.sensitive_areas),
        ("When a task counts as done", context.done_criteria),
    )
    return [f"- {label}: {answer or '(not answered; find out from the code or ask)'}" for label, answer in answers]


def _render_scan_facts(scan: ProjectScanReport) -> list[str]:
    groups = (
        ("Languages", scan.languages),
        ("Build systems", scan.build_systems),
        ("Package managers", scan.package_managers),
        ("Test commands", scan.test_commands),
        ("Source locations", scan.source_globs),
    )
    lines = [
        f"- {label}: " + ", ".join(f"`{fact.value}` ({fact.confidence.value} confidence)" for fact in facts)
        for label, facts in groups
        if facts
    ]
    if scan.existing_instructions:
        lines.append(f"- Existing instruction files: {', '.join(f'`{path}`' for path in scan.existing_instructions)}")
    return [*lines, *(f"- Unclear: {note}" for note in scan.uncertainties)]


def _render_steps() -> list[str]:
    return [
        f"1. Read `{HARNESS_PATH}` and any existing instruction files listed above.",
        "2. Explore the repository: entry points, main modules, build and CI configuration, and a few typical tests. "
        "Do not open `.env*` files or credentials.",
        "3. Replace everything below the rules block with these sections, skipping any that would be empty:",
        "   - **Commands**: exact commands to set up, run, test, and lint.",
        "   - **Map**: what the important directories and files are for, and where new code belongs.",
        "   - **Patterns to follow**: conventions found in the code, each pointing to an example file.",
        "   - **Watch out**: non-obvious constraints and risky areas, including the user's answers above.",
        "4. Run the build, test, and lint commands you list if the rules block allows it. Mark any you could not verify.",
        "5. If something important can only come from the user, ask at most three short questions in plain language, "
        "each with a suggested answer. Do not assume technical knowledge.",
    ]


def render_handoff_prompt(profile: ProjectProfile, scan: ProjectScanReport) -> str:
    """Render the full task description for an external coding agent."""
    comm = profile.communication
    lines = [
        f"# Task: complete the AI harness for {profile.project.name}",
        "",
        f"Finish `{HARNESS_PATH}`, the single file that tells AI coding agents how to work in this repository.",
        "",
        "## What the user said",
        "",
        *_render_user_answers(profile),
        "",
        "## What an automatic scan found",
        "",
        *_render_scan_facts(scan),
        "",
        "## Steps",
        "",
        *_render_steps(),
        "",
        "## Requirements",
        "",
        f"- Do not change anything from `{POLICY_BEGIN}` through `{POLICY_END}`. `orch` owns that block.",
        f"- Edit only `{HARNESS_PATH}`. Point to existing instruction files instead of copying them, and report conflicts.",
        "- Include only what would change how an agent works here. Leave out generic advice such as \"write clean code\".",
        "- State only what you confirmed in the repository or heard from the user.",
        "- Keep your part under about 120 lines, with no secrets or personal paths.",
        f"- Write the file in `{comm.docs_language}` and talk to the user in `{comm.user_language}`.",
        "",
        "## Finish",
        "",
        "Run `orch validate`, then briefly tell the user what you wrote and what is still unverified. "
        "To make agents load the harness automatically, suggest `orch integrate claude` (or `codex`, `gemini`).",
    ]
    return "\n".join(lines) + "\n"
