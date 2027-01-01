"""JSON profile schema, strict validation, and deterministic serialization (schema_version = 1)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.scan import ProjectScanReport

PROFILE_SCHEMA_VERSION = 1
MAX_CONTEXT_CHARS = 2000

VALID_PRIORITIES = frozenset({"speed", "maintainability", "code_quality", "learning", "reliability", "balanced", "custom"})
VALID_STRICTNESS = frozenset({"relaxed", "balanced", "strict"})
VALID_TYPE_ANNOTATIONS = frozenset({"required", "recommended", "optional", "none"})
VALID_ERROR_HANDLING = frozenset({"explicit", "standard", "minimal"})
VALID_TESTING_REQ = frozenset({"required", "recommended", "optional"})
VALID_DOC_POLICY = frozenset({"public_api", "minimal", "comprehensive"})
VALID_ARCH_STYLES = frozenset({"existing", "clean", "hexagonal", "layered", "modular_monolith", "custom"})
VALID_DEP_DIRECTION = frozenset({"inward", "layered", "unconstrained"})
VALID_FORMATIONS = frozenset({"double_center_back", "single_reviewer", "custom", "checks_only"})
VALID_EXPLANATION_DEPTH = frozenset({"concise", "balanced", "detailed"})
VALID_PROGRESS_REPORTING = frozenset({"milestone", "every_step", "minimal"})
VALID_REVIEW_VERBOSITY = frozenset({"actionable", "detailed", "brief"})

SECRET_OR_PERSONAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:sk-[A-Za-z0-9_-]{16,}|gh[po]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"(?:AKIA[0-9A-Z]{16}|xoxb-[A-Za-z0-9-]{16,}|AIza[0-9A-Za-z_-]{20,})"),
    re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----"),
    re.compile(r"(?:/home/[^/\s'\"]+|/Users/[^/\s'\"]+|[A-Za-z]:\\Users\\[^\\\s'\"]+)"),
)

UNSAFE_POLICY_CHARS = re.compile(r"[\x00-\x1f\x7f`]|<!--|-->")


@dataclass(frozen=True)
class ProjectIdentity:
    name: str
    languages: tuple[str, ...]
    architecture: str
    preserve_existing_architecture: bool


@dataclass(frozen=True)
class PhilosophyConfig:
    priority: str
    strictness: str
    custom_priorities: tuple[str, ...]


@dataclass(frozen=True)
class CodingConfig:
    max_function_lines: int | None
    max_parameters: int | None
    max_local_variables: int | None
    descriptive_naming: bool
    minimal_comments: bool
    early_return: bool
    type_annotations: str
    error_handling: str
    testing_requirement: str
    documentation_policy: str


@dataclass(frozen=True)
class ArchitectureConfig:
    style: str
    dependency_direction: str
    principles: tuple[str, ...]
    separation_of_concerns: bool


@dataclass(frozen=True)
class WorkflowConfig:
    orchestration_enabled: bool
    planning_required: bool
    formation: str
    independent_reviewers: int
    max_fix_cycles: int
    automated_testing: bool
    debugger_escalation: bool


@dataclass(frozen=True)
class PermissionsConfig:
    protected_paths: tuple[str, ...]
    modify_environment: bool
    modify_database: bool
    install_dependencies: bool
    network_access: bool
    git_push: bool
    deploy: bool
    human_approval: bool


@dataclass(frozen=True)
class CommunicationConfig:
    user_language: str
    docs_language: str
    explanation_depth: str
    progress_reporting: str
    learning_mode: bool
    review_verbosity: str


@dataclass(frozen=True)
class ContextConfig:
    """Project knowledge only a person can supply, in their own words (empty means unanswered)."""

    purpose: str = ""
    pitfalls: str = ""
    sensitive_areas: str = ""
    done_criteria: str = ""


@dataclass(frozen=True)
class ProjectProfile:
    """Canonical shared project development profile (.tactics/profile.json)."""

    schema_version: int
    project: ProjectIdentity
    philosophy: PhilosophyConfig
    coding: CodingConfig
    architecture: ArchitectureConfig
    workflow: WorkflowConfig
    permissions: PermissionsConfig
    communication: CommunicationConfig
    context: ContextConfig = ContextConfig()


def assert_no_secrets_or_personal_paths(obj: object, context: str = "profile") -> None:
    """Reject secrets, personal home paths, and policy-marker injection in shared profiles/presets."""
    if isinstance(obj, str):
        for pat in SECRET_OR_PERSONAL_PATTERNS:
            if pat.search(obj):
                raise ConfigValidationError(
                    f"Disallowed secret or personal home path detected in {context}."
                )
        if UNSAFE_POLICY_CHARS.search(obj):
            raise ConfigValidationError(
                f"Disallowed control character, backtick, or HTML comment marker in {context}."
            )
    elif isinstance(obj, dict):
        for key, val in obj.items():
            assert_no_secrets_or_personal_paths(key, context)
            assert_no_secrets_or_personal_paths(val, f"{context}.{key}")
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            assert_no_secrets_or_personal_paths(item, context)


def _req_table(raw: dict[str, object], key: str, allowed: set[str]) -> dict[str, object]:
    val = raw.get(key)
    if not isinstance(val, dict):
        raise ConfigValidationError(f"profile.{key} must be an object.")
    unknown = set(val) - allowed
    if unknown:
        raise ConfigValidationError(f"Unknown keys in profile.{key}: {sorted(unknown)}")
    return val


def _req_bool(tbl: dict[str, object], key: str, default: bool) -> bool:
    val = tbl.get(key, default)
    if not isinstance(val, bool):
        raise ConfigValidationError(f"'{key}' must be a boolean.")
    return val


def _req_enum(tbl: dict[str, object], key: str, valid: frozenset[str], default: str) -> str:
    val = tbl.get(key, default)
    if not isinstance(val, str) or val not in valid:
        raise ConfigValidationError(f"'{key}' must be one of {sorted(valid)}, got {val!r}.")
    return val


def _req_opt_pos_int(tbl: dict[str, object], key: str, default: int | None) -> int | None:
    val = tbl.get(key, default)
    if val is None:
        return None
    if type(val) is not int or val < 1:
        raise ConfigValidationError(f"'{key}' must be an integer >= 1 or null, got {val!r}.")
    return val


def _req_str_tuple(tbl: dict[str, object], key: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    val = tbl.get(key, list(default))
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise ConfigValidationError(f"'{key}' must be a list of non-empty strings.")
    return tuple(val)


def _parse_project(raw: dict[str, object]) -> ProjectIdentity:
    tbl = _req_table(raw, "project", {"name", "languages", "architecture", "preserve_existing_architecture"})
    name = tbl.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigValidationError("profile.project.name must be a non-empty string.")
    langs = _req_str_tuple(tbl, "languages", ())
    arch = _req_enum(tbl, "architecture", VALID_ARCH_STYLES, "existing")
    preserve = _req_bool(tbl, "preserve_existing_architecture", True)
    return ProjectIdentity(name.strip(), langs, arch, preserve)


def _parse_coding(raw: dict[str, object]) -> CodingConfig:
    allowed = {
        "max_function_lines", "max_parameters", "max_local_variables", "descriptive_naming",
        "minimal_comments", "early_return", "type_annotations", "error_handling",
        "testing_requirement", "documentation_policy",
    }
    tbl = _req_table(raw, "coding", allowed)
    return CodingConfig(
        max_function_lines=_req_opt_pos_int(tbl, "max_function_lines", None),
        max_parameters=_req_opt_pos_int(tbl, "max_parameters", 5),
        max_local_variables=_req_opt_pos_int(tbl, "max_local_variables", None),
        descriptive_naming=_req_bool(tbl, "descriptive_naming", True),
        minimal_comments=_req_bool(tbl, "minimal_comments", True),
        early_return=_req_bool(tbl, "early_return", True),
        type_annotations=_req_enum(tbl, "type_annotations", VALID_TYPE_ANNOTATIONS, "recommended"),
        error_handling=_req_enum(tbl, "error_handling", VALID_ERROR_HANDLING, "explicit"),
        testing_requirement=_req_enum(tbl, "testing_requirement", VALID_TESTING_REQ, "required"),
        documentation_policy=_req_enum(tbl, "documentation_policy", VALID_DOC_POLICY, "public_api"),
    )


def _parse_workflow(raw: dict[str, object]) -> WorkflowConfig:
    allowed = {
        "orchestration_enabled", "planning_required", "formation",
        "independent_reviewers", "max_fix_cycles", "automated_testing", "debugger_escalation",
    }
    tbl = _req_table(raw, "workflow", allowed)
    formation = _req_enum(tbl, "formation", VALID_FORMATIONS, "double_center_back")
    rev = tbl.get("independent_reviewers", 2)
    fix = tbl.get("max_fix_cycles", 2)
    if type(rev) is not int or rev < 0:
        raise ConfigValidationError("workflow.independent_reviewers must be an integer >= 0.")
    if type(fix) is not int or fix < 0:
        raise ConfigValidationError("workflow.max_fix_cycles must be an integer >= 0.")
    return WorkflowConfig(
        orchestration_enabled=_req_bool(tbl, "orchestration_enabled", False),
        planning_required=_req_bool(tbl, "planning_required", True),
        formation=formation,
        independent_reviewers=rev,
        max_fix_cycles=fix,
        automated_testing=_req_bool(tbl, "automated_testing", True),
        debugger_escalation=_req_bool(tbl, "debugger_escalation", True),
    )


def _parse_permissions(raw: dict[str, object]) -> PermissionsConfig:
    allowed = {
        "protected_paths", "modify_environment", "modify_database", "install_dependencies",
        "network_access", "git_push", "deploy", "human_approval",
    }
    tbl = _req_table(raw, "permissions", allowed)
    return PermissionsConfig(
        protected_paths=_req_str_tuple(tbl, "protected_paths", (".tactics/profile.json",)),
        modify_environment=_req_bool(tbl, "modify_environment", False),
        modify_database=_req_bool(tbl, "modify_database", False),
        install_dependencies=_req_bool(tbl, "install_dependencies", False),
        network_access=_req_bool(tbl, "network_access", False),
        git_push=_req_bool(tbl, "git_push", False),
        deploy=_req_bool(tbl, "deploy", False),
        human_approval=_req_bool(tbl, "human_approval", True),
    )


def _parse_context(raw: dict[str, object]) -> ContextConfig:
    """Parse the optional context section; profiles written by earlier versions omit it."""
    if "context" not in raw:
        return ContextConfig()
    fields = ("purpose", "pitfalls", "sensitive_areas", "done_criteria")
    tbl = _req_table(raw, "context", set(fields))
    values: dict[str, str] = {}
    for key in fields:
        val = tbl.get(key, "")
        if not isinstance(val, str) or len(val) > MAX_CONTEXT_CHARS:
            raise ConfigValidationError(f"context.{key} must be a string of at most {MAX_CONTEXT_CHARS} characters.")
        values[key] = val.strip()
    return ContextConfig(**values)


def _validate_cross_field_rules(wf: WorkflowConfig, perms: PermissionsConfig) -> None:
    if wf.formation == "double_center_back" and wf.independent_reviewers < 2:
        raise ConfigValidationError("formation 'double_center_back' requires independent_reviewers >= 2.")
    if wf.formation == "single_reviewer" and wf.independent_reviewers != 1:
        raise ConfigValidationError("formation 'single_reviewer' requires independent_reviewers == 1.")
    if wf.formation == "checks_only" and wf.independent_reviewers != 0:
        raise ConfigValidationError("formation 'checks_only' requires independent_reviewers == 0.")
    if wf.orchestration_enabled and not perms.human_approval:
        raise ConfigValidationError("orchestration_enabled requires permissions.human_approval == true.")


def parse_profile(raw: dict[str, object]) -> ProjectProfile:
    """Strictly validate a raw JSON dict into a ProjectProfile (schema_version = 1)."""
    allowed_top = {"schema_version", "project", "philosophy", "coding", "architecture", "workflow", "permissions", "communication", "context"}
    unknown = set(raw) - allowed_top
    if unknown:
        raise ConfigValidationError(f"Unknown top-level keys in profile.json: {sorted(unknown)}")
    version = raw.get("schema_version")
    if type(version) is not int or version != PROFILE_SCHEMA_VERSION:
        raise ConfigValidationError(f"profile.json schema_version must be integer {PROFILE_SCHEMA_VERSION}, got {version!r}.")
    assert_no_secrets_or_personal_paths(raw, "profile.json")
    phil_tbl = _req_table(raw, "philosophy", {"priority", "strictness", "custom_priorities"})
    phil = PhilosophyConfig(
        _req_enum(phil_tbl, "priority", VALID_PRIORITIES, "maintainability"),
        _req_enum(phil_tbl, "strictness", VALID_STRICTNESS, "balanced"),
        _req_str_tuple(phil_tbl, "custom_priorities", ()),
    )
    arch_tbl = _req_table(raw, "architecture", {"style", "dependency_direction", "principles", "separation_of_concerns"})
    arch = ArchitectureConfig(
        _req_enum(arch_tbl, "style", VALID_ARCH_STYLES, "existing"),
        _req_enum(arch_tbl, "dependency_direction", VALID_DEP_DIRECTION, "inward"),
        _req_str_tuple(arch_tbl, "principles", ("SOLID", "DRY", "KISS")),
        _req_bool(arch_tbl, "separation_of_concerns", True),
    )
    comm_tbl = _req_table(raw, "communication", {"user_language", "docs_language", "explanation_depth", "progress_reporting", "learning_mode", "review_verbosity"})
    user_lang, docs_lang = comm_tbl.get("user_language", "en"), comm_tbl.get("docs_language", "en")
    if not isinstance(user_lang, str) or not user_lang.strip() or not isinstance(docs_lang, str) or not docs_lang.strip():
        raise ConfigValidationError("communication.user_language and docs_language must be non-empty strings.")
    comm = CommunicationConfig(
        user_lang.strip(), docs_lang.strip(),
        _req_enum(comm_tbl, "explanation_depth", VALID_EXPLANATION_DEPTH, "concise"),
        _req_enum(comm_tbl, "progress_reporting", VALID_PROGRESS_REPORTING, "milestone"),
        _req_bool(comm_tbl, "learning_mode", False),
        _req_enum(comm_tbl, "review_verbosity", VALID_REVIEW_VERBOSITY, "actionable"),
    )
    wf, perms = _parse_workflow(raw), _parse_permissions(raw)
    _validate_cross_field_rules(wf, perms)
    return ProjectProfile(PROFILE_SCHEMA_VERSION, _parse_project(raw), phil, _parse_coding(raw), arch, wf, perms, comm, _parse_context(raw))


def _tuples_to_lists(obj: object) -> object:
    if isinstance(obj, tuple):
        return [_tuples_to_lists(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _tuples_to_lists(v) for k, v in obj.items()}
    return obj


def profile_to_dict(profile: ProjectProfile) -> dict[str, object]:
    """Convert ProjectProfile to a canonical JSON-serializable dictionary."""
    result = _tuples_to_lists(asdict(profile))
    assert isinstance(result, dict)
    return result


def serialize_profile_json(profile: ProjectProfile) -> str:
    """Deterministically serialize ProjectProfile to UTF-8 JSON with trailing newline."""
    return json.dumps(profile_to_dict(profile), indent=2, ensure_ascii=False) + "\n"


def _infer_project_name(scan: ProjectScanReport) -> str:
    raw = (scan.vcs.repo_root or scan.working_dir).rstrip("/\\")
    base = raw.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return base or "project"


def build_default_profile(scan: ProjectScanReport) -> ProjectProfile:
    """Derive sensible recommended defaults from scanner facts without imposing internal limits."""
    langs = tuple(f.value for f in scan.languages)
    arch_vals = {f.value for f in scan.architecture_indicators}
    style = "clean" if "clean" in arch_vals else "existing"
    dep_dir = "inward" if style == "clean" else "unconstrained"
    protected = [".tactics/profile.json", *scan.existing_instructions]
    raw = ProjectProfile(
        schema_version=PROFILE_SCHEMA_VERSION,
        project=ProjectIdentity(_infer_project_name(scan), langs, style, True),
        philosophy=PhilosophyConfig("maintainability", "balanced", ()),
        coding=CodingConfig(None, 5, None, True, True, True, "recommended", "explicit", "required", "public_api"),
        architecture=ArchitectureConfig(style, dep_dir, ("SOLID", "DRY", "KISS"), True),
        workflow=WorkflowConfig(False, True, "double_center_back", 2, 2, True, True),
        permissions=PermissionsConfig(tuple(dict.fromkeys(protected)), False, False, False, False, False, False, True),
        communication=CommunicationConfig("en", "en", "concise", "milestone", False, "actionable"),
    )
    return parse_profile(profile_to_dict(raw))
