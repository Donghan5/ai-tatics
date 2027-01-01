"""Pure Python interview definitions, conditional logic, and session state."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.profile import (
    MAX_CONTEXT_CHARS,
    ProjectProfile,
    assert_no_secrets_or_personal_paths,
    build_default_profile,
    parse_profile,
    profile_to_dict,
)
from ai_tactics.domain.scan import ProjectScanReport

INTERVIEW_SECTIONS: tuple[str, ...] = (
    "context",
    "philosophy",
    "coding",
    "architecture",
    "workflow",
    "permissions",
    "communication",
)


class QuestionKind(str, Enum):
    SINGLE_CHOICE = "single_choice"
    MULTI_CHOICE = "multi_choice"
    BOOLEAN = "boolean"
    INTEGER = "integer"
    TEXT = "text"


@dataclass(frozen=True)
class Question:
    """Single deterministic interview question with optional condition."""

    qid: str
    section: str
    field: str
    prompt: str
    kind: QuestionKind
    choices: tuple[str, ...] = ()
    choice_labels: tuple[str, ...] = ()
    example: str = ""
    optional: bool = False
    advanced: bool = False
    min_val: int | None = None
    max_val: int | None = None
    allow_none: bool = False
    condition: Callable[[dict[str, dict[str, object]]], bool] | None = None


def _is_orchestration_enabled(answers: dict[str, dict[str, object]]) -> bool:
    return bool(answers.get("workflow", {}).get("orchestration_enabled", False))


def _is_custom_priority(answers: dict[str, dict[str, object]]) -> bool:
    return answers.get("philosophy", {}).get("priority") == "custom"


def _is_not_existing_arch(answers: dict[str, dict[str, object]]) -> bool:
    return answers.get("architecture", {}).get("style") != "existing"


def _context_questions() -> tuple[Question, ...]:
    return (
        Question("ctx.purpose", "context", "purpose", "What does this project do?", QuestionKind.TEXT, optional=True,
                 example="A booking site for small hair salons"),
        Question("ctx.pitfalls", "context", "pitfalls", "What does AI often get wrong in this project?", QuestionKind.TEXT,
                 optional=True, example="It rewrites files I did not ask it to touch"),
        Question("ctx.sensitive", "context", "sensitive_areas", "Is there anything AI should check with you before changing?",
                 QuestionKind.TEXT, optional=True, example="Payments, login, customer data"),
        Question("ctx.done", "context", "done_criteria", "How do you know a task is finished?", QuestionKind.TEXT,
                 optional=True, example="It runs without errors and I can see the change on screen"),
    )


def _preference_questions() -> tuple[Question, ...]:
    return (
        Question("phil.priority", "philosophy", "priority", "What matters most to you?", QuestionKind.SINGLE_CHOICE,
                 ("maintainability", "speed", "reliability", "learning", "code_quality", "balanced", "custom"),
                 ("Easy to change later", "Getting it working quickly", "Not breaking", "Learning as I go",
                  "Clean, polished code", "A balance of everything", "Something else (I'll describe it)")),
        Question("phil.custom", "philosophy", "custom_priorities", "Describe your priorities, separated by commas.",
                 QuestionKind.MULTI_CHOICE, optional=True, condition=_is_custom_priority),
        Question("code.testing", "coding", "testing_requirement", "Should AI write automated tests for its changes?",
                 QuestionKind.SINGLE_CHOICE, ("required", "recommended", "optional"),
                 ("Yes, always", "When it makes sense", "Only if I ask")),
        Question("perm.deps", "permissions", "install_dependencies", "May AI install new packages without asking?", QuestionKind.BOOLEAN),
        Question("perm.push", "permissions", "git_push", "May AI upload (git push) your code without asking?", QuestionKind.BOOLEAN),
        Question("comm.user_lang", "communication", "user_language", "Which language should AI use with you?", QuestionKind.TEXT,
                 example="en, ko, ja"),
        Question("comm.depth", "communication", "explanation_depth", "How much should AI explain?", QuestionKind.SINGLE_CHOICE,
                 ("concise", "balanced", "detailed"),
                 ("Just the essentials", "The main decisions", "Step by step, I'm new to this")),
        Question("wf.orch", "workflow", "orchestration_enabled",
                 "Set up several AIs to check each other's work? (advanced; you can add this later)", QuestionKind.BOOLEAN),
        Question("wf.formation", "workflow", "formation", "How many AI reviewers should check each change?",
                 QuestionKind.SINGLE_CHOICE, ("double_center_back", "single_reviewer", "checks_only"),
                 ("Two, working separately (safest)", "One (uses fewer AI calls)", "None, only automated tests"),
                 condition=_is_orchestration_enabled),
    )


def _advanced_questions() -> tuple[Question, ...]:
    return (
        Question("phil.strictness", "philosophy", "strictness", "How strictly should AI follow the rules?",
                 QuestionKind.SINGLE_CHOICE, ("balanced", "strict", "relaxed"),
                 ("Normally", "No exceptions without asking", "Loosely, as guidance"), advanced=True),
        Question("code.max_fn", "coding", "max_function_lines", "Maximum lines per function?",
                 QuestionKind.INTEGER, optional=True, advanced=True, min_val=10, max_val=500, allow_none=True),
        Question("code.max_params", "coding", "max_parameters", "Maximum parameters per function?",
                 QuestionKind.INTEGER, optional=True, advanced=True, min_val=1, max_val=20, allow_none=True),
        Question("code.types", "coding", "type_annotations", "Type annotations?", QuestionKind.SINGLE_CHOICE,
                 ("recommended", "required", "optional", "none"),
                 ("Where the surrounding code uses them", "Always", "Up to the AI", "No rule"), advanced=True),
        Question("arch.style", "architecture", "style", "How should code be organized?", QuestionKind.SINGLE_CHOICE,
                 ("existing", "clean", "hexagonal", "layered", "modular_monolith", "custom"),
                 ("Keep the current structure", "Clean Architecture", "Hexagonal (ports and adapters)", "Layered",
                  "Modular monolith", "Custom"), advanced=True),
        Question("arch.dep", "architecture", "dependency_direction", "Which way may dependencies point?",
                 QuestionKind.SINGLE_CHOICE, ("inward", "layered", "unconstrained"),
                 ("Inward, toward core logic", "Down, to lower layers", "No rule"), advanced=True,
                 condition=_is_not_existing_arch),
        Question("wf.fix", "workflow", "max_fix_cycles", "How many times may AI retry a failed change?", QuestionKind.INTEGER,
                 advanced=True, min_val=0, max_val=10, condition=_is_orchestration_enabled),
        Question("wf.dbg", "workflow", "debugger_escalation", "Call in a separate debugging AI when tests keep failing?",
                 QuestionKind.BOOLEAN, advanced=True, condition=_is_orchestration_enabled),
        Question("perm.env", "permissions", "modify_environment", "May AI change environment (.env) files?", QuestionKind.BOOLEAN,
                 advanced=True),
        Question("comm.learning", "communication", "learning_mode", "Should AI teach unfamiliar concepts as it works?",
                 QuestionKind.BOOLEAN, advanced=True),
    )


def build_question_catalog() -> tuple[Question, ...]:
    """Return every question; only plain-language, non-advanced ones are asked by default."""
    return _context_questions() + _preference_questions() + _advanced_questions()


def _parse_integer_answer(question: Question, text: str) -> int | None:
    if question.allow_none and text.lower() in ("none", "null", "unlimited"):
        return None
    if not text.isascii():
        raise ConfigValidationError("Please enter a whole number, such as 3.")
    try:
        val = int(text)
    except ValueError as exc:
        raise ConfigValidationError("Please enter a whole number, such as 3.") from exc
    if question.min_val is not None and val < question.min_val:
        raise ConfigValidationError(f"Value must be >= {question.min_val}.")
    if question.max_val is not None and val > question.max_val:
        raise ConfigValidationError(f"Value must be <= {question.max_val}.")
    return val


def _parse_text_answer(question: Question, text: str) -> str:
    if question.optional and text.lower() in ("none", "-"):
        return ""
    cleaned = text.replace("`", "'")
    if len(cleaned) > MAX_CONTEXT_CHARS:
        raise ConfigValidationError(f"Please keep the answer under {MAX_CONTEXT_CHARS} characters.")
    assert_no_secrets_or_personal_paths(cleaned, "your answer")
    return cleaned


def parse_question_answer(question: Question, raw_input: str, current_default: object) -> object:
    """Parse and validate a raw user text response for a given Question."""
    text = raw_input.strip()
    if not text:
        return current_default
    if question.kind == QuestionKind.BOOLEAN:
        low = text.lower()
        if low in ("y", "yes", "true", "1"):
            return True
        if low in ("n", "no", "false", "0"):
            return False
        raise ConfigValidationError("Please answer yes/no (y/n).")
    if question.kind == QuestionKind.SINGLE_CHOICE:
        if text.isdigit() and 1 <= int(text) <= len(question.choices):
            return question.choices[int(text) - 1]
        if text in question.choices:
            return text
        raise ConfigValidationError(f"Please type a number from 1 to {len(question.choices)}.")
    if question.kind == QuestionKind.INTEGER:
        return _parse_integer_answer(question, text)
    if question.kind == QuestionKind.MULTI_CHOICE:
        return [part.strip() for part in text.split(",") if part.strip()]
    return _parse_text_answer(question, text)


class InterviewSession:
    """Pure stateful session managing answers, navigation, conditional visibility, and drafts."""

    def __init__(
        self,
        base_profile: ProjectProfile,
        section_filter: str | None = None,
        include_advanced: bool = False,
    ) -> None:
        if section_filter is not None and section_filter not in INTERVIEW_SECTIONS:
            raise ConfigValidationError(
                f"Unknown interview section '{section_filter}'. Valid: {', '.join(INTERVIEW_SECTIONS)}"
            )
        self._base_dict = profile_to_dict(base_profile)
        self._section_filter = section_filter
        self._include_advanced = include_advanced
        self._catalog = build_question_catalog()
        self.answers: dict[str, dict[str, object]] = {
            sec: dict(self._base_dict[sec])  # type: ignore[arg-type]
            for sec in INTERVIEW_SECTIONS
        }
        self.index = 0

    def visible_questions(self) -> tuple[Question, ...]:
        """Return currently active questions honoring section filter, advanced flag, and conditions."""
        result: list[Question] = []
        for q in self._catalog:
            if self._section_filter and q.section != self._section_filter:
                continue
            if q.advanced and not (self._include_advanced or self._section_filter):
                continue
            if q.condition is not None and not q.condition(self.answers):
                continue
            result.append(q)
        return tuple(result)

    def current_default(self, question: Question) -> object:
        return self.answers[question.section].get(question.field)

    def set_answer(self, question: Question, value: object) -> None:
        self.answers[question.section][question.field] = value
        if question.section == "workflow" and question.field == "formation":
            rev_map = {"double_center_back": 2, "single_reviewer": 1, "checks_only": 0}
            if isinstance(value, str) and value in rev_map:
                self.answers["workflow"]["independent_reviewers"] = rev_map[value]

    def build_profile(self, scan: ProjectScanReport | None = None) -> ProjectProfile:
        """Assemble and strictly validate the final ProjectProfile without mutating untouched sections."""
        merged = dict(self._base_dict)
        for sec in INTERVIEW_SECTIONS:
            merged[sec] = dict(self.answers[sec])
        proj = dict(merged["project"])  # type: ignore[arg-type]
        orig_style = self._base_dict["architecture"]["style"]  # type: ignore[index]
        new_style = self.answers["architecture"]["style"]
        if new_style != orig_style:
            proj["architecture"] = new_style
            proj["preserve_existing_architecture"] = new_style == "existing"
        merged["project"] = proj
        if scan is not None and not proj.get("languages"):
            proj["languages"] = [f.value for f in scan.languages]
        return parse_profile(merged)

    def to_draft_dict(self) -> dict[str, object]:
        return {
            "section_filter": self._section_filter,
            "include_advanced": self._include_advanced,
            "index": self.index,
            "answers": self.answers,
        }

    @classmethod
    def from_draft_dict(cls, base_profile: ProjectProfile, draft: dict[str, object]) -> InterviewSession:
        session = cls(
            base_profile,
            section_filter=draft.get("section_filter") if isinstance(draft.get("section_filter"), str) else None,
            include_advanced=bool(draft.get("include_advanced", False)),
        )
        raw_answers = draft.get("answers")
        if isinstance(raw_answers, dict):
            for sec in INTERVIEW_SECTIONS:
                if isinstance(raw_answers.get(sec), dict):
                    session.answers[sec].update(raw_answers[sec])
        idx = draft.get("index", 0)
        if type(idx) is int and idx >= 0:
            session.index = idx
        return session


def create_default_session(
    scan: ProjectScanReport, section_filter: str | None = None, include_advanced: bool = False
) -> InterviewSession:
    """Create a fresh InterviewSession pre-populated from scanner defaults."""
    return InterviewSession(build_default_profile(scan), section_filter, include_advanced)
