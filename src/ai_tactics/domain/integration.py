"""Pure domain rules for safe project integrations, managed sections, and SKILL.md (SPEC §15)."""

from __future__ import annotations

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.profile import ProjectProfile

MANAGED_BEGIN = "<!-- ai-tactics:begin -->"
MANAGED_END = "<!-- ai-tactics:end -->"
MANAGED_MARKER_ID = "ai-tactics"

INTEGRATION_TARGETS: dict[str, str] = {
    "claude": "CLAUDE.md",
    "codex": "AGENTS.md",
    "gemini": "GEMINI.md",
    "skill": ".tactics/SKILL.md",
}

PATH_TO_INTEGRATION: dict[str, str] = {path: key for key, path in INTEGRATION_TARGETS.items()}
INTEGRATION_ALLOWLIST = frozenset(INTEGRATION_TARGETS.values())


def resolve_integration_target(provider: str) -> tuple[str, str]:
    """Return normalized provider key and target relative path."""
    key = provider.strip().lower()
    if key not in INTEGRATION_TARGETS:
        valid = ", ".join(sorted(INTEGRATION_TARGETS))
        raise ConfigValidationError(f"Unsupported integration '{provider}'. Valid: {valid}.")
    return key, INTEGRATION_TARGETS[key]


def render_managed_section_body(profile: ProjectProfile) -> str:
    """Render concise deterministic pointer block referencing .tactics/ harness rules."""
    lines = [
        "## AI Tactics Project Harness",
        "",
        f"This repository uses **AI Tactics** (`orch`) for `{profile.project.name}`.",
        "Read and follow the mandatory policy blocks in `.tactics/` before making changes:",
        "",
        "- `.tactics/profile.json` — Canonical project preferences and policy boundaries",
        "- `.tactics/architecture.md` — Architecture style and dependency direction",
        "- `.tactics/clean-code.md` — Coding standards and complexity limits",
        "- `.tactics/testing.md` — Verification and testing requirements",
        "- `.tactics/permissions.md` — Protected paths and autonomy restrictions",
        "- `.tactics/workflow.md` — Planning, review formation, and communication preferences",
        "",
        "Run `orch validate --json` to verify configuration integrity.",
    ]
    return "\n".join(lines)


def _detect_newline(text: str | None) -> str:
    if text and "\r\n" in text:
        return "\r\n"
    return "\n"


def _wrap_managed_block(body: str, newline: str = "\n") -> str:
    normalized = body.strip().replace("\r\n", "\n").replace("\n", newline)
    return f"{MANAGED_BEGIN}{newline}{normalized}{newline}{MANAGED_END}{newline}"


def _find_managed_bounds(text: str) -> tuple[int, int] | None:
    begin_count = text.count(MANAGED_BEGIN)
    end_count = text.count(MANAGED_END)
    if begin_count == 0 and end_count == 0:
        return None
    if begin_count != 1 or end_count != 1:
        raise ConfigValidationError("Malformed or duplicate ai-tactics managed section markers.")
    start = text.index(MANAGED_BEGIN)
    stop = text.index(MANAGED_END)
    if stop < start:
        raise ConfigValidationError("Malformed ai-tactics managed section: end marker precedes begin marker.")
    end_pos = stop + len(MANAGED_END)
    if text[end_pos : end_pos + 2] == "\r\n":
        end_pos += 2
    elif text[end_pos : end_pos + 1] == "\n":
        end_pos += 1
    return start, end_pos


def extract_managed_block(text: str) -> str | None:
    """Return the exact managed section text if present, or None."""
    bounds = _find_managed_bounds(text)
    if bounds is None:
        return None
    start, end_pos = bounds
    return text[start:end_pos]


def upsert_managed_section(existing_text: str | None, body: str) -> tuple[str, str]:
    """Idempotently insert or replace the managed section while preserving user content and CRLF."""
    nl = _detect_newline(existing_text)
    block = _wrap_managed_block(body, newline=nl)
    if existing_text is None or not existing_text:
        return block, block
    bounds = _find_managed_bounds(existing_text)
    if bounds is not None:
        start, end_pos = bounds
        updated = existing_text[:start] + block + existing_text[end_pos:]
        return updated, block
    if existing_text.endswith(nl + nl):
        sep = ""
    elif existing_text.endswith(nl):
        sep = nl
    else:
        sep = nl + nl
    return existing_text + sep + block, block


def remove_managed_section(existing_text: str) -> str | None:
    """Remove only the ai-tactics managed section, preserving surrounding user edits and newlines."""
    bounds = _find_managed_bounds(existing_text)
    if bounds is None:
        return existing_text
    nl = _detect_newline(existing_text)
    start, end_pos = bounds
    before, after = existing_text[:start], existing_text[end_pos:]
    if not before and not after:
        return None
    if before.endswith(nl + nl) and not after:
        before = before[: -len(nl)]
    elif before.endswith(nl) and after.startswith(nl):
        after = after[len(nl) :]
    return before + after


def render_skill_md(profile: ProjectProfile) -> str:
    """Render provider-neutral SKILL.md for agent-native invocation of `orch`."""
    return (
        f"# AI Tactics Agent Skill — {profile.project.name}\n\n"
        "Use `orch` with `--json --non-interactive` when assisting developers with this repository.\n\n"
        "## Supported Natural-Language Requests\n\n"
        "- *\"Initialize AI Tactics for this project.\"* → `orch init --defaults --offline --json --non-interactive`\n"
        "- *\"Update my coding preferences.\"* → `orch interview --section coding` (interactive TTY required)\n"
        "- *\"Regenerate the project harness.\"* → `orch regenerate --offline --dry-run --json` then `orch regenerate --offline --json`\n"
        "- *\"Apply my personal development preset.\"* → `orch init --preset personal --offline --json --non-interactive`\n"
        "- *\"Validate project harness configuration.\"* → `orch validate --json` / `orch doctor --json`\n\n"
        "## Safety & Authority Boundaries\n\n"
        "- Always inspect `--dry-run --json` output before applying harness changes.\n"
        "- Never invoke `orch` recursively from inside a worker session.\n"
        "- External AI agents never inherit human-only approval, merge, push, or deployment permissions.\n"
    )
