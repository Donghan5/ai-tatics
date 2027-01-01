"""Turn profile settings into instructions an agent can act on, omitting settings that change nothing."""

from __future__ import annotations

from ai_tactics.domain.orchestrator_template import select_check_facts
from ai_tactics.domain.profile import ProjectProfile
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.scan import ProjectScanReport

DEFAULT_PRINCIPLES = ("SOLID", "DRY", "KISS")

PRIORITY_RULES: dict[str, str] = {
    "maintainability": "When trade-offs conflict, choose the option that is easiest to maintain.",
    "code_quality": "When trade-offs conflict, choose clean, well-structured code over a quicker fix.",
    "speed": "When trade-offs conflict, choose the smallest change that works.",
    "reliability": "When trade-offs conflict, choose the option least likely to fail in production.",
    "learning": "When trade-offs conflict, choose the option that is easiest to understand, and say why.",
}
STRICTNESS_RULES: dict[str, str] = {
    "strict": "Treat every rule here as mandatory; stop and ask instead of making an exception.",
    "relaxed": "Treat style rules as guidance; do not hold up working changes for polish.",
}
TYPE_RULES: dict[str, str] = {
    "required": "Add type annotations to every new or changed function.",
    "recommended": "Add type annotations wherever the surrounding code uses them.",
}
ERROR_RULES: dict[str, str] = {
    "explicit": "Never swallow errors silently; handle them or pass them on with context.",
    "standard": "Follow the error-handling pattern already used nearby.",
}
DOCUMENTATION_RULES: dict[str, str] = {
    "public_api": "Update the documentation when public behavior changes.",
    "comprehensive": "Document every new module and function, and keep existing documentation current.",
}
DEPENDENCY_RULES: dict[str, str] = {
    "inward": "Keep dependencies pointing inward: core logic must not import outer layers.",
    "layered": "Let each layer depend only on the layers below it.",
}
TESTING_RULES: dict[str, str] = {
    "required": "Add or update tests for every behavior change, including failure cases.",
    "recommended": "Add tests for behavior changes when practical; say so when you skip them.",
}
DEPTH_RULES: dict[str, str] = {
    "concise": "Keep explanations short.",
    "balanced": "Explain the main decisions behind a change.",
    "detailed": "Explain changes step by step, without assuming prior knowledge.",
}
PROGRESS_RULES: dict[str, str] = {
    "every_step": "Report progress after every step.",
    "minimal": "Report only the final result unless you are blocked.",
}
REVIEW_RULES: dict[str, str] = {
    "detailed": "In reviews, explain the reasoning behind each finding.",
    "brief": "In reviews, list findings in one line each.",
}


def _format_bullets(rules: list[str | None]) -> list[str]:
    return [f"- {rule}" for rule in rules if rule]


def _render_section(title: str, rules: list[str | None]) -> list[str]:
    bullets = _format_bullets(rules)
    return ["", f"## {title}", "", *bullets] if bullets else []


def _build_coding_rules(profile: ProjectProfile) -> list[str | None]:
    coding, arch = profile.coding, profile.architecture
    limits = (
        ("lines per function", coding.max_function_lines),
        ("parameters per function", coding.max_parameters),
        ("local variables per function", coding.max_local_variables),
    )
    structure = (
        "Keep the existing structure; suggest restructuring instead of doing it unasked."
        if profile.project.preserve_existing_architecture
        else f"Organize new code toward a {arch.style.replace('_', ' ')} architecture."
    )
    return [
        structure,
        DEPENDENCY_RULES.get(arch.dependency_direction),
        f"Apply these principles: {', '.join(arch.principles)}." if arch.principles != DEFAULT_PRINCIPLES and arch.principles else None,
        *(f"Use at most {limit} {label} in new code." for label, limit in limits if limit is not None),
        "Use names that explain intent." if coding.descriptive_naming else None,
        "Comment only what the code cannot show." if coding.minimal_comments else None,
        "Prefer early returns over nested conditions." if coding.early_return else None,
        TYPE_RULES.get(coding.type_annotations),
        ERROR_RULES.get(coding.error_handling),
        DOCUMENTATION_RULES.get(coding.documentation_policy),
    ]


