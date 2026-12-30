"""Narrow Protocol ports defining boundaries between application and adapters."""

from __future__ import annotations

from typing import Protocol

from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.providers import DetectedProvider, ProvidersConfig
from ai_tactics.domain.roster import RosterConfig
from ai_tactics.domain.scan import ProjectScanReport


class SystemInfoPort(Protocol):
    """Read-only probes for Python and Git availability."""

    def get_python_version(self) -> tuple[int, int, int]: ...

    def get_git_version(self) -> str | None: ...


class ProjectScannerPort(Protocol):
    """Deterministic read-only repository scanner."""

    def scan_directory(self, directory: str) -> ProjectScanReport: ...


class ProviderDetectorPort(Protocol):
    """Read-only detector for local AI CLI executables."""

    def detect_providers(
        self, providers_config: ProvidersConfig | None, repo_root: str | None = None
    ) -> tuple[DetectedProvider, ...]: ...


class ConfigStorePort(Protocol):
    """Persistence port for personal and project configuration files."""

    def load_providers_config(self) -> tuple[ProvidersConfig | None, str | None]: ...

    def load_roster_config(self) -> tuple[RosterConfig | None, str | None]: ...

    def load_orchestrator_config(
        self, repo_root: str
    ) -> tuple[OrchestratorConfig | None, str | None]: ...

    def load_project_profile_raw(
        self, repo_root: str
    ) -> tuple[dict[str, object] | None, str | None]: ...

    def get_roster_path(self) -> str: ...

    def roster_exists(self) -> bool: ...

    def save_roster_toml(self, content: str, overwrite: bool = False) -> str: ...
