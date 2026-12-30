"""Human-readable and structured data renderers for Milestone 1 CLI output."""

from __future__ import annotations

from ai_tactics.application.use_cases import RosterInitResult
from ai_tactics.domain.doctor import DoctorReport
from ai_tactics.domain.effective_config import EffectiveConfig
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.providers import DetectedProvider
from ai_tactics.domain.roster import RosterConfig
from ai_tactics.domain.scan import scan_report_to_dict


def doctor_to_dict(report: DoctorReport) -> dict[str, object]:
    """Serialize DoctorReport to a JSON-compatible dictionary."""
    return {
        "ok": report.ok,
        "in_repo": report.in_repo,
        "repo_root": report.repo_root,
        "items": [
            {
                "name": item.name,
                "status": item.status.value,
                "summary": item.summary,
                "details": list(item.details),
            }
            for item in report.items
        ],
    }


def render_doctor_text(report: DoctorReport) -> str:
    """Format DoctorReport for human-readable terminal display."""
    lines = ["AI Tactics Doctor", ""]
    for item in report.items:
        tag = item.status.value.upper()
        lines.append(f"[{tag}] {item.name}: {item.summary}")
        for detail in item.details:
            lines.append(f"       - {detail}")
    return "\n".join(lines)


def providers_to_dict(providers: tuple[DetectedProvider, ...]) -> dict[str, object]:
    """Serialize detected providers list for JSON output."""
    return {
        "providers": [
            {
                "name": p.name,
                "executable": p.executable,
                "resolved_path": p.resolved_path,
                "available": p.available,
                "version": p.version,
                "enabled": p.enabled,
                "bindings": list(p.bindings),
                "probe_error": p.probe_error,
                "verified_capabilities": list(p.verified_capabilities),
                "unverified_capabilities": list(p.unverified_capabilities),
            }
            for p in providers
        ]
    }


def render_providers_text(providers: tuple[DetectedProvider, ...]) -> str:
    """Format detected providers table for terminal display."""
    lines = ["Detected AI CLI Providers:"]
    for p in providers:
        state = f"available ({p.version or 'version unknown'})" if p.available else (p.probe_error or "not found")
        enabled = "enabled" if p.enabled else "not configured"
        bind_str = f", bindings: {', '.join(p.bindings)}" if p.bindings else ""
        lines.append(f"  - {p.name:<8} [{state}] ({enabled}{bind_str}, capabilities: unverified)")
    return "\n".join(lines)


def _orchestrator_to_dict(orch: OrchestratorConfig | None) -> dict[str, object] | None:
    if orch is None:
        return None
    return {
        "schema_version": orch.schema_version,
        "diversity": orch.diversity,
        "review_slots": [{"id": s.slot_id, "focus": s.focus} for s in orch.review_slots],
        "setup_commands": [list(c) for c in orch.setup_commands],
        "check_commands": [list(c) for c in orch.check_commands],
        "checks_timeout_seconds": orch.checks_timeout_seconds,
        "paths": {
            "allowed": list(orch.allowed_paths),
            "protected": list(orch.protected_paths),
            "existing_tests": list(orch.existing_tests),
        },
        "limits": {
            "max_fix_cycles": orch.max_fix_cycles,
            "max_debugger_calls": orch.max_debugger_calls,
            "repeat_failures": orch.repeat_failures,
            "agent_timeout_seconds": orch.agent_timeout_seconds,
        },
    }


def effective_config_to_dict(cfg: EffectiveConfig) -> dict[str, object]:
    """Serialize resolved EffectiveConfig for JSON output."""
    return {
        "valid": cfg.is_valid,
        "warnings": list(cfg.warnings),
        "errors": list(cfg.errors),
        "scan": scan_report_to_dict(cfg.scan) if cfg.scan else None,
        "providers": (
            {
                name: {"enabled": e.enabled, "bindings": sorted(e.bindings)}
                for name, e in sorted(cfg.providers_config.providers.items())
            }
            if cfg.providers_config
            else None
        ),
        "roster": (
            {
                "quotas": {k: q.max_calls_per_run for k, q in cfg.roster_config.quotas.items()},
                "roles": {k: list(v) for k, v in cfg.roster_config.roles.items()},
            }
            if cfg.roster_config
            else None
        ),
        "orchestrator": _orchestrator_to_dict(cfg.orchestrator_config),
    }


def render_config_text(cfg: EffectiveConfig) -> str:
    """Format resolved EffectiveConfig summary for terminal display."""
    lines = [f"Effective Configuration (valid={cfg.is_valid}):"]
    if cfg.scan and cfg.scan.vcs.is_git_repo:
        lines.append(f"  Repository: {cfg.scan.vcs.repo_root}")
        langs = ", ".join(f.value for f in cfg.scan.languages) or "none"
        lines.append(f"  Languages:  {langs}")
    else:
        lines.append("  Repository: (outside Git repository)")
    if cfg.orchestrator_config:
        orch = cfg.orchestrator_config
        slots = ", ".join(s.slot_id for s in orch.review_slots) or "none"
        lines.append(f"  Review:     diversity={orch.diversity}, slots=[{slots}]")
        lines.append(f"  Checks:     {len(orch.check_commands)} command(s), timeout={orch.checks_timeout_seconds}s")
        lines.append(f"  Limits:     max_fix_cycles={orch.max_fix_cycles}, max_debugger_calls={orch.max_debugger_calls}")
    else:
        lines.append("  orchestrator.toml: not present")
    if cfg.roster_config:
        roles = ", ".join(f"{r}={list(c)}" for r, c in cfg.roster_config.roles.items())
        lines.append(f"  Roster:     {roles}")
    else:
        lines.append("  roster.toml: not present")
    for warn in cfg.warnings:
        lines.append(f"  [WARN] {warn}")
    for err in cfg.errors:
        lines.append(f"  [ERROR] {err}")
    return "\n".join(lines)


def roster_to_dict(path: str, roster: RosterConfig | None) -> dict[str, object]:
    """Serialize RosterConfig inspection result."""
    if roster is None:
        return {"path": path, "exists": False, "roster": None}
    return {
        "path": path,
        "exists": True,
        "roster": {
            "schema_version": roster.schema_version,
            "profiles": {
                k: {"tool": p.tool, "binding": p.binding, "tier": p.tier, "quota": p.quota}
                for k, p in roster.profiles.items()
            },
            "quotas": {k: {"max_calls_per_run": q.max_calls_per_run} for k, q in roster.quotas.items()},
            "roles": {k: list(v) for k, v in roster.roles.items()},
        },
    }


def render_roster_text(path: str, roster: RosterConfig | None) -> str:
    """Format personal roster for terminal display."""
    if roster is None:
        return f"No roster configured at {path}. Run 'orch roster init --tool <name>' to create one."
    lines = [f"Roster: {path} (schema_version={roster.schema_version})"]
    for role_id, candidates in roster.roles.items():
        lines.append(f"  {role_id:<12} -> {', '.join(candidates)}")
    return "\n".join(lines)


def render_roster_init_text(result: RosterInitResult) -> str:
    """Format `orch roster init` outcome for terminal display."""
    if result.dry_run:
        return f"[dry-run] Would write {result.path} (tool={result.tool}):\n\n{result.content}"
    return f"Wrote roster configuration to {result.path} (tool={result.tool})."