def _list_check_commands(scan: ProjectScanReport | None, orch: OrchestratorConfig | None) -> tuple[str, ...]:
    if orch is not None:
        return tuple(" ".join(command) for command in orch.check_commands)
    return tuple(fact.value for fact in select_check_facts(scan)) if scan is not None else ()


def _build_verification_rules(
    profile: ProjectProfile, scan: ProjectScanReport | None, orch: OrchestratorConfig | None
) -> list[str | None]:
    commands = ", ".join(f"`{command}`" for command in _list_check_commands(scan, orch))
    check_rule = f"Before finishing, run {commands} and report the result." if commands else (
        "Before finishing, find and run the project's checks; no check command was detected."
    )
    done = profile.context.done_criteria
    return [
        TESTING_RULES.get(profile.coding.testing_requirement),
        check_rule if profile.workflow.automated_testing else None,
        "Never weaken, skip, or delete existing tests to make checks pass.",
        f"A task is done when: {done}" if done else None,
    ]


def _build_safety_rules(profile: ProjectProfile, orch: OrchestratorConfig | None) -> list[str | None]:
    perms, sensitive = profile.permissions, profile.context.sensitive_areas
    actions = (
        ("change environment files such as `.env*`", perms.modify_environment),
        ("change a database", perms.modify_database),
        ("install dependencies", perms.install_dependencies),
        ("use the network", perms.network_access),
        ("push to Git", perms.git_push),
        ("deploy", perms.deploy),
    )
    denied = "; ".join(label for label, is_allowed in actions if not is_allowed)
    allowed = "; ".join(label for label, is_allowed in actions if is_allowed)
    protected = dict.fromkeys((*perms.protected_paths, *(orch.protected_paths if orch else ())))
    return [
        f"Do not do these without asking first: {denied}." if denied else None,
        f"You may do these when the task needs it: {allowed}." if allowed else None,
        f"Do not edit protected files: {', '.join(f'`{path}`' for path in protected)}." if protected else None,
        f"Ask before touching sensitive areas: {sensitive}" if sensitive else None,
        "Leave final approval of changes to a human." if perms.human_approval else None,
    ]


def _build_communication_rules(profile: ProjectProfile) -> list[str | None]:
    comm = profile.communication
    return [
        f"Talk to the user in `{comm.user_language}`; write documentation in `{comm.docs_language}`.",
        DEPTH_RULES.get(comm.explanation_depth),
        PROGRESS_RULES.get(comm.progress_reporting),
        REVIEW_RULES.get(comm.review_verbosity),
        "Explain unfamiliar concepts as you go so the user can learn." if comm.learning_mode else None,
    ]


def render_harness_rules(
    profile: ProjectProfile, scan: ProjectScanReport | None, orch: OrchestratorConfig | None
) -> list[str]:
    """Render the orch-owned rules block body as Markdown lines."""
    context, philosophy, workflow = profile.context, profile.philosophy, profile.workflow
    custom = ", ".join(philosophy.custom_priorities)
    working_rules = [
        PRIORITY_RULES.get(philosophy.priority),
        f"Prioritize: {custom}." if custom else None,
        STRICTNESS_RULES.get(philosophy.strictness),
        "For changes with several steps, share a short plan before editing." if workflow.planning_required else None,
        f"Avoid these known mistakes: {context.pitfalls}" if context.pitfalls else None,
        f"`orch run` uses {workflow.independent_reviewers} independent reviewer(s) and at most "
        f"{workflow.max_fix_cycles} fix attempt(s)." if workflow.orchestration_enabled else None,
    ]
    return [
        "_Managed by `orch` from `.tactics/profile.json`. Change it with `orch interview`, not by hand._",
        *(["", f"**Purpose:** {context.purpose}"] if context.purpose else []),
        *_render_section("How to work", working_rules),
        *_render_section("Code", _build_coding_rules(profile)),
        *_render_section("Verification", _build_verification_rules(profile, scan, orch)),
        *_render_section("Safety", _build_safety_rules(profile, orch)),
        *_render_section("Communication", _build_communication_rules(profile)),
    ]
