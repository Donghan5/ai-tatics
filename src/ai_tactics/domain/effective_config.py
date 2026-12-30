"""Effective configuration resolution and cross-file validation."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.providers import ProvidersConfig
from ai_tactics.domain.roster import RosterConfig
from ai_tactics.domain.scan import ProjectScanReport


@dataclass(frozen=True)
class EffectiveConfig:
    """Resolved runtime configuration combining facts, project policy, and personal config."""

    scan: ProjectScanReport | None
    providers_config: ProvidersConfig | None
    roster_config: RosterConfig | None
    orchestrator_config: OrchestratorConfig | None
    warnings: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def _role_worst_case_calls(role: str, orch: OrchestratorConfig) -> int:
    if role == "planner":
        return 1
    if role == "debugger":
        return orch.max_debugger_calls
    return 1 + orch.max_fix_cycles


def _check_roster_against_orchestrator(
    roster: RosterConfig,
    orch: OrchestratorConfig,
    warnings: list[str],
    errors: list[str],
) -> None:
    required_roles = ["planner", "implementer", *(slot.slot_id for slot in orch.review_slots)]
    for role in required_roles:
        if not roster.roles.get(role):
            errors.append(f"Role '{role}' has no configured candidates in roster.toml.")
    quota_roles: dict[str, list[str]] = {}
    quota_demand: dict[str, int] = {}
    all_roles = [*required_roles, "debugger"] if roster.roles.get("debugger") else required_roles
    for role in all_roles:
        candidates = roster.roles.get(role, ())
        if not candidates:
            continue
        quota_name = roster.profiles[candidates[0]].quota
        quota_roles.setdefault(quota_name, []).append(role)
        quota_demand[quota_name] = quota_demand.get(quota_name, 0) + _role_worst_case_calls(role, orch)
    for quota_name, roles in sorted(quota_roles.items()):
        if len(roles) > 1:
            warnings.append(f"Shared quota group '{quota_name}' used by roles: {', '.join(roles)}.")
        limit = roster.quotas[quota_name].max_calls_per_run
        demand = quota_demand[quota_name]
        if limit < demand:
            warnings.append(
                f"Quota '{quota_name}' max_calls_per_run={limit} is below worst-case demand "
                f"({demand}) for roles: {', '.join(roles)}."
            )


def _check_roster_against_providers(
    roster: RosterConfig | None,
    providers_cfg: ProvidersConfig | None,
    warnings: list[str],
    errors: list[str],
) -> None:
    if roster is None or providers_cfg is None:
        return
    for prof_name, prof in sorted(roster.profiles.items()):
        entry = providers_cfg.providers.get(prof.tool)
        if entry is None:
            warnings.append(f"Roster profile '{prof_name}' uses tool '{prof.tool}' not declared in providers.toml.")
            continue
        if not entry.enabled:
            warnings.append(f"Roster profile '{prof_name}' uses disabled provider '{prof.tool}'.")
        if entry.bindings and prof.binding not in entry.bindings:
            errors.append(
                f"Roster profile '{prof_name}' references unknown binding '{prof.binding}' "
                f"for provider '{prof.tool}'."
            )


def _check_profile_consistency(
    profile_raw: dict[str, object] | None,
    orch: OrchestratorConfig | None,
    errors: list[str],
) -> None:
    if profile_raw is None or orch is None:
        return
    workflow = profile_raw.get("workflow")
    if not isinstance(workflow, dict):
        return
    req_reviewers = workflow.get("independent_reviewers")
    if type(req_reviewers) is int and len(orch.review_slots) < req_reviewers:
        errors.append(
            f"profile.json requires {req_reviewers} independent_reviewers, "
            f"but orchestrator.toml defines only {len(orch.review_slots)}."
        )
    prof_fix = workflow.get("max_fix_cycles")
    if type(prof_fix) is int and prof_fix != orch.max_fix_cycles:
        errors.append(
            f"profile.json max_fix_cycles ({prof_fix}) conflicts with "
            f"orchestrator.toml ({orch.max_fix_cycles})."
        )


def resolve_effective_config(
    scan: ProjectScanReport | None,
    providers_config: ProvidersConfig | None,
    roster_config: RosterConfig | None,
    orchestrator_config: OrchestratorConfig | None,
    profile_raw: dict[str, object] | None = None,
    parse_errors: tuple[str, ...] = (),
) -> EffectiveConfig:
    """Resolve effective configuration and collect cross-file warnings and errors."""
    warnings: list[str] = []
    errors: list[str] = list(parse_errors)
    if scan is not None and scan.vcs.git_error:
        errors.append(f"Git repository probe failed: {scan.vcs.git_error}")
    if orchestrator_config is not None:
        if len(orchestrator_config.review_slots) < 2:
            warnings.append(
                f"Reduced-assurance workflow: only {len(orchestrator_config.review_slots)} "
                "review slot(s) configured (recommended default is 2)."
            )
        if "**" in orchestrator_config.allowed_paths:
            warnings.append("orchestrator.toml [paths].allowed contains '**'; narrow scope before running.")
        if roster_config is not None:
            _check_roster_against_orchestrator(roster_config, orchestrator_config, warnings, errors)
    _check_roster_against_providers(roster_config, providers_config, warnings, errors)
    _check_profile_consistency(profile_raw, orchestrator_config, errors)
    return EffectiveConfig(
        scan=scan,
        providers_config=providers_config,
        roster_config=roster_config,
        orchestrator_config=orchestrator_config,
        warnings=tuple(warnings),
        errors=tuple(errors),
    )
