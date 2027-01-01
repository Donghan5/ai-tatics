"""Read-only local AI CLI executable detector (--version probe only)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ai_tactics.adapters.subprocess_runner import run_safe_command
from ai_tactics.domain.providers import (
    DEFAULT_UNVERIFIED_CAPABILITIES,
    KNOWN_PROVIDERS,
    DetectedProvider,
    ProvidersConfig,
)


def _is_inside_directory(resolved_path: str, directory: str) -> bool:
    try:
        base = Path(directory).resolve()
        candidate = Path(resolved_path).resolve()
        return candidate == base or base in candidate.parents
    except OSError:
        return True


def resolve_safe_executable(executable: str, repo_root: str | None) -> tuple[str | None, str | None]:
    """Resolve an executable on PATH, refusing relative paths and files inside the repository."""
    if not os.path.isabs(executable) and (os.sep in executable or (os.altsep and os.altsep in executable)):
        return None, "Refused relative executable path."
    resolved = shutil.which(executable)
    if not resolved:
        return None, None
    if repo_root and _is_inside_directory(resolved, repo_root):
        return None, f"Refused executable resolving inside repository: {resolved}"
    return resolved, None


def _probe_version(executable_path: str) -> tuple[str | None, str | None]:
    res = run_safe_command([executable_path, "--version"], timeout_seconds=5.0)
    if res.timed_out:
        return None, "version probe timed out"
    if res.error:
        return None, res.error
    output = (res.stdout or res.stderr).strip()
    if res.returncode != 0 or not output:
        return None, f"version probe exited with code {res.returncode}"
    return output.splitlines()[0].strip()[:120], None


class ProviderDetectorAdapter:
    """Detects available local AI CLIs without invoking any model."""

    def detect_providers(
        self, providers_config: ProvidersConfig | None, repo_root: str | None = None
    ) -> tuple[DetectedProvider, ...]:
        configured = providers_config.providers if providers_config else {}
        names: list[str] = list(KNOWN_PROVIDERS)
        for custom in sorted(configured):
            if custom not in names:
                names.append(custom)
        results: list[DetectedProvider] = []
        for name in names:
            entry = configured.get(name)
            executable = entry.executable if entry else name
            enabled = entry.enabled if entry else False
            bindings = tuple(sorted(entry.bindings)) if entry else ()
            if entry is not None and not entry.enabled:
                results.append(
                    DetectedProvider(name, executable, None, False, None, False, (), DEFAULT_UNVERIFIED_CAPABILITIES, bindings, "disabled in providers.toml")
                )
                continue
            resolved, res_err = resolve_safe_executable(executable, repo_root)
            version, probe_err = _probe_version(resolved) if resolved else (None, res_err)
            available = resolved is not None and probe_err is None
            results.append(
                DetectedProvider(name, executable, resolved, available, version, enabled, (), DEFAULT_UNVERIFIED_CAPABILITIES, bindings, probe_err)
            )
        return tuple(results)
