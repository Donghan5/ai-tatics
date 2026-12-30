"""TOML and JSON configuration persistence with symlink refusal and atomic writes."""

from __future__ import annotations

import errno
import json
import os
import tempfile
import tomllib
from pathlib import Path

from ai_tactics.adapters.paths import resolve_config_dir
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, UnsafePathError
from ai_tactics.domain.project_config import OrchestratorConfig, parse_orchestrator_config
from ai_tactics.domain.providers import ProvidersConfig, parse_providers_config
from ai_tactics.domain.roster import RosterConfig, parse_roster_config


def _read_toml_safe(path: Path) -> dict[str, object] | None:
    if path.is_symlink():
        raise UnsafePathError(f"Refusing to read symlink configuration file: {path}")
    if not path.exists():
        return None
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigValidationError(f"Failed to read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"Configuration file {path} must be a TOML table.")
    return raw


def _write_text_atomically(path: Path, content: str, mode: int = 0o600, overwrite: bool = True) -> None:
    if path.is_symlink():
        raise UnsafePathError(f"Refusing to write through symlink: {path}")
    parent = path.parent
    if parent.is_symlink():
        raise UnsafePathError(f"Refusing to write inside symlink directory: {parent}")
    try:
        parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(parent))
    except OSError as exc:
        raise ExecutionError("WRITE_FAILED", f"Failed to prepare write for {path}: {exc}") from exc
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        if overwrite:
            os.replace(tmp_path, path)
        else:
            os.link(tmp_path, path)
            tmp_path.unlink(missing_ok=True)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        if not overwrite and exc.errno == errno.EEXIST:
            raise ConfigValidationError(f"File already exists at {path}.") from exc
        raise ExecutionError("WRITE_FAILED", f"Failed to write {path}: {exc}") from exc
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


class TomlConfigStoreAdapter:
    """Implements ConfigStorePort over XDG personal configs and repository files."""

    def __init__(self, config_dir: Path | None = None) -> None:
        self._config_dir = config_dir

    def _personal_dir(self) -> Path:
        return self._config_dir if self._config_dir is not None else resolve_config_dir()

    def load_providers_config(self) -> tuple[ProvidersConfig | None, str | None]:
        path = self._personal_dir() / "providers.toml"
        try:
            raw = _read_toml_safe(path)
            return (parse_providers_config(raw), None) if raw is not None else (None, None)
        except (ConfigValidationError, UnsafePathError) as exc:
            return None, exc.message

    def load_roster_config(self) -> tuple[RosterConfig | None, str | None]:
        path = self._personal_dir() / "roster.toml"
        try:
            raw = _read_toml_safe(path)
            return (parse_roster_config(raw), None) if raw is not None else (None, None)
        except (ConfigValidationError, UnsafePathError) as exc:
            return None, exc.message

    def load_orchestrator_config(
        self, repo_root: str
    ) -> tuple[OrchestratorConfig | None, str | None]:
        path = Path(repo_root) / "orchestrator.toml"
        try:
            raw = _read_toml_safe(path)
            return (parse_orchestrator_config(raw), None) if raw is not None else (None, None)
        except (ConfigValidationError, UnsafePathError) as exc:
            return None, exc.message

    def load_project_profile_raw(
        self, repo_root: str
    ) -> tuple[dict[str, object] | None, str | None]:
        tactics_dir = Path(repo_root) / ".tactics"
        if tactics_dir.is_symlink():
            return None, f"Refusing to traverse symlink directory: {tactics_dir}"
        path = tactics_dir / "profile.json"
        if path.is_symlink():
            return None, f"Refusing to read symlink profile file: {path}"
        if not path.exists():
            return None, None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Failed to read {path}: {exc}"
        if not isinstance(raw, dict):
            return None, f"{path} must contain a JSON object."
        return raw, None

    def get_roster_path(self) -> str:
        return str(self._personal_dir() / "roster.toml")

    def roster_exists(self) -> bool:
        path = self._personal_dir() / "roster.toml"
        return path.exists() or path.is_symlink()

    def save_roster_toml(self, content: str, overwrite: bool = False) -> str:
        try:
            parsed = tomllib.loads(content)
            parse_roster_config(parsed)
        except (tomllib.TOMLDecodeError, ConfigValidationError) as exc:
            raise ConfigValidationError(f"Generated roster.toml failed validation: {exc}") from exc
        path = self._personal_dir() / "roster.toml"
        _write_text_atomically(path, content, mode=0o600, overwrite=overwrite)
        return str(path)
