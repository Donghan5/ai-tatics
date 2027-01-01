"""Human-readable and JSON renderers for Milestone 2 Harness Builder commands."""

from __future__ import annotations

from ai_tactics.application.harness_use_cases import HarnessApplyResult, ValidationResult
from ai_tactics.application.integration_use_cases import IntegrationResult
from ai_tactics.domain.preset import Preset, preset_to_dict


def apply_result_to_dict(res: HarnessApplyResult) -> dict[str, object]:
    """Serialize HarnessApplyResult for --json output."""
    return {
        "repo_root": res.repo_root,
        "mode": res.mode,
        "written": res.written,
        "dry_run": res.dry_run,
        "manual_edits": list(res.manual_edits),
        "files": [{"path": d.path, "status": d.status} for d in res.diffs],
        "diffs": {d.path: d.unified_diff for d in res.diffs if d.unified_diff},
        "notes": list(res.notes),
        "needs_handoff": res.needs_handoff,
    }


def render_apply_result_text(res: HarnessApplyResult) -> str:
    """Format HarnessApplyResult with file status and unified diffs."""
    header = f"[dry-run] Planned harness changes ({res.mode})" if res.dry_run else f"Applied harness ({res.mode})"
    lines = [f"{header} in {res.repo_root}:"]
    for diff in res.diffs:
        lines.append(f"  - {diff.path} [{diff.status}]")
    if res.dry_run:
        for diff in res.diffs:
            if diff.unified_diff:
                lines.append("")
                lines.append(diff.unified_diff.rstrip("\n"))
    if res.manual_edits:
        lines.append(f"  [WARN] Manual edits detected in: {', '.join(res.manual_edits)}")
    lines.extend(f"  [NOTE] {note}" for note in res.notes)
    if res.written and any(d.path == "orchestrator.toml" and d.status == "create" for d in res.diffs):
        lines.append("  Next: review orchestrator.toml, commit it with .tactics/, then run 'orch roster init --tool <cli>'.")
    if res.written and res.needs_handoff:
        lines += ["", "Next: open your AI coding agent in this project and say:", '  "Run `orch handoff` and follow its instructions."']
    return "\n".join(lines)


def validation_result_to_dict(res: ValidationResult) -> dict[str, object]:
    """Serialize ValidationResult for `orch validate --json`."""
    return {
        "repo_root": res.repo_root,
        "valid": res.valid,
        "profile_valid": res.profile_valid,
        "manifest_valid": res.manifest_valid,
        "manual_edits": list(res.manual_edits),
        "warnings": list(res.warnings),
        "errors": list(res.errors),
    }


def render_validation_text(res: ValidationResult) -> str:
    """Format `orch validate` output for terminal display."""
    state = "VALID" if res.valid else "INVALID"
    lines = [f"Validation [{state}] ({res.repo_root}):"]
    lines.append(f"  profile.json:  {'ok' if res.profile_valid else 'invalid/missing'}")
    lines.append(f"  manifest.json: {'ok' if res.manifest_valid else 'invalid'}")
    for warn in res.warnings:
        lines.append(f"  [WARN] {warn}")
    for err in res.errors:
        lines.append(f"  [ERROR] {err}")
    return "\n".join(lines)


def render_preset_list_text(names: tuple[str, ...]) -> str:
    if not names:
        return "No personal presets saved. Run 'orch preset save <name>' inside an initialized project."
    return "Saved presets:\n" + "\n".join(f"  - {name}" for name in names)


def render_preset_show_text(preset: Preset) -> str:
    raw = preset_to_dict(preset)
    lines = [f"Preset: {preset.name} (schema_version={preset.schema_version})"]
    for key, val in raw.items():
        if key in ("schema_version", "name"):
            continue
        lines.append(f"  [{key}] {val}")
    return "\n".join(lines)


def integration_result_to_dict(res: IntegrationResult) -> dict[str, object]:
    """Serialize IntegrationResult for `orch integrate --json`."""
    return {
        "repo_root": res.repo_root,
        "providers": list(res.providers),
        "removed": res.removed,
        "written": res.written,
        "dry_run": res.dry_run,
        "files": [{"path": d.path, "status": d.status} for d in res.diffs],
        "diffs": {d.path: d.unified_diff for d in res.diffs if d.unified_diff},
    }


def render_integration_text(res: IntegrationResult) -> str:
    """Format `orch integrate` summary and unified diffs."""
    action = "remove" if res.removed else "apply"
    prefix = f"[dry-run] Would {action}" if res.dry_run else f"Completed {action}"
    lines = [f"{prefix} integration ({', '.join(res.providers)}) in {res.repo_root}:"]
    for diff in res.diffs:
        lines.append(f"  - {diff.path} [{diff.status}]")
        if res.dry_run and diff.unified_diff:
            lines.append(diff.unified_diff.rstrip("\n"))
    return "\n".join(lines)
