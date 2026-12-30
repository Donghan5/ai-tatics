"""Interactive terminal driver for the deterministic Python interview."""

from __future__ import annotations

from typing import Callable

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.interview import (
    INTERVIEW_SECTIONS,
    InterviewSession,
    Question,
    parse_question_answer,
)
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.scan import ProjectScanReport

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


def _format_question(question: Question, default: object, step: int, total: int) -> str:
    header = f"[{step}/{total}] ({question.section}) {question.prompt}"
    lines = [header]
    if question.choices:
        opts = ", ".join(f"{i + 1}:{c}" for i, c in enumerate(question.choices))
        lines.append(f"  Options: {opts}")
    lines.append(f"  Default: {default!r}  (commands: :back, :skip, :review, :quit)")
    return "\n".join(lines)


def _render_review_summary(session: InterviewSession, output_fn: OutputFn) -> None:
    output_fn("\n--- Interview Summary ---")
    for sec in INTERVIEW_SECTIONS:
        pairs = ", ".join(f"{k}={v!r}" for k, v in session.answers[sec].items())
        output_fn(f"  [{sec}] {pairs}")
    output_fn("Enter 'confirm' to accept, 'edit <section>' to modify, or 'quit' to save draft:")


def _run_question_loop(
    session: InterviewSession,
    input_fn: InputFn,
    output_fn: OutputFn,
    only_section: str | None = None,
) -> bool:
    idx = session.index if only_section is None else 0
    while True:
        visible = tuple(q for q in session.visible_questions() if only_section is None or q.section == only_section)
        if idx >= len(visible):
            if only_section is None:
                session.index = len(visible)
            return True
        q = visible[idx]
        default = session.current_default(q)
        output_fn(_format_question(q, default, idx + 1, len(visible)))
        raw = input_fn("> ").strip()
        if raw == ":quit":
            if only_section is None:
                session.index = idx
            return False
        if raw == ":back":
            idx = max(0, idx - 1)
            continue
        if raw == ":review":
            if only_section is None:
                session.index = idx
            return True
        if raw == ":skip":
            idx = idx + 1 if q.optional else idx
            if not q.optional:
                output_fn("  This question is required; press Enter to accept default.")
            continue
        try:
            session.set_answer(q, parse_question_answer(q, raw, default))
        except ConfigValidationError as exc:
            output_fn(f"  Invalid input: {exc.message}")
            continue
        idx += 1


def _review_loop(
    session: InterviewSession,
    scan: ProjectScanReport | None,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> ProjectProfile | None:
    while True:
        _render_review_summary(session, output_fn)
        choice = input_fn("review> ").strip().lower()
        if choice in ("confirm", "y", "yes", ""):
            try:
                return session.build_profile(scan)
            except ConfigValidationError as exc:
                output_fn(f"  Validation error: {exc.message} — use 'edit <section>' to fix.")
                continue
        if choice in ("quit", "q", "cancel"):
            return None
        if choice.startswith("edit "):
            sec = choice.split(None, 1)[1].strip()
            if sec in INTERVIEW_SECTIONS:
                if not _run_question_loop(session, input_fn, output_fn, only_section=sec):
                    return None
            else:
                output_fn(f"  Unknown section '{sec}'. Valid: {', '.join(INTERVIEW_SECTIONS)}")
        else:
            output_fn("  Type 'confirm', 'edit <section>', or 'quit'.")


def run_interactive_interview(
    session: InterviewSession,
    scan: ProjectScanReport | None,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    on_save_draft: Callable[[dict[str, object]], None] | None = None,
) -> ProjectProfile | None:
    """Execute the interactive interview with review/edit loop and draft-save on cancel."""
    try:
        completed = _run_question_loop(session, input_fn, output_fn)
        profile = _review_loop(session, scan, input_fn, output_fn) if completed else None
        if profile is None and on_save_draft:
            on_save_draft(session.to_draft_dict())
        return profile
    except (KeyboardInterrupt, EOFError):
        if on_save_draft:
            on_save_draft(session.to_draft_dict())
        return None


def prompt_init_mode(input_fn: InputFn = input, output_fn: OutputFn = print) -> str:
    """Present the 4-mode initialization selection menu for interactive TTY use."""
    output_fn("Select AI Tactics initialization mode:")
    output_fn("  1. defaults   — Use recommended defaults from project scan")
    output_fn("  2. interview  — Run interactive Python interview")
    output_fn("  3. preset     — Apply a saved personal preset")
    output_fn("  4. manual     — Configure sections manually")
    mapping = {"1": "defaults", "2": "interview", "3": "preset", "4": "manual"}
    while True:
        choice = input_fn("mode [1-4]> ").strip().lower()
        if choice in mapping:
            return mapping[choice]
        if choice in mapping.values():
            return choice
        output_fn("Please enter 1, 2, 3, or 4.")


def confirm_diff_apply(diff_preview: str, input_fn: InputFn = input, output_fn: OutputFn = print) -> bool:
    """Show planned diff preview and require explicit interactive confirmation."""
    output_fn(diff_preview)
    ans = input_fn("Apply these changes? [y/N]> ").strip().lower()
    return ans in ("y", "yes")
