"""Manifest schema, SHA-256 hashing, and manual-edit conflict detection (schema_version = 1)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.harness import (
    ALLOWED_HARNESS_PATHS,
    LEGACY_HARNESS_PATHS,
    PlannedArtifact,
    extract_policy_block,
    replace_policy_block,
)

MANIFEST_SCHEMA_VERSION = 1
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
VALID_OWNERSHIP = frozenset({"generated", "customized"})
VALID_MODES = frozenset({"offline", "ai"})


@dataclass(frozen=True)
class ArtifactRecord:
    """Tracked harness file: orch owns its rules block, and the guide too until someone edits it."""

    path: str
    sha256: str
    ownership: str = "generated"
    policy_sha256: str | None = None


@dataclass(frozen=True)
class ManagedSectionRecord:
    """Tracked managed section inside an existing user instruction file."""

    path: str
    marker_id: str
    sha256: str


@dataclass(frozen=True)
class HarnessManifest:
    """Machine-owned metadata tracking generated harness files (.tactics/manifest.json)."""

    schema_version: int
    generator_version: str
    profile_schema_version: int
    profile_sha256: str
    generation_mode: str
    generated_at: str
    artifacts: tuple[ArtifactRecord, ...]
    managed_sections: tuple[ManagedSectionRecord, ...]


def compute_sha256(text: str) -> str:
    """Return hex SHA-256 digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_sha256(val: object, field: str) -> str:
    if not isinstance(val, str) or not SHA256_PATTERN.match(val):
        raise ConfigValidationError(f"manifest.json '{field}' must be a 64-char hex sha256.")
    return val


def _parse_artifacts(raw_arts: object) -> tuple[ArtifactRecord, ...]:
    if not isinstance(raw_arts, list):
        raise ConfigValidationError("manifest.json 'artifacts' must be a list.")
    seen: set[str] = set()
    records: list[ArtifactRecord] = []
    for entry in raw_arts:
        if not isinstance(entry, dict) or set(entry) - {"path", "sha256", "ownership", "policy_sha256"}:
            raise ConfigValidationError("Invalid artifact entry in manifest.json.")
        path = entry.get("path")
        if not isinstance(path, str) or path not in ALLOWED_HARNESS_PATHS | LEGACY_HARNESS_PATHS:
            raise ConfigValidationError(f"Disallowed artifact path in manifest.json: {path!r}")
        if path in seen:
            raise ConfigValidationError(f"Duplicate artifact path in manifest.json: {path!r}")
        seen.add(path)
        sha = _require_sha256(entry.get("sha256"), f"artifacts[{path}].sha256")
        ownership = entry.get("ownership", "generated")
        if not isinstance(ownership, str) or ownership not in VALID_OWNERSHIP:
            raise ConfigValidationError(f"Unsupported artifact ownership in manifest.json: {ownership!r}")
        policy = entry.get("policy_sha256")
        policy_sha = None if policy is None else _require_sha256(policy, f"artifacts[{path}].policy_sha256")
        records.append(ArtifactRecord(path, sha, ownership, policy_sha))
    return tuple(records)


def _parse_managed_sections(raw_secs: object) -> tuple[ManagedSectionRecord, ...]:
    if not isinstance(raw_secs, list):
        raise ConfigValidationError("manifest.json 'managed_sections' must be a list.")
    records: list[ManagedSectionRecord] = []
    for entry in raw_secs:
        if not isinstance(entry, dict) or set(entry) - {"path", "marker_id", "sha256"}:
            raise ConfigValidationError("Invalid managed_sections entry in manifest.json.")
        path, marker = entry.get("path"), entry.get("marker_id")
        if not isinstance(path, str) or not path.strip() or ".." in path or path.startswith("/"):
            raise ConfigValidationError(f"Invalid managed_section path: {path!r}")
        if not isinstance(marker, str) or not marker.strip():
            raise ConfigValidationError("managed_section 'marker_id' must be a non-empty string.")
        sha = _require_sha256(entry.get("sha256"), f"managed_sections[{path}].sha256")
        records.append(ManagedSectionRecord(path, marker, sha))
    return tuple(records)


