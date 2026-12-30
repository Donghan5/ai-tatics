"""Pure domain contracts for AI-assisted harness generation (SPEC §12)."""

from __future__ import annotations

import json
import re

from ai_tactics.domain.errors import ExecutionError, UnsafePathError
from ai_tactics.domain.harness import (
    ALLOWED_HARNESS_PATHS,
    PlannedArtifact,
    extract_policy_block,
    render_offline_harness,
)
from ai_tactics.domain.profile import (
    SECRET_OR_PERSONAL_PATTERNS,
    ProjectProfile,
    profile_to_dict,
)
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.scan import ProjectScanReport

AI_HARNESS_SCHEMA_VERSION = 1
DEFAULT_MAX_ARTIFACT_BYTES = 32768
DEFAULT_MAX_TOTAL_BYTES = 131072
RESERVED_MARKERS = (
    "<!-- ai-tactics:policy:begin -->",
    "<!-- ai-tactics:policy:end -->",
    "<!-- ai-tactics:begin -->",
    "<!-- ai-tactics:end -->",
)


def build_harness_request_envelope(
    profile: ProjectProfile,
    scan: ProjectScanReport | None,
    requested_artifacts: tuple[str, ...] | None = None,
    max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> dict[str, object]:
    """Construct a sanitized v1 structured generation request for an approved AI provider."""
    targets = requested_artifacts or tuple(sorted(ALLOWED_HARNESS_PATHS))
    for path in targets:
        if path not in ALLOWED_HARNESS_PATHS:
            raise UnsafePathError(f"Requested artifact path '{path}' is outside the allowlist.")
    project_context = {
        "name": profile.project.name,
        "languages": list(profile.project.languages),
        "build_systems": [f.value for f in scan.build_systems] if scan else [],
        "test_frameworks": [f.value for f in scan.test_frameworks] if scan else [],
        "existing_instruction_files": list(scan.existing_instructions) if scan else [],
        "architecture_indicators": [f.value for f in scan.architecture_indicators] if scan else [],
    }
    return {
        "schema_version": AI_HARNESS_SCHEMA_VERSION,
        "project_context": project_context,
        "profile": profile_to_dict(profile),
        "requested_artifacts": list(targets),
        "constraints": {
            "max_artifact_bytes": max_artifact_bytes,
            "max_total_bytes": max_total_bytes,
            "must_not_weaken_mandatory_policies": True,
            "no_direct_file_writes": True,
        },
    }


def _check_permission_expansion(path: str, content: str, profile: ProjectProfile | None) -> None:
    if profile is None:
        return
    perms = profile.permissions
    checks = (
        (not perms.git_push, r"\bgit_push\s*:\s*true\b|\bgit\s+push\b", "git_push"),
        (not perms.deploy, r"\bdeploy\s*:\s*true\b", "deploy"),
        (not perms.modify_environment, r"\bmodify_environment\s*:\s*true\b", "modify_environment"),
        (not perms.modify_database, r"\bmodify_database\s*:\s*true\b", "modify_database"),
    )
    for forbidden, pattern, label in checks:
        if forbidden and re.search(pattern, content, re.IGNORECASE):
            raise UnsafePathError(
                f"AI artifact '{path}' attempted to expand disabled permission '{label}'."
            )


def _check_untrusted_content(
    path: str, content: str, max_bytes: int, profile: ProjectProfile | None = None
) -> int:
    try:
        raw_bytes = len(content.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Invalid Unicode in '{path}': {exc}") from exc
    if raw_bytes > max_bytes:
        raise ExecutionError(
            "PROVIDER_OUTPUT_TOO_LARGE",
            f"AI artifact '{path}' exceeds per-artifact byte limit ({raw_bytes} > {max_bytes}).",
        )
    for marker in RESERVED_MARKERS:
        if marker in content:
            raise UnsafePathError(f"AI artifact '{path}' attempted to inject reserved marker '{marker}'.")
    for pat in SECRET_OR_PERSONAL_PATTERNS:
        if pat.search(content):
            raise UnsafePathError(f"AI artifact '{path}' contains a disallowed secret or personal path.")
    _check_permission_expansion(path, content, profile)
    return raw_bytes


def _parse_artifact_entry(
    entry: object,
    requested_artifacts: frozenset[str],
    seen: set[str],
    max_artifact_bytes: int,
    profile: ProjectProfile | None,
) -> tuple[PlannedArtifact, int]:
    if not isinstance(entry, dict) or set(entry) != {"path", "content"}:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "Each AI artifact must have exact keys 'path' and 'content'.")
    path, content = entry["path"], entry["content"]
    if not isinstance(path, str) or not isinstance(content, str):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "AI artifact 'path' and 'content' must be strings.")
    if path not in requested_artifacts or path not in ALLOWED_HARNESS_PATHS:
        raise UnsafePathError(f"AI response proposed disallowed path: '{path}'")
    if path in seen:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"AI response contains duplicate artifact path: '{path}'")
    seen.add(path)
    byte_size = _check_untrusted_content(path, content, max_artifact_bytes, profile)
    return PlannedArtifact(path, content.rstrip() + "\n"), byte_size


