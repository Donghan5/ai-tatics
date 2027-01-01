"""Interactive terminal driver for the deterministic Python interview."""

from __future__ import annotations

from typing import Callable

from ai_tactics.application.harness_use_cases import HarnessApplyResult
from ai_tactics.cli.interview_text import (
    ENGLISH,
    SETUP_TEXTS,
    SetupText,
    describe_answer,
    describe_invalid_answer,
    localize_question,
)
from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.handoff import HandoffOutcome, LaunchableAgent
from ai_tactics.domain.interview import (
    INTERVIEW_SECTIONS,
    InterviewSession,
    Question,
    QuestionKind,
    parse_question_answer,
)
from ai_tactics.domain.orchestrator_template import parse_check_command
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.scan import ProjectScanReport

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


def _format_question(question: Question, default: object, step: int, total: int, text: SetupText) -> str:
    shown = localize_question(question, text)
    lines = [f"\n[{step}/{total}] {shown.prompt}"]
    labels = shown.choice_labels or shown.choices
    for number, (choice, label) in enumerate(zip(shown.choices, labels), start=1):
        lines.append(f"  {number}) {label}{f'  {text.default_marker}' if choice == default else ''}")
    if shown.example:
        lines.append(f"  {text.example.format(shown.example)}")
    if default == "" or default == []:
        lines.append(f"  {text.enter_skips}")
    elif default not in shown.choices:
        lines.append(f"  {text.enter_keeps.format(describe_answer(shown, default, text))}")
    if shown.kind == QuestionKind.BOOLEAN:
        lines.append(f"  {text.yes_no_hint}")
    elif shown.allow_none:
        lines.append(f"  {text.no_limit_hint}")
    return "\n".join(lines)


def _render_review_summary(session: InterviewSession, text: SetupText, output_fn: OutputFn) -> None:
    output_fn(text.review_title)
    for number, question in enumerate(session.visible_questions(), start=1):
        shown = localize_question(question, text)
        answer = describe_answer(shown, session.current_default(question), text)
        output_fn(f"  {number}. {shown.prompt}\n     -> {answer}")
    output_fn(text.review_help)


def _try_set_answer(
    session: InterviewSession, question: Question, raw: str, text: SetupText, output_fn: OutputFn
) -> bool:
    try:
        session.set_answer(question, parse_question_answer(question, raw, session.current_default(question)))
    except ConfigValidationError as exc:
        output_fn(f"  {describe_invalid_answer(question, exc.message, text)}")
        return False
    return True


def _run_question_loop(
    session: InterviewSession,
    input_fn: InputFn,
    output_fn: OutputFn,
    text: SetupText,
    only_section: str | None = None,
) -> bool:
    idx = session.index if only_section is None else 0
    while True:
        visible = tuple(q for q in session.visible_questions() if only_section is None or q.section == only_section)
        if only_section is None:
            session.index = min(idx, len(visible))
        if idx >= len(visible):
            return True
        question = visible[idx]
        output_fn(_format_question(question, session.current_default(question), idx + 1, len(visible), text))
        raw = input_fn("> ").strip()
        if raw == ":quit":
            return False
        if raw == ":review":
            return True
        if raw == ":back":
            idx = max(0, idx - 1)
        elif raw == ":skip" or _try_set_answer(session, question, raw, text, output_fn):
            idx += 1


def _edit_numbered_answer(
    session: InterviewSession, number: int, input_fn: InputFn, output_fn: OutputFn, text: SetupText
) -> None:
    visible = session.visible_questions()
    if not 1 <= number <= len(visible):
        output_fn(f"  {text.pick_number.format(len(visible))}")
        return
    question = visible[number - 1]
    while True:
        output_fn(_format_question(question, session.current_default(question), number, len(visible), text))
        raw = input_fn("> ").strip()
        if raw.startswith(":") or _try_set_answer(session, question, raw, text, output_fn):
            return


def _edit_answers(
    session: InterviewSession, target: str, input_fn: InputFn, output_fn: OutputFn, text: SetupText
) -> bool:
    """Edit one answer by number or a whole section by name; return False when the user quits."""
    if target.isascii() and target.isdigit():
        _edit_numbered_answer(session, int(target), input_fn, output_fn, text)
        return True
    if target in INTERVIEW_SECTIONS:
        return _run_question_loop(session, input_fn, output_fn, text, only_section=target)
    output_fn(f"  {text.unknown_edit.format(target)}")
    return True


def _review_loop(
    session: InterviewSession,
    scan: ProjectScanReport | None,
    input_fn: InputFn,
    output_fn: OutputFn,
    text: SetupText,
) -> ProjectProfile | None:
    while True:
        _render_review_summary(session, text, output_fn)
        choice = input_fn("review> ").strip().lower()
        if choice in ("confirm", "y", "yes", ""):
            try:
                return session.build_profile(scan)
            except ConfigValidationError as exc:
                output_fn(f"  {text.answers_conflict.format(exc.message)}")
        elif choice in ("quit", "q", "cancel"):
            return None
        elif choice.startswith("edit "):
            if not _edit_answers(session, choice.split(None, 1)[1].strip(), input_fn, output_fn, text):
                return None
        else:
            output_fn(f"  {text.review_retry}")


