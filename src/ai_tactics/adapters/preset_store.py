"""Personal preset persistence under ~/.config/orch/presets/."""

from __future__ import annotations

import errno
import json
import os
import tempfile
from pathlib import Path

from ai_tactics.adapters.paths import resolve_config_dir
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, UnsafePathError
from ai_tactics.domain.preset import validate_preset_name


def _write_file_safe(path: Path, content: str, mode: int, overwrite: bool) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise UnsafePathError(f"Refusing to write through symlink: {path}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    except OSError as exc:
        raise ExecutionError("WRITE_FAILED", f"Cannot prepare write for {path}: {exc}") from exc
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
            raise ConfigValidationError(f"File already exists at {path}. Use --force to overwrite.") from exc
        raise ExecutionError("WRITE_FAILED", f"Failed to write {path}: {exc}") from exc
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _read_json_safe(path: Path) -> dict[str, object]:
    if path.is_symlink():
        raise UnsafePathError(f"Refusing to read symlink file: {path}")
    if not path.exists():
        raise ConfigValidationError(f"Preset file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigValidationError(f"Failed to read JSON file {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"{path} must contain a JSON object.")
    return raw


class PresetStoreAdapter:
    """Implements PresetStorePort over $XDG_CONFIG_HOME/orch/presets/."""

    def __init__(self, config_dir: Path | None = None) -> None:
        self._config_dir = config_dir

    def _presets_dir(self) -> Path:
        base = self._config_dir if self._config_dir is not None else resolve_config_dir()
        return base / "presets"

    def list_presets(self) -> tuple[str, ...]:
        pdir = self._presets_dir()
        if pdir.is_symlink():
            raise UnsafePathError(f"Refusing to read symlinked presets directory: {pdir}")
        if not pdir.is_dir():
            return ()
        return tuple(sorted(p.stem for p in pdir.glob("*.json") if p.is_file() and not p.is_symlink()))

    def load_preset_raw(self, name: str) -> dict[str, object]:
        clean = validate_preset_name(name)
        pdir = self._presets_dir()
        if pdir.is_symlink():
            raise UnsafePathError(f"Refusing to read symlinked presets directory: {pdir}")
        return _read_json_safe(pdir / f"{clean}.json")

    def save_preset_json(self, name: str, content: str, overwrite: bool = False) -> str:
        clean = validate_preset_name(name)
        target = self._presets_dir() / f"{clean}.json"
        _write_file_safe(target, content, mode=0o600, overwrite=overwrite)
        return str(target)

    def read_external_json(self, file_path: str) -> dict[str, object]:
        return _read_json_safe(Path(file_path))

    def write_external_file(self, file_path: str, content: str, overwrite: bool = False) -> str:
        target = Path(file_path)
        _write_file_safe(target, content, mode=0o644, overwrite=overwrite)
        return str(target)
