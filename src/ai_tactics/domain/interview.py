"""Pure Python interview definitions, conditional logic, and session state."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.profile import (
    ProjectProfile,
    build_default_profile,
    parse_profile,
    profile_to_dict,
)
from ai_tactics.domain.scan import ProjectScanReport

INTERVIEW_SECTIONS: tuple[str, ...] = (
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


def _core_questions() -> tuple[Question, ...]:
    return (
        Question("phil.priority", "philosophy", "priority", "Primary development priority?", QuestionKind.SINGLE_CHOICE,
                 ("maintainability", "code_quality", "speed", "reliability", "learning", "balanced", "custom")),
        Question("phil.strictness", "philosophy", "strictness", "Engineering strictness level?", QuestionKind.SINGLE_CHOICE,
                 ("balanced", "strict", "relaxed")),
        Question("phil.custom", "philosophy", "custom_priorities", "Custom priorities (comma-separated)?", QuestionKind.MULTI_CHOICE,
                 optional=True, condition=_is_custom_priority),
        Question("code.max_fn", "coding", "max_function_lines", "Max lines per function (or 'none' for unlimited)?",
                 QuestionKind.INTEGER, optional=True, min_val=10, max_val=500, allow_none=True),
        Question("code.max_params", "coding", "max_parameters", "Max parameters per function (or 'none')?",
                 QuestionKind.INTEGER, optional=True, min_val=1, max_val=20, allow_none=True),
        Question("code.types", "coding", "type_annotations", "Type annotation policy?", QuestionKind.SINGLE_CHOICE,
                 ("recommended", "required", "optional", "none")),
        Question("code.testing", "coding", "testing_requirement", "Testing requirement?", QuestionKind.SINGLE_CHOICE,
                 ("required", "recommended", "optional")),
        Question("arch.style", "architecture", "style", "Target architecture style ('existing' preserves current)?",
                 QuestionKind.SINGLE_CHOICE, ("existing", "clean", "hexagonal", "layered", "modular_monolith", "custom")),
        Question("arch.dep", "architecture", "dependency_direction", "Dependency direction?", QuestionKind.SINGLE_CHOICE,
                 ("inward", "layered", "unconstrained"), condition=_is_not_existing_arch),
    )


def _workflow_and_safety_questions() -> tuple[Question, ...]:
    return (
        Question("wf.orch", "workflow", "orchestration_enabled", "Enable Tactical Multi-Agent Orchestration?", QuestionKind.BOOLEAN),
        Question("wf.formation", "workflow", "formation", "Review formation?", QuestionKind.SINGLE_CHOICE,
                 ("double_center_back", "single_reviewer", "custom", "checks_only"), condition=_is_orchestration_enabled),
        Question("wf.fix", "workflow", "max_fix_cycles", "Max automated fix cycles?", QuestionKind.INTEGER,
                 min_val=0, max_val=10, condition=_is_orchestration_enabled),
        Question("wf.dbg", "workflow", "debugger_escalation", "Enable debugger escalation on repeated test failures?",
                 QuestionKind.BOOLEAN, advanced=True, condition=_is_orchestration_enabled),
        Question("perm.env", "permissions", "modify_environment", "Allow modifying environment / .env files?", QuestionKind.BOOLEAN),
        Question("perm.deps", "permissions", "install_dependencies", "Allow installing dependencies automatically?", QuestionKind.BOOLEAN),
        Question("perm.push", "permissions", "git_push", "Allow automatic git push?", QuestionKind.BOOLEAN),
        Question("comm.user_lang", "communication", "user_language", "Preferred communication language (e.g. en, ko)?", QuestionKind.TEXT),
        Question("comm.depth", "communication", "explanation_depth", "Code explanation depth?", QuestionKind.SINGLE_CHOICE,
                 ("concise", "balanced", "detailed")),
        Question("comm.learning", "communication", "learning_mode", "Enable learning-oriented explanations?", QuestionKind.BOOLEAN, advanced=True),
    )


def build_question_catalog() -> tuple[Question, ...]:
    """Return the complete ordered interview question catalog."""
    return _core_questions() + _workflow_and_safety_questions()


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
        raise ConfigValidationError(f"Choose one of: {', '.join(question.choices)}")
    if question.kind == QuestionKind.INTEGER:
        if question.allow_none and text.lower() in ("none", "null", "unlimited"):
            return None
        if not text.isascii():
            raise ConfigValidationError("Please enter a valid ASCII integer.")
        try:
            val = int(text)
        except ValueError as exc:
            raise ConfigValidationError("Please enter a valid integer.") from exc
        if question.min_val is not None and val < question.min_val:
            raise ConfigValidationError(f"Value must be >= {question.min_val}.")
        if question.max_val is not None and val > question.max_val:
            raise ConfigValidationError(f"Value must be <= {question.max_val}.")
        return val
    if question.kind == QuestionKind.MULTI_CHOICE:
        return [part.strip() for part in text.split(",") if part.strip()]
    return text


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
            if q.advanced and not self._include_advanced:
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