def parse_manifest(raw: dict[str, object]) -> HarnessManifest:
    """Strictly validate .tactics/manifest.json (schema_version = 1)."""
    required = {
        "schema_version", "generator_version", "profile_schema_version",
        "profile_sha256", "generation_mode", "generated_at", "artifacts", "managed_sections",
    }
    unknown = set(raw) - required
    if unknown:
        raise ConfigValidationError(f"Unknown keys in manifest.json: {sorted(unknown)}")
    missing = required - set(raw)
    if missing:
        raise ConfigValidationError(f"Missing required keys in manifest.json: {sorted(missing)}")
    if type(raw["schema_version"]) is not int or raw["schema_version"] != MANIFEST_SCHEMA_VERSION:
        raise ConfigValidationError(f"manifest.json schema_version must be integer {MANIFEST_SCHEMA_VERSION}.")
    if type(raw["profile_schema_version"]) is not int or raw["profile_schema_version"] < 1:
        raise ConfigValidationError("manifest.json 'profile_schema_version' must be an integer >= 1.")
    gen_ver, gen_at, mode = raw["generator_version"], raw["generated_at"], raw["generation_mode"]
    if not isinstance(gen_ver, str) or not gen_ver.strip():
        raise ConfigValidationError("manifest.json 'generator_version' must be a non-empty string.")
    if not isinstance(gen_at, str) or not gen_at.strip():
        raise ConfigValidationError("manifest.json 'generated_at' must be a non-empty string.")
    if not isinstance(mode, str) or mode not in VALID_MODES:
        raise ConfigValidationError(f"manifest.json 'generation_mode' must be one of {sorted(VALID_MODES)}.")
    return HarnessManifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        generator_version=gen_ver,
        profile_schema_version=raw["profile_schema_version"],
        profile_sha256=_require_sha256(raw["profile_sha256"], "profile_sha256"),
        generation_mode=mode,
        generated_at=gen_at,
        artifacts=_parse_artifacts(raw["artifacts"]),
        managed_sections=_parse_managed_sections(raw["managed_sections"]),
    )


def _artifact_record_to_dict(record: ArtifactRecord) -> dict[str, str]:
    entry = {"path": record.path, "sha256": record.sha256, "ownership": record.ownership}
    if record.policy_sha256 is not None:
        entry["policy_sha256"] = record.policy_sha256
    return entry


def build_artifact_record(artifact: PlannedArtifact) -> ArtifactRecord:
    """Record the file hash, the hash of its rules block, and who owns the guide."""
    content = artifact.content or ""
    ownership = "customized" if artifact.is_customized else "generated"
    return ArtifactRecord(
        artifact.path, compute_sha256(content), ownership, compute_sha256(extract_policy_block(content))
    )


def find_artifact_record(manifest: HarnessManifest | None, path: str) -> ArtifactRecord | None:
    """Return the tracked record for a path, if any."""
    return next((a for a in manifest.artifacts if a.path == path), None) if manifest else None


def has_customized_guide(record: ArtifactRecord | None, current: str | None) -> bool:
    """Return whether someone edited a tracked harness outside its intact rules block."""
    if record is None or current is None or _has_modified_rules(record, current):
        return False
    return record.ownership == "customized" or compute_sha256(current) != record.sha256


def preserve_customized_guide(
    planned: PlannedArtifact, record: ArtifactRecord | None, current: str | None
) -> PlannedArtifact:
    """Update only the rules block when an agent or person has written the guide."""
    if current is None or planned.content is None or not has_customized_guide(record, current):
        return planned
    updated = replace_policy_block(current, extract_policy_block(planned.content))
    return PlannedArtifact(planned.path, updated, is_customized=True)


def plan_legacy_removals(manifest: HarnessManifest | None) -> tuple[PlannedArtifact, ...]:
    """Plan deletion of tracked files from the earlier five-file layout."""
    tracked = manifest.artifacts if manifest else ()
    return tuple(PlannedArtifact(a.path, None) for a in tracked if a.path in LEGACY_HARNESS_PATHS)


def serialize_manifest_json(manifest: HarnessManifest) -> str:
    """Deterministically serialize HarnessManifest to UTF-8 JSON."""
    payload = {
        "schema_version": manifest.schema_version,
        "generator_version": manifest.generator_version,
        "profile_schema_version": manifest.profile_schema_version,
        "profile_sha256": manifest.profile_sha256,
        "generation_mode": manifest.generation_mode,
        "generated_at": manifest.generated_at,
        "artifacts": [
            _artifact_record_to_dict(a) for a in manifest.artifacts
        ],
        "managed_sections": [
            {"path": s.path, "marker_id": s.marker_id, "sha256": s.sha256}
            for s in manifest.managed_sections
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _has_modified_rules(record: ArtifactRecord, content: str) -> bool:
    if record.policy_sha256 is None:
        return compute_sha256(content) != record.sha256
    return compute_sha256(extract_policy_block(content)) != record.policy_sha256


def detect_manual_edits(
    manifest: HarnessManifest | None,
    current_files: dict[str, str | None],
) -> tuple[str, ...]:
    """Return relative paths of generated artifacts whose orch-owned content was changed."""
    if manifest is None:
        return ()
    modified: list[str] = []
    for record in manifest.artifacts:
        content = current_files.get(record.path)
        if content is not None and _has_modified_rules(record, content):
            modified.append(record.path)
    return tuple(sorted(modified))
