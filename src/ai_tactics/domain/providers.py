"""Provider models and validation for ~/.config/orch/providers.toml."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError

KNOWN_PROVIDERS: tuple[str, ...] = ("claude", "codex", "gemini", "agy")
VALID_MODEL_TIERS = frozenset({"strong", "standard"})
PROVIDERS_SCHEMA_VERSION = 1

DEFAULT_UNVERIFIED_CAPABILITIES: tuple[str, ...] = (
    "non_interactive_exec",
    "read_only_enforcement",
    "session_isolation",
    "model_selection",
    "completion_events",
)


@dataclass(frozen=True)
class ProviderBinding:
    """Personal local binding alias for a provider executable."""

    name: str
    model_tier: str
    extra_args: tuple[str, ...]


@dataclass(frozen=True)
class ProviderEntry:
    """Single provider declaration in providers.toml."""

    name: str
    enabled: bool
    executable: str
    bindings: dict[str, ProviderBinding]


@dataclass(frozen=True)
class ProvidersConfig:
    """Validated personal providers configuration (schema_version = 1)."""

    schema_version: int
    providers: dict[str, ProviderEntry]


@dataclass(frozen=True)
class DetectedProvider:
    """Observed local AI CLI availability and capability verification status."""

    name: str
    executable: str
    resolved_path: str | None
    available: bool
    version: str | None
    enabled: bool
    verified_capabilities: tuple[str, ...]
    unverified_capabilities: tuple[str, ...]
    bindings: tuple[str, ...] = ()
    probe_error: str | None = None


def _parse_binding(provider_name: str, name: str, raw: object) -> ProviderBinding:
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"providers.{provider_name}.bindings.{name} must be a table.")
    unknown = set(raw) - {"model_tier", "extra_args"}
    if unknown:
        raise ConfigValidationError(f"Unknown keys in binding '{name}': {sorted(unknown)}")
    tier = raw.get("model_tier", "standard")
    if not isinstance(tier, str) or tier not in VALID_MODEL_TIERS:
        raise ConfigValidationError(f"Binding '{name}' has invalid model_tier: {tier!r}")
    extra = raw.get("extra_args", [])
    if not isinstance(extra, list) or not all(isinstance(arg, str) for arg in extra):
        raise ConfigValidationError(f"Binding '{name}' extra_args must be a list of strings.")
    return ProviderBinding(name=name, model_tier=tier, extra_args=tuple(extra))


def _parse_provider_entry(name: str, raw: object) -> ProviderEntry:
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"providers.{name} must be a table.")
    unknown = set(raw) - {"enabled", "executable", "bindings"}
    if unknown:
        raise ConfigValidationError(f"Unknown keys in providers.{name}: {sorted(unknown)}")
    enabled = raw.get("enabled", False)
    executable = raw.get("executable", name)
    if not isinstance(enabled, bool):
        raise ConfigValidationError(f"providers.{name}.enabled must be a boolean.")
    if not isinstance(executable, str) or not executable.strip():
        raise ConfigValidationError(f"providers.{name}.executable must be a non-empty string.")
    raw_bindings = raw.get("bindings", {})
    if not isinstance(raw_bindings, dict):
        raise ConfigValidationError(f"providers.{name}.bindings must be a table.")
    bindings = {k: _parse_binding(name, k, v) for k, v in raw_bindings.items()}
    return ProviderEntry(name=name, enabled=enabled, executable=executable, bindings=bindings)


def parse_providers_config(raw: dict[str, object]) -> ProvidersConfig:
    """Validate raw TOML mapping for providers.toml (schema_version = 1)."""
    unknown = set(raw) - {"schema_version", "providers"}
    if unknown:
        raise ConfigValidationError(f"Unknown top-level keys in providers.toml: {sorted(unknown)}")
    version = raw.get("schema_version")
    if type(version) is not int or version != PROVIDERS_SCHEMA_VERSION:
        raise ConfigValidationError(
            f"providers.toml schema_version must be integer {PROVIDERS_SCHEMA_VERSION}, got {version!r}."
        )
    raw_providers = raw.get("providers", {})
    if not isinstance(raw_providers, dict):
        raise ConfigValidationError("providers.toml 'providers' must be a table.")
    entries = {name: _parse_provider_entry(name, val) for name, val in raw_providers.items()}
    return ProvidersConfig(schema_version=PROVIDERS_SCHEMA_VERSION, providers=entries)
