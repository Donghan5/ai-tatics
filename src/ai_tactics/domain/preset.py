"""Portable preset models, validation, extraction, and application (schema_version = 1)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.profile import (
    PROFILE_SCHEMA_VERSION,
    ProjectProfile,
    assert_no_secrets_or_personal_paths,
    build_default_profile,
    parse_profile,
    profile_to_dict,
)
from ai_tactics.domain.scan import ProjectScanReport

PRESET_SCHEMA_VERSION = 1
PRESET_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PORTABLE_SECTIONS = ("philosophy", "coding", "architecture", "workflow", "permissions", "communication")


@dataclass(frozen=True)
class Preset:
    """Portable personal preference preset free of project paths and provider bindings."""

    schema_version: int
    name: str
    sections: dict[str, dict[str, object]]


def validate_preset_name(name: str) -> str:
    """Validate a preset name so it cannot contain path separators or traversal."""
    clean = name.strip() if isinstance(name, str) else ""
    if not PRESET_NAME_PATTERN.match(clean):
        raise ConfigValidationError(
            f"Invalid preset name {name!r}: must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,63}}$."
        )
    return clean


def extract_preset_from_profile(profile: ProjectProfile, name: str) -> Preset:
    """Strip project-specific fields and extract a portable preset from a validated profile."""
    clean_name = validate_preset_name(name)
    raw = profile_to_dict(profile)
    sections: dict[str, dict[str, object]] = {}
    for sec in PORTABLE_SECTIONS:
        sec_val = dict(raw[sec])  # type: ignore[arg-type]
        if sec == "permissions":
            sec_val["protected_paths"] = [".tactics/profile.json"]
        sections[sec] = sec_val
    return Preset(schema_version=PRESET_SCHEMA_VERSION, name=clean_name, sections=sections)


def parse_preset(raw: dict[str, object], expected_name: str | None = None) -> Preset:
    """Strictly validate a portable preset JSON object."""
    allowed_top = {"schema_version", "name", *PORTABLE_SECTIONS}
    unknown = set(raw) - allowed_top
    if unknown:
        raise ConfigValidationError(f"Unknown or non-portable keys in preset: {sorted(unknown)}")
    version = raw.get("schema_version")
    if type(version) is not int or version != PRESET_SCHEMA_VERSION:
        raise ConfigValidationError(
            f"Preset schema_version must be integer {PRESET_SCHEMA_VERSION}, got {version!r}."
        )
    assert_no_secrets_or_personal_paths(raw, "preset")
    raw_name = raw.get("name")
    if raw_name is None and expected_name is not None:
        name = validate_preset_name(expected_name)
    elif isinstance(raw_name, str):
        name = validate_preset_name(raw_name)
    else:
        raise ConfigValidationError(f"Preset 'name' must be a non-empty string, got {raw_name!r}.")
    # Validate all sections by assembling a synthetic profile against the strict profile parser.
    synthetic: dict[str, object] = {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "project": {
            "name": "preset-validation",
            "languages": [],
            "architecture": "existing",
            "preserve_existing_architecture": True,
        },
    }
    for sec in PORTABLE_SECTIONS:
        synthetic[sec] = raw.get(sec)
    validated = parse_profile(synthetic)
    return extract_preset_from_profile(validated, name)


def preset_to_dict(preset: Preset) -> dict[str, object]:
    """Convert Preset to a canonical JSON-serializable dictionary."""
    result: dict[str, object] = {"schema_version": preset.schema_version, "name": preset.name}
    for sec in PORTABLE_SECTIONS:
        result[sec] = dict(preset.sections[sec])
    return result


def serialize_preset_json(preset: Preset) -> str:
    """Deterministically serialize Preset to UTF-8 JSON with trailing newline."""
    return json.dumps(preset_to_dict(preset), indent=2, ensure_ascii=False) + "\n"


def apply_preset_to_scan(preset: Preset, scan: ProjectScanReport) -> ProjectProfile:
    """Merge a portable preset with fresh target-repository scan facts."""
    base = profile_to_dict(build_default_profile(scan))
    for sec in PORTABLE_SECTIONS:
        base[sec] = dict(preset.sections[sec])
    proj = dict(base["project"])  # type: ignore[arg-type]
    arch = dict(base["architecture"])  # type: ignore[arg-type]
    proj["architecture"] = arch["style"]
    base["project"] = proj
    perms = dict(base["permissions"])  # type: ignore[arg-type]
    merged_protected = [".tactics/profile.json", *scan.existing_instructions]
    perms["protected_paths"] = list(dict.fromkeys(merged_protected))
    base["permissions"] = perms
    return parse_profile(base)
