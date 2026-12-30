"""Resumable interview draft storage under ~/.local/state/orch/<repo-id>/interviews/."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from ai_tactics.adapters.paths import resolve_state_dir
from ai_tactics.domain.errors import ExecutionError, UnsafePathError


def _repo_id(repo_root: str) -> str:
    return hashlib.sha256(str(Path(repo_root).resolve()).encode("utf-8")).hexdigest()[:16]


class DraftStoreAdapter:
    """Implements DraftStorePort with private 0700 state permissions."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir

    def _draft_path(self, repo_root: str) -> Path:
        base = self._state_dir if self._state_dir is not None else resolve_state_dir()
        return base / _repo_id(repo_root) / "interviews" / "draft.json"

    def load_draft(self, repo_root: str) -> dict[str, object] | None:
        path = self._draft_path(repo_root)
        if path.is_symlink() or not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return raw if isinstance(raw, dict) else None

    def save_draft(self, repo_root: str, draft: dict[str, object]) -> str:
        path = self._draft_path(repo_root)
        if path.is_symlink() or path.parent.is_symlink():
            raise UnsafePathError(f"Refusing to write draft through symlink: {path}")
        try:
            base = self._state_dir if self._state_dir is not None else resolve_state_dir()
            base.mkdir(parents=True, exist_ok=True)
            os.chmod(base, 0o700)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(path.parent.parent, 0o700)
            os.chmod(path.parent, 0o700)
            fd, tmp_name = tempfile.mkstemp(prefix=".draft-", dir=str(path.parent))
        except OSError as exc:
            raise ExecutionError("WRITE_FAILED", f"Failed to save interview draft: {exc}") from exc
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(draft, indent=2, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise ExecutionError("WRITE_FAILED", f"Failed to write interview draft: {exc}") from exc
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return str(path)

    def clear_draft(self, repo_root: str) -> None:
        path = self._draft_path(repo_root)
        if not path.is_symlink() and path.exists():
            path.unlink(missing_ok=True)
