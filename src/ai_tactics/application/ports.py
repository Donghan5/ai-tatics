"""Narrow Protocol ports defining boundaries between application and adapters."""

from __future__ import annotations

from typing import Protocol

from ai_tactics.domain.observability import FindingJudgementEvent, HistoryEntry, HistoryLoadResult
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.providers import DetectedProvider, ProvidersConfig
from ai_tactics.domain.roster import RosterConfig
from ai_tactics.domain.scan import ProjectScanReport


class SystemInfoPort(Protocol):
    """Read-only probes for Python and Git availability."""

    def get_python_version(self) -> tuple[int, int, int]: ...

    def get_git_version(self) -> str | None: ...


class ClockPort(Protocol):
    """UTC timestamp provider for deterministic testing."""

    def now_utc_iso(self) -> str: ...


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


class HarnessProviderPort(Protocol):
    """Provider-agnostic AI CLI adapter for structured harness generation (no direct file writes)."""

    def generate_harness(
        self,
        provider_name: str,
        executable: str,
        request_payload: dict[str, object],
        repo_root: str,
        extra_args: tuple[str, ...] = (),
        timeout_seconds: float = 120.0,
    ) -> str: ...


class AgentLauncherPort(Protocol):
    """Opens a user-controlled coding agent session in the current terminal."""

    def resolve_executable(self, executable: str, repo_root: str) -> str | None: ...

    def open_session(self, command: tuple[str, ...], working_dir: str) -> None: ...


class HarnessStorePort(Protocol):
    """Persistence port for .tactics/ profile, manifest, derived artifacts, and integrations."""

    def read_project_file(
        self, repo_root: str, rel_path: str, allowed_paths: frozenset[str] | None = None
    ) -> str | None: ...

    def load_manifest_raw(self, repo_root: str) -> tuple[dict[str, object] | None, str | None]: ...

    def apply_files_atomically(
        self, repo_root: str, files: dict[str, str | None], allowed_paths: frozenset[str]
    ) -> tuple[str, ...]: ...


class PresetStorePort(Protocol):
    """Persistence port for portable presets in ~/.config/orch/presets/."""

    def list_presets(self) -> tuple[str, ...]: ...

    def load_preset_raw(self, name: str) -> dict[str, object]: ...

    def save_preset_json(self, name: str, content: str, overwrite: bool = False) -> str: ...

    def read_external_json(self, file_path: str) -> dict[str, object]: ...

    def write_external_file(self, file_path: str, content: str, overwrite: bool = False) -> str: ...


class DraftStorePort(Protocol):
    """Persistence port for resumable interview drafts in ~/.local/state/orch/."""

    def load_draft(self, repo_root: str) -> dict[str, object] | None: ...

    def save_draft(self, repo_root: str, draft: dict[str, object]) -> str: ...

    def clear_draft(self, repo_root: str) -> None: ...


class HistoryStorePort(Protocol):
    """Typed local observability history store (~/.local/state/orch/<repo-id>/history.jsonl)."""

    def save_entry(self, repo_root: str, entry: HistoryEntry) -> bool: ...

    def append_judgement(self, repo_root: str, event: FindingJudgementEvent) -> None: ...

    def load_history(self, repo_root: str) -> HistoryLoadResult: ...
