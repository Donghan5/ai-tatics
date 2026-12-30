"""Milestone 1 application use cases."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.application.ports import (
    ConfigStorePort,
    ProjectScannerPort,
    ProviderDetectorPort,
    SystemInfoPort,
)
from ai_tactics.domain.doctor import DoctorReport, evaluate_doctor_report
from ai_tactics.domain.effective_config import EffectiveConfig, resolve_effective_config
from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.providers import DetectedProvider
from ai_tactics.domain.roster import RosterConfig, build_single_tool_roster, render_roster_toml


@dataclass(frozen=True)
class RosterInitResult:
    """Outcome of `orch roster init`."""

    path: str
    tool: str
    written: bool
    dry_run: bool
    content: str


class FoundationUseCases:
    """Use cases for Milestone 1: doctor, providers, config, and roster management."""

    def __init__(
        self,
        system_info: SystemInfoPort,
        scanner: ProjectScannerPort,
        provider_detector: ProviderDetectorPort,
        config_store: ConfigStorePort,
    ) -> None:
        self._system_info = system_info
        self._scanner = scanner
        self._provider_detector = provider_detector
        self._config_store = config_store

    def load_effective_config(self, working_dir: str) -> EffectiveConfig:
        """Scan directory (if repo) and load/validate all applicable configurations."""
        scan = self._scanner.scan_directory(working_dir)
        errors: list[str] = []
        providers_cfg, prov_err = self._config_store.load_providers_config()
        if prov_err:
            errors.append(prov_err)
        roster_cfg, roster_err = self._config_store.load_roster_config()
        if roster_err:
            errors.append(roster_err)
        orch_cfg = None
        profile_raw = None
        if scan.vcs.is_git_repo and scan.vcs.repo_root:
            orch_cfg, orch_err = self._config_store.load_orchestrator_config(scan.vcs.repo_root)
            if orch_err:
                errors.append(orch_err)
            profile_raw, prof_err = self._config_store.load_project_profile_raw(scan.vcs.repo_root)
            if prof_err:
                errors.append(prof_err)
        return resolve_effective_config(
            scan=scan,
            providers_config=providers_cfg,
            roster_config=roster_cfg,
            orchestrator_config=orch_cfg,
            profile_raw=profile_raw,
            parse_errors=tuple(errors),
        )

    def run_doctor(self, working_dir: str) -> DoctorReport:
        """Run environment, provider, repository, and configuration diagnostics."""
        effective = self.load_effective_config(working_dir)
        repo_root = effective.scan.vcs.repo_root if effective.scan else None
        detected = self._provider_detector.detect_providers(effective.providers_config, repo_root=repo_root)
        return evaluate_doctor_report(
            python_version=self._system_info.get_python_version(),
            git_version=self._system_info.get_git_version(),
            detected_providers=detected,
            effective=effective,
        )

    def list_providers(self) -> tuple[DetectedProvider, ...]:
        """Detect local AI CLI executables and merge with personal providers.toml."""
        providers_cfg, prov_err = self._config_store.load_providers_config()
        if prov_err:
            raise ConfigValidationError(prov_err)
        return self._provider_detector.detect_providers(providers_cfg)

    def show_roster(self) -> tuple[str, RosterConfig | None]:
        """Return roster file path and validated RosterConfig if present."""
        roster_cfg, roster_err = self._config_store.load_roster_config()
        if roster_err:
            raise ConfigValidationError(roster_err)
        return self._config_store.get_roster_path(), roster_cfg

    def init_roster(
        self,
        tool: str | None,
        dry_run: bool = False,
        force: bool = False,
    ) -> RosterInitResult:
        """Create a single-tool roster.toml safely without overwriting existing config."""
        path = self._config_store.get_roster_path()
        if self._config_store.roster_exists() and not force and not dry_run:
            raise ConfigValidationError(
                f"Roster already exists at {path}. Use --force to overwrite or --dry-run to preview."
            )
        chosen = tool or self._infer_single_tool()
        roster = build_single_tool_roster(chosen)
        content = render_roster_toml(roster)
        if dry_run:
            return RosterInitResult(path=path, tool=chosen, written=False, dry_run=True, content=content)
        saved_path = self._config_store.save_roster_toml(content, overwrite=force)
        return RosterInitResult(path=saved_path, tool=chosen, written=True, dry_run=False, content=content)

    def _infer_single_tool(self) -> str:
        detected = [p for p in self.list_providers() if p.available]
        if len(detected) == 1:
            return detected[0].name
        if not detected:
            raise ConfigValidationError(
                "No AI CLI detected in PATH. Specify a tool explicitly with '--tool <name>'."
            )
        names = ", ".join(p.name for p in detected)
        raise ConfigValidationError(
            f"Multiple AI CLIs detected ({names}). Specify one with '--tool <name>'."
        )
