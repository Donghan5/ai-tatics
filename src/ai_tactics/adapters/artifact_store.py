"""Safe .tactics/ artifact store with strict allowlists, symlink refusal, and atomic rollback."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Callable

from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, UnsafePathError
from ai_tactics.domain.harness import ALLOWED_HARNESS_PATHS

MAX_READ_BYTES = 1024 * 1024
READ_ALLOWLIST = ALLOWED_HARNESS_PATHS | frozenset({
    ".tactics/profile.json",
    ".tactics/manifest.json",
})


def _validate_safe_path(repo_root: Path, rel_path: str, allowed_paths: frozenset[str]) -> Path:
    if repo_root.is_symlink():
        raise UnsafePathError(f"Refusing symlinked repository root: {repo_root}")
    if rel_path not in allowed_paths:
        raise UnsafePathError(f"Path '{rel_path}' is not in the allowed artifact set.")
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise UnsafePathError(f"Unsafe relative path: '{rel_path}'")
    current = repo_root
    for part in rel.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise UnsafePathError(f"Refusing to traverse symlink directory: {current}")
    target = repo_root / rel
    if target.is_symlink():
        raise UnsafePathError(f"Refusing to access symlink target: {target}")
    return target


def _stage_bytes(target: Path, data: bytes, mode: int, prefix: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _rollback_applied(applied: list[tuple[Path, Path | None]]) -> list[str]:
    failures: list[str] = []
    for target, backup_path in reversed(applied):
        try:
            if backup_path is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(backup_path, target)
        except OSError as exc:
            failures.append(f"{target}: {exc}")
    return failures


def _cleanup_paths(paths: list[Path | None]) -> None:
    for path in paths:
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


class HarnessStoreAdapter:
    """Implements HarnessStorePort with pre-allocated backups and manifest-last atomic apply."""

    def __init__(self, replace_fn: Callable[[Path, Path], None] | None = None) -> None:
        self._replace_fn = replace_fn or os.replace

    def read_project_file(self, repo_root: str, rel_path: str) -> str | None:
        target = _validate_safe_path(Path(repo_root), rel_path, READ_ALLOWLIST)
        if not target.exists():
            return None
        try:
            st = target.stat()
            if not stat.S_ISREG(st.st_mode):
                raise UnsafePathError(f"Refusing to read non-regular file: {target}")
            if st.st_size > MAX_READ_BYTES:
                raise ConfigValidationError(f"File exceeds {MAX_READ_BYTES} byte limit: {target}")
            return target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigValidationError(f"Failed to read {target}: {exc}") from exc

    def load_manifest_raw(self, repo_root: str) -> tuple[dict[str, object] | None, str | None]:
        try:
            text = self.read_project_file(repo_root, ".tactics/manifest.json")
        except (UnsafePathError, ConfigValidationError) as exc:
            return None, exc.message
        if text is None:
            return None, None
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            return None, f"Failed to parse .tactics/manifest.json: {exc}"
        if not isinstance(raw, dict):
            return None, ".tactics/manifest.json must contain a JSON object."
        return raw, None

    def apply_files_atomically(
        self, repo_root: str, files: dict[str, str], allowed_paths: frozenset[str]
    ) -> tuple[str, ...]:
        """Stage files & backups, replace with manifest last, and roll back completely on failure."""
        root = Path(repo_root)
        # Order so .tactics/manifest.json is always published last.
        ordered = sorted(files.items(), key=lambda kv: (kv[0] == ".tactics/manifest.json", kv[0]))
        targets = [(rel, _validate_safe_path(root, rel, allowed_paths), content) for rel, content in ordered]
        staged: list[tuple[Path, Path, Path | None]] = []
        applied: list[tuple[Path, Path | None]] = []
        try:
            for _, target, content in targets:
                backup: Path | None = None
                if target.exists():
                    st = target.stat()
                    backup = _stage_bytes(target, target.read_bytes(), stat.S_IMODE(st.st_mode), f".bak.{target.name}.")
                tmp = _stage_bytes(target, content.encode("utf-8"), 0o644, f".{target.name}.")
                staged.append((target, tmp, backup))
            for target, tmp, backup in staged:
                applied.append((target, backup))
                self._replace_fn(tmp, target)
        except BaseException as exc:
            _cleanup_paths([tmp for _, tmp, _ in staged])
            rb_errors = _rollback_applied(applied)
            _cleanup_paths([bak for _, _, bak in staged])
            if rb_errors:
                raise ExecutionError("ROLLBACK_INCOMPLETE", f"Apply failed ({exc}); rollback errors: {'; '.join(rb_errors)}") from exc
            if isinstance(exc, (UnsafePathError, ConfigValidationError, ExecutionError)):
                raise
            if isinstance(exc, OSError):
                raise ExecutionError("WRITE_FAILED", f"Atomic apply failed and rolled back cleanly: {exc}") from exc
            raise
        _cleanup_paths([bak for _, _, bak in staged])
        return tuple(rel for rel, _, _ in targets)
