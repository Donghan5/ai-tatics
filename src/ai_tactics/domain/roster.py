"""Personal roster models, validation, and TOML rendering (schema_version = 3)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError

ROSTER_SCHEMA_VERSION = 3
VALID_TIERS = frozenset({"strong", "standard"})
TOOL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass(frozen=True)
class RosterProfile:
    """Single personal tool/binding/quota entry in roster.toml."""

    name: str
    tool: str
    binding: str
    tier: str
    quota: str


@dataclass(frozen=True)
class QuotaGroup:
    """Per-run call ceiling shared across one or more roster profiles."""

    name: str
    max_calls_per_run: int


@dataclass(frozen=True)
class RosterConfig:
    """Validated personal roster configuration (schema_version = 3)."""

    schema_version: int
    profiles: dict[str, RosterProfile]
    quotas: dict[str, QuotaGroup]
    roles: dict[str, tuple[str, ...]]


def _parse_profile(name: str, raw: object, quotas: dict[str, QuotaGroup]) -> RosterProfile:
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"profiles.{name} must be a table.")
    unknown = set(raw) - {"tool", "binding", "tier", "quota"}
    if unknown:
        raise ConfigValidationError(f"Unknown keys in profiles.{name}: {sorted(unknown)}")
    tool, binding, tier, quota = raw.get("tool"), raw.get("binding"), raw.get("tier"), raw.get("quota")
    if not isinstance(tool, str) or not tool.strip():
        raise ConfigValidationError(f"profiles.{name}.tool must be a non-empty string.")
    if not isinstance(binding, str) or not binding.strip():
        raise ConfigValidationError(f"profiles.{name}.binding must be a non-empty string.")
    if not isinstance(tier, str) or tier not in VALID_TIERS:
        raise ConfigValidationError(f"profiles.{name}.tier must be one of {sorted(VALID_TIERS)}.")
    if not isinstance(quota, str) or quota not in quotas:
        raise ConfigValidationError(f"profiles.{name}.quota '{quota}' is not a defined quota group.")
    return RosterProfile(name=name, tool=tool, binding=binding, tier=tier, quota=quota)


def _parse_quotas(raw: object) -> dict[str, QuotaGroup]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigValidationError("roster.toml requires a non-empty [quotas] table.")
    quotas: dict[str, QuotaGroup] = {}
    for name, entry in raw.items():
        if not isinstance(entry, dict):
            raise ConfigValidationError(f"quotas.{name} must be a table.")
        unknown = set(entry) - {"max_calls_per_run"}
        if unknown:
            raise ConfigValidationError(f"Unknown keys in quotas.{name}: {sorted(unknown)}")
        limit = entry.get("max_calls_per_run")
        if type(limit) is not int or limit < 1:
            raise ConfigValidationError(f"quotas.{name}.max_calls_per_run must be an integer >= 1.")
        quotas[name] = QuotaGroup(name=name, max_calls_per_run=limit)
    return quotas


def _parse_roles(raw: object, profiles: dict[str, RosterProfile]) -> dict[str, tuple[str, ...]]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigValidationError("roster.toml requires a non-empty [roles] table.")
    roles: dict[str, tuple[str, ...]] = {}
    for role_id, candidates in raw.items():
        if not isinstance(candidates, list) or not all(isinstance(c, str) for c in candidates):
            raise ConfigValidationError(f"roles.{role_id} must be a list of profile names.")
        for candidate in candidates:
            if candidate not in profiles:
                raise ConfigValidationError(
                    f"roles.{role_id} references unknown profile '{candidate}'."
                )
        roles[role_id] = tuple(candidates)
    return roles


def parse_roster_config(raw: dict[str, object]) -> RosterConfig:
    """Validate raw TOML mapping for roster.toml (schema_version = 3)."""
    unknown = set(raw) - {"schema_version", "profiles", "quotas", "roles"}
    if unknown:
        raise ConfigValidationError(f"Unknown top-level keys in roster.toml: {sorted(unknown)}")
    version = raw.get("schema_version")
    if type(version) is not int or version != ROSTER_SCHEMA_VERSION:
        raise ConfigValidationError(
            f"roster.toml schema_version must be integer {ROSTER_SCHEMA_VERSION}, got {version!r}."
        )
    quotas = _parse_quotas(raw.get("quotas"))
    raw_profiles = raw.get("profiles")
    if not isinstance(raw_profiles, dict) or not raw_profiles:
        raise ConfigValidationError("roster.toml requires a non-empty [profiles] table.")
    profiles = {k: _parse_profile(k, v, quotas) for k, v in raw_profiles.items()}
    roles = _parse_roles(raw.get("roles"), profiles)
    return RosterConfig(
        schema_version=ROSTER_SCHEMA_VERSION,
        profiles=profiles,
        quotas=quotas,
        roles=roles,
    )


def build_single_tool_roster(tool: str) -> RosterConfig:
    """Build a default single-tool roster configuration for one local AI CLI."""
    clean_tool = tool.strip() if isinstance(tool, str) else ""
    if not TOOL_NAME_PATTERN.match(clean_tool):
        raise ConfigValidationError(
            f"Invalid tool identifier {tool!r}: must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,63}}$."
        )
    profiles = {
        "deep": RosterProfile("deep", clean_tool, "local-strong", "strong", "main"),
        "daily": RosterProfile("daily", clean_tool, "local-standard", "standard", "main"),
    }
    quotas = {"main": QuotaGroup("main", 12)}
    roles = {
        "planner": ("deep",),
        "implementer": ("daily",),
        "debugger": ("deep",),
        "correctness": ("deep",),
        "reliability": ("deep",),
    }
    return RosterConfig(ROSTER_SCHEMA_VERSION, profiles, quotas, roles)


def quote_toml_string(value: str) -> str:
    """Return value as an escaped TOML basic string."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def render_roster_toml(roster: RosterConfig) -> str:
    """Deterministically render a RosterConfig to valid escaped TOML text."""
    lines: list[str] = [f"schema_version = {roster.schema_version}", ""]
    for name, prof in roster.profiles.items():
        lines.extend([
            f"[profiles.{name}]",
            f"tool = {quote_toml_string(prof.tool)}",
            f"binding = {quote_toml_string(prof.binding)}",
            f"tier = {quote_toml_string(prof.tier)}",
            f"quota = {quote_toml_string(prof.quota)}",
            "",
        ])
    for name, quota in roster.quotas.items():
        lines.extend([f"[quotas.{name}]", f"max_calls_per_run = {quota.max_calls_per_run}", ""])
    lines.append("[roles]")
    for role_id, candidates in roster.roles.items():
        rendered = ", ".join(quote_toml_string(c) for c in candidates)
        lines.append(f"{role_id} = [{rendered}]")
    return "\n".join(lines) + "\n"