def run_interactive_interview(
    session: InterviewSession,
    scan: ProjectScanReport | None,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    on_save_draft: Callable[[dict[str, object]], None] | None = None,
    text: SetupText = ENGLISH,
) -> ProjectProfile | None:
    """Execute the interactive interview with review/edit loop and draft-save on cancel."""
    try:
        output_fn(text.intro)
        completed = _run_question_loop(session, input_fn, output_fn, text)
        profile = _review_loop(session, scan, input_fn, output_fn, text) if completed else None
        if profile is None and on_save_draft:
            on_save_draft(session.to_draft_dict())
        return profile
    except (KeyboardInterrupt, EOFError):
        if on_save_draft:
            on_save_draft(session.to_draft_dict())
        return None


def prompt_setup_language(default: str, input_fn: InputFn = input, output_fn: OutputFn = print) -> SetupText:
    """Ask which language to use for setup; Enter accepts the detected default."""
    languages = {"1": "ko", "2": "en", "ko": "ko", "en": "en", "": default}
    output_fn("언어를 고르세요 / Choose a language")
    for number, code, label in (("1", "ko", "한국어"), ("2", "en", "English")):
        output_fn(f"  {number}) {label}{'  <- Enter' if code == default else ''}")
    while True:
        choice = input_fn("> ").strip().lower()
        if choice in languages:
            return SETUP_TEXTS[languages[choice]]
        output_fn("  1 / 2")


def prompt_init_mode(text: SetupText = ENGLISH, input_fn: InputFn = input, output_fn: OutputFn = print) -> str:
    """Present the 4-mode initialization selection menu for interactive TTY use."""
    output_fn(text.mode_menu)
    mapping = {"1": "defaults", "2": "interview", "3": "preset", "4": "manual"}
    while True:
        choice = input_fn("> ").strip().lower()
        if choice in mapping:
            return mapping[choice]
        if choice in mapping.values():
            return choice
        output_fn(f"  {text.mode_retry}")


def prompt_check_command(
    suggested: tuple[str, ...], input_fn: InputFn = input, output_fn: OutputFn = print, text: SetupText = ENGLISH
) -> tuple[tuple[str, ...], ...]:
    """Ask for the check command when the scan could not infer one reliably."""
    output_fn(text.check_intro)
    if suggested:
        output_fn(f"  {text.check_suggestion.format(' ; '.join(suggested))}")
    while True:
        raw = input_fn("> ").strip()
        try:
            return tuple(parse_check_command(command) for command in ((raw,) if raw else suggested or ("",)))
        except ConfigValidationError as exc:
            output_fn(f"  {exc.message}")


def _render_save_summary(preview: HarnessApplyResult, text: SetupText) -> str:
    lines = [text.save_title]
    for diff in preview.diffs:
        if diff.status != "unchanged":
            purpose = text.file_purposes.get(diff.path)
            status = text.file_statuses.get(diff.status, diff.status)
            lines.append(f"  - {diff.path} ({status}){f': {purpose}' if purpose else ''}")
    if preview.manual_edits:
        lines.append(f"  {text.save_overwrites.format(', '.join(preview.manual_edits))}")
    return "\n".join([*lines, *(f"  {note}" for note in preview.notes)])


def confirm_save(
    preview: HarnessApplyResult, text: SetupText = ENGLISH, input_fn: InputFn = input, output_fn: OutputFn = print
) -> bool:
    """Summarize planned files in plain words and require an explicit answer; details are on request."""
    output_fn(_render_save_summary(preview, text))
    while True:
        answer = input_fn(text.save_prompt).strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        if answer == "d":
            details = [d.unified_diff for d in preview.diffs if d.unified_diff and not d.path.endswith(".json")]
            output_fn("\n".join(details))
        else:
            output_fn(f"  {text.save_retry}")


def prompt_agent_launch(
    agents: tuple[LaunchableAgent, ...], text: SetupText, input_fn: InputFn = input, output_fn: OutputFn = print
) -> LaunchableAgent | None:
    """Ask which installed agent to open; Enter means later, so nothing starts by accident."""
    output_fn(text.launch_question)
    for number, label in enumerate((*(agent.label for agent in agents), text.launch_later), start=1):
        output_fn(f"  {number}) {label}{f'  {text.default_marker}' if number > len(agents) else ''}")
    while True:
        choice = input_fn("> ").strip()
        if choice in ("", str(len(agents) + 1)):
            return None
        if choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(agents):
            return agents[int(choice) - 1]
        output_fn(f"  {text.pick_number.format(len(agents) + 1)}")


def render_handoff_outcome(outcome: HandoffOutcome, agent: LaunchableAgent, text: SetupText) -> str:
    """Explain what the agent left behind and the one remaining step."""
    lines = [text.launch_outcomes[outcome]]
    if outcome == HandoffOutcome.NOT_WRITTEN:
        lines.append(text.handoff_steps)
    elif outcome == HandoffOutcome.COMPLETED and agent.integration:
        lines.append(text.integrate_step.format(agent.integration))
    return "\n".join(lines)


def render_orchestration_steps(res: HarnessApplyResult, text: SetupText) -> str:
    """Return the extra steps needed after creating orchestrator.toml, or an empty string."""
    is_new = any(diff.path == "orchestrator.toml" and diff.status == "create" for diff in res.diffs)
    return text.orchestration_steps if is_new else ""
