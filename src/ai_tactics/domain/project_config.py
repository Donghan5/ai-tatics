"""Project orchestrator.toml models and validation (schema_version = 3)."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError

ORCHESTRATOR_SCHEMA_VERSION = 3
VALID_DIVERSITY = frozenset({"session", "prefer_distinct", "require_distinct"})


@dataclass(frozen=True)
class ReviewSlot:
    """Single configured independent review slot in orchestrator.toml."""

    slot_id: str
    focus: str


@dataclass(frozen=True)
class OrchestratorConfig:
    """Validated repository orchestration policy (schema_version = 3)."""

    schema_version: int
    diversity: str
    review_slots: tuple[ReviewSlot, ...]
    setup_commands: tuple[tuple[str, ...], ...]
    check_commands: tuple[tuple[str, ...], ...]
    checks_timeout_seconds: int
    allowed_paths: tuple[str, ...]
    protected_paths: tuple[str, ...]
    existing_tests: tuple[str, ...]
    max_fix_cycles: int
    max_debugger_calls: int
    repeat_failures: int
    agent_timeout_seconds: int


def _require_pos_int(table: dict[str, object], key: str, minimum: int = 1) -> int:
    val = table.get(key)
    if type(val) is not int or val < minimum:
        raise ConfigValidationError(f"'{key}' must be an integer >= {minimum}, got {val!r}.")
    return val


def _parse_command_arrays(raw: object, section: str, allow_empty: bool) -> tuple[tuple[str, ...], ...]:
    if not isinstance(raw, list):
        raise ConfigValidationError(f"[{section}].commands must be a list of argument arrays.")
    if not allow_empty and not raw:
        raise ConfigValidationError(f"[{section}].commands must not be empty.")
    commands: list[tuple[str, ...]] = []
    for item in raw:
        if not isinstance(item, list) or not item or not all(isinstance(a, str) and a for a in item):
            raise ConfigValidationError(
                f"Every entry in [{section}].commands must be a non-empty string array."
            )
        commands.append(tuple(item))
    return tuple(commands)


def _parse_string_list(table: dict[str, object], key: str, section: str) -> tuple[str, ...]:
    val = table.get(key, [])
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise ConfigValidationError(f"[{section}].{key} must be a list of non-empty strings.")
    return tuple(val)


def _parse_review_section(raw: object) -> tuple[str, tuple[ReviewSlot, ...]]:
    if not isinstance(raw, dict):
        raise ConfigValidationError("orchestrator.toml requires a [review] table.")
    unknown = set(raw) - {"diversity", "slots"}
    if unknown:
        raise ConfigValidationError(f"Unknown keys in [review]: {sorted(unknown)}")
    diversity = raw.get("diversity", "prefer_distinct")
    if not isinstance(diversity, str) or diversity not in VALID_DIVERSITY:
        raise ConfigValidationError(f"[review].diversity must be one of {sorted(VALID_DIVERSITY)}.")
    raw_slots = raw.get("slots", [])
    if not isinstance(raw_slots, list):
        raise ConfigValidationError("[review].slots must be an array of tables.")
    seen: set[str] = set()
    slots: list[ReviewSlot] = []
    for entry in raw_slots:
        if not isinstance(entry, dict):
            raise ConfigValidationError("Each [[review.slots]] entry must be a table.")
        slot_unknown = set(entry) - {"id", "focus"}
        if slot_unknown:
            raise ConfigValidationError(f"Unknown keys in review slot: {sorted(slot_unknown)}")
        slot_id, focus = entry.get("id"), entry.get("focus")
        if not isinstance(slot_id, str) or not slot_id.strip():
            raise ConfigValidationError("review slot 'id' must be a non-empty string.")
        if not isinstance(focus, str) or not focus.strip():
            raise ConfigValidationError(f"review slot '{slot_id}' focus must be a non-empty string.")
        if slot_id in seen:
            raise ConfigValidationError(f"Duplicate review slot id '{slot_id}'.")
        seen.add(slot_id)
        slots.append(ReviewSlot(slot_id=slot_id, focus=focus))
    return diversity, tuple(slots)


def _parse_paths_section(raw: object) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    if not isinstance(raw, dict):
        raise ConfigValidationError("orchestrator.toml requires a [paths] table.")
    unknown = set(raw) - {"allowed", "protected", "existing_tests"}
    if unknown:
        raise ConfigValidationError(f"Unknown keys in [paths]: {sorted(unknown)}")
    allowed = _parse_string_list(raw, "allowed", "paths")
    protected = _parse_string_list(raw, "protected", "paths")
    existing_tests = _parse_string_list(raw, "existing_tests", "paths")
    if not allowed:
        raise ConfigValidationError("[paths].allowed must contain at least one glob pattern.")
    return allowed, protected, existing_tests


def _parse_limits_section(raw: object) -> tuple[int, int, int, int]:
    if not isinstance(raw, dict):
        raise ConfigValidationError("orchestrator.toml requires a [limits] table.")
    unknown = set(raw) - {
        "max_fix_cycles",
        "max_debugger_calls",
        "repeat_failures",
        "agent_timeout_seconds",
    }
    if unknown:
        raise ConfigValidationError(f"Unknown keys in [limits]: {sorted(unknown)}")
    return (
        _require_pos_int(raw, "max_fix_cycles", minimum=0),
        _require_pos_int(raw, "max_debugger_calls", minimum=0),
        _require_pos_int(raw, "repeat_failures", minimum=1),
        _require_pos_int(raw, "agent_timeout_seconds", minimum=10),
    )


def parse_orchestrator_config(raw: dict[str, object]) -> OrchestratorConfig:
    """Validate raw TOML mapping for orchestrator.toml (schema_version = 3)."""
    allowed_top = {"schema_version", "review", "setup", "checks", "paths", "limits"}
    unknown = set(raw) - allowed_top
    if unknown:
        raise ConfigValidationError(f"Unknown top-level keys in orchestrator.toml: {sorted(unknown)}")
    version = raw.get("schema_version")
    if type(version) is not int or version != ORCHESTRATOR_SCHEMA_VERSION:
        raise ConfigValidationError(
            f"orchestrator.toml schema_version must be integer {ORCHESTRATOR_SCHEMA_VERSION}, got {version!r}."
        )
    diversity, slots = _parse_review_section(raw.get("review"))
    setup_raw = raw.get("setup", {"commands": []})
    if not isinstance(setup_raw, dict) or set(setup_raw) - {"commands"}:
        raise ConfigValidationError("[setup] may only contain 'commands'.")
    setup_cmds = _parse_command_arrays(setup_raw.get("commands", []), "setup", allow_empty=True)
    checks_raw = raw.get("checks")
    if not isinstance(checks_raw, dict) or set(checks_raw) - {"commands", "timeout_seconds"}:
        raise ConfigValidationError("[checks] must be a table with 'commands' and 'timeout_seconds'.")
    check_cmds = _parse_command_arrays(checks_raw.get("commands"), "checks", allow_empty=False)
    checks_timeout = _require_pos_int(checks_raw, "timeout_seconds", minimum=1)
    allowed, protected, existing_tests = _parse_paths_section(raw.get("paths"))
    max_fix, max_dbg, repeat_fail, agent_timeout = _parse_limits_section(raw.get("limits"))
    return OrchestratorConfig(
        schema_version=ORCHESTRATOR_SCHEMA_VERSION,
        diversity=diversity,
        review_slots=slots,
        setup_commands=setup_cmds,
        check_commands=check_cmds,
        checks_timeout_seconds=checks_timeout,
        allowed_paths=allowed,
        protected_paths=protected,
        existing_tests=existing_tests,
        max_fix_cycles=max_fix,
        max_debugger_calls=max_dbg,
        repeat_failures=repeat_fail,
        agent_timeout_seconds=agent_timeout,
    )