def parse_ai_harness_response(
    raw_text: str,
    requested_artifacts: frozenset[str] = ALLOWED_HARNESS_PATHS,
    max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    profile: ProjectProfile | None = None,
) -> tuple[PlannedArtifact, ...]:
    """Strictly parse and validate untrusted JSON output from an AI provider CLI."""
    try:
        payload = json.loads(raw_text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"AI provider returned malformed JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "AI provider response must be a JSON object.")
    unknown = set(payload) - {"schema_version", "artifacts"}
    if unknown:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", f"Unknown keys in AI response: {sorted(unknown)}")
    version = payload.get("schema_version")
    if type(version) is not int or version != AI_HARNESS_SCHEMA_VERSION:
        raise ExecutionError(
            "PROVIDER_MALFORMED_OUTPUT",
            f"AI response schema_version must be integer {AI_HARNESS_SCHEMA_VERSION}, got {version!r}.",
        )
    raw_arts = payload.get("artifacts")
    if not isinstance(raw_arts, list) or not raw_arts:
        raise ExecutionError("PROVIDER_MALFORMED_OUTPUT", "AI response 'artifacts' must be a non-empty list.")
    seen: set[str] = set()
    total_bytes = 0
    results: list[PlannedArtifact] = []
    for entry in raw_arts:
        artifact, size = _parse_artifact_entry(entry, requested_artifacts, seen, max_artifact_bytes, profile)
        total_bytes += size
        if total_bytes > max_total_bytes:
            raise ExecutionError(
                "PROVIDER_OUTPUT_TOO_LARGE",
                f"AI response exceeds total byte limit ({total_bytes} > {max_total_bytes}).",
            )
        results.append(artifact)
    return tuple(results)


def merge_ai_with_mandatory_policies(
    profile: ProjectProfile,
    scan: ProjectScanReport | None,
    orch: OrchestratorConfig | None,
    ai_artifacts: tuple[PlannedArtifact, ...],
    max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> tuple[PlannedArtifact, ...]:
    """Prepend deterministic Python mandatory policy blocks and re-verify final byte ceilings."""
    offline_map = {a.path: a.content for a in render_offline_harness(profile, scan, orch)}
    ai_map = {a.path: a.content or "" for a in ai_artifacts}
    merged: list[PlannedArtifact] = []
    total_final = 0
    for path, offline_content in offline_map.items():
        if path not in ai_map:
            final_text = offline_content
        else:
            policy_block = extract_policy_block(offline_content)
            title_line = offline_content.splitlines()[0] if offline_content.splitlines() else f"# {path}"
            ai_body = ai_map[path].lstrip("\n")
            final_text = f"{title_line}\n\n{policy_block}\n{ai_body}".rstrip() + "\n"
        size = len(final_text.encode("utf-8"))
        if size > max_artifact_bytes:
            raise ExecutionError(
                "PROVIDER_OUTPUT_TOO_LARGE",
                f"Final merged artifact '{path}' exceeds byte limit ({size} > {max_artifact_bytes}).",
            )
        total_final += size
        if total_final > max_total_bytes:
            raise ExecutionError(
                "PROVIDER_OUTPUT_TOO_LARGE",
                f"Final merged harness exceeds total byte limit ({total_final} > {max_total_bytes}).",
            )
        merged.append(PlannedArtifact(path, final_text))
    return tuple(merged)
