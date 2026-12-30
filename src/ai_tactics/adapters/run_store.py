"""Atomic durable run.json persistence with per-run exclusive locks and secret redaction."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ai_tactics.adapters.paths import resolve_state_dir
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, ExitCode, TacticsError, UnsafePathError
from ai_tactics.domain.orchestration import RunState, deserialize_run_state, serialize_run_state
from ai_tactics.domain.profile import SECRET_OR_PERSONAL_PATTERNS


def _repo_id(repo_root: str) -> str:
    return hashlib.sha256(str(Path(repo_root).resolve()).encode("utf-8")).hexdigest()[:16]


def _redact_secrets(text: str) -> str:
    redacted = text
    for pat in SECRET_OR_PERSONAL_PATTERNS:
        redacted = pat.sub("[REDACTED]", redacted)
    return redacted


def _write_atomic_0600(path: Path, content: str) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise UnsafePathError(f"Refusing to write run state through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


class FileRunStoreAdapter:
    """Implements RunStorePort under ~/.local/state/orch/<repo-id>/runs/<run-id>/ (mode 0700)."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir

    def _runs_root(self, repo_root: str) -> Path:
        base = self._state_dir if self._state_dir is not None else resolve_state_dir()
        base.mkdir(parents=True, exist_ok=True)
        os.chmod(base, 0o700)
        root = base / _repo_id(repo_root) / "runs"
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root.parent, 0o700)
        os.chmod(root, 0o700)
        return root

    def _run_dir(self, repo_root: str, run_id: str) -> Path:
        if "/" in run_id or "\\" in run_id or ".." in run_id:
            raise UnsafePathError(f"Invalid run_id: {run_id!r}")
        return self._runs_root(repo_root) / run_id

    @contextmanager
    def acquire_run_lock(self, repo_root: str, run_id: str) -> Iterator[None]:
        rdir = self._run_dir(repo_root, run_id)
        rdir.mkdir(parents=True, exist_ok=True)
        os.chmod(rdir, 0o700)
        lock_path = rdir / ".lock"
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise TacticsError(
                    "RUN_LOCKED", f"Run '{run_id}' is currently locked by another process.", ExitCode.EXECUTION_FAILURE
                ) from exc
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def save_run_state_atomically(self, state: RunState) -> str:
        path = self._run_dir(state.repo_root, state.run_id) / "run.json"
        _write_atomic_0600(path, serialize_run_state(state))
        return str(path)

    def load_run_state(self, repo_root: str, run_id: str) -> RunState:
        path = self._run_dir(repo_root, run_id) / "run.json"
        if not path.is_file() or path.is_symlink():
            raise ConfigValidationError(f"Run '{run_id}' not found.")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return deserialize_run_state(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, ValueError) as exc:
            raise ExecutionError("CORRUPT_RUN_STATE", f"Failed to load run '{run_id}': {exc}") from exc

    def list_run_states(self, repo_root: str) -> tuple[RunState, ...]:
        root = self._runs_root(repo_root)
        states: list[RunState] = []
        for entry in sorted(root.iterdir()):
            if entry.is_dir() and (entry / "run.json").is_file():
                try:
                    states.append(self.load_run_state(repo_root, entry.name))
                except (ConfigValidationError, ExecutionError):
                    continue
        return tuple(states)

    def save_artifact(self, repo_root: str, run_id: str, rel_path: str, content: str) -> str:
        if Path(rel_path).is_absolute() or ".." in Path(rel_path).parts:
            raise UnsafePathError(f"Invalid artifact path: {rel_path!r}")
        target = self._run_dir(repo_root, run_id) / rel_path
        _write_atomic_0600(target, _redact_secrets(content))
        return str(target)
