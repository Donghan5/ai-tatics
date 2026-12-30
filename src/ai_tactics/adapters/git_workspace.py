"""External Git worktree, temp-index snapshot, exact tree checkout, and 2-phase commit adapter."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ai_tactics.adapters.paths import resolve_state_dir
from ai_tactics.adapters.subprocess_runner import run_safe_command
from ai_tactics.application.orchestration_ports import CandidateSnapshot
from ai_tactics.domain.errors import ExecutionError
from ai_tactics.domain.orchestration import FileChange


def _repo_id(repo_root: str) -> str:
    return hashlib.sha256(str(Path(repo_root).resolve()).encode("utf-8")).hexdigest()[:16]


def _git_checked(cwd: str, args: list[str], extra_env: dict[str, str] | None = None) -> str:
    env = {"LC_ALL": "C", **(extra_env or {})}
    res = run_safe_command(["git", "-C", cwd, *args], timeout_seconds=30.0, max_output_bytes=512 * 1024, extra_env=env)
    if res.returncode != 0:
        msg = res.stderr.strip() or res.error or f"git exited {res.returncode}"
        raise ExecutionError("GIT_FAILED", f"git {' '.join(args[:2])} failed: {msg}")
    return res.stdout


def _parse_diff_tree_nul(raw_output: str) -> tuple[FileChange, ...]:
    """Parse NUL-delimited `git diff-tree -r -M --raw -z` preserving both old and new modes."""
    tokens = [t for t in raw_output.split("\0") if t]
    changes: list[FileChange] = []
    idx = 0
    while idx < len(tokens):
        header = tokens[idx]
        if not header.startswith(":"):
            idx += 1
            continue
        parts = header[1:].split()
        old_mode, new_mode, status_raw = parts[0], parts[1], parts[4]
        status = status_raw[0]
        if status in ("R", "C") and idx + 2 < len(tokens):
            changes.append(FileChange(status, tokens[idx + 2], tokens[idx + 1], new_mode, old_mode))
            idx += 3
        elif idx + 1 < len(tokens):
            changes.append(FileChange(status, tokens[idx + 1], None, new_mode, old_mode))
            idx += 2
        else:
            break
    return tuple(changes)


def _set_tree_readonly(root: Path, readonly: bool) -> None:
    if not readonly:
        return
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            os.chmod(Path(dirpath) / name, 0o444)
    for dirpath, _, _ in os.walk(root, topdown=False):
        os.chmod(dirpath, 0o555)


def _make_writable_for_cleanup(root: Path) -> None:
    for dirpath, _, filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o700)
        except OSError:
            pass
        for name in filenames:
            try:
                os.chmod(Path(dirpath) / name, 0o600)
            except OSError:
                pass


def _strip_env_files(root: Path) -> None:
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            if name.startswith(".env"):
                (Path(dirpath) / name).unlink(missing_ok=True)


class GitWorkspaceAdapter:
    """Implements WorkspacePort using external worktrees, temp Git index, and 2-phase commits."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir

    def _worktree_base(self, repo_root: str) -> Path:
        base = self._state_dir if self._state_dir is not None else resolve_state_dir()
        base.mkdir(parents=True, exist_ok=True)
        os.chmod(base, 0o700)
        wt_root = base / _repo_id(repo_root) / "worktrees"
        wt_root.mkdir(parents=True, exist_ok=True)
        os.chmod(wt_root.parent, 0o700)
        os.chmod(wt_root, 0o700)
        return wt_root

    def is_working_tree_clean(self, repo_root: str) -> bool:
        out = _git_checked(repo_root, ["--no-optional-locks", "status", "--porcelain"])
        return not bool(out.strip())

    def get_head_commit(self, repo_root: str) -> str:
        return _git_checked(repo_root, ["rev-parse", "HEAD"]).strip()

    def get_branch_ref(self, repo_root: str, branch_name: str) -> str | None:
        res = run_safe_command(
            ["git", "-C", repo_root, "rev-parse", "--verify", f"refs/heads/{branch_name}"],
            timeout_seconds=5.0,
            extra_env={"LC_ALL": "C"},
        )
        return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None

    def create_worktree(self, repo_root: str, run_id: str, base_commit: str, branch_name: str) -> str:
        wt_path = self._worktree_base(repo_root) / run_id
        _git_checked(repo_root, ["worktree", "add", "-b", branch_name, str(wt_path), base_commit])
        return str(wt_path)

    def remove_worktree(self, repo_root: str, worktree_path: str) -> None:
        if Path(worktree_path).exists():
            _git_checked(repo_root, ["worktree", "remove", "--force", worktree_path])

    def freeze_candidate_tree(self, worktree_path: str, base_commit: str) -> CandidateSnapshot:
        """Build candidate tree in a temporary Git index excluding untracked .env* files."""
        fd, idx_name = tempfile.mkstemp(prefix=".orch-index-")
        os.close(fd)
        Path(idx_name).unlink(missing_ok=True)
        try:
            idx_env = {"GIT_INDEX_FILE": idx_name}
            _git_checked(worktree_path, ["read-tree", base_commit], extra_env=idx_env)
            _git_checked(worktree_path, ["add", "-A", "--", ".", ":!.env*", ":!**/.env*"], extra_env=idx_env)
            tree_sha = _git_checked(worktree_path, ["write-tree"], extra_env=idx_env).strip()
        finally:
            Path(idx_name).unlink(missing_ok=True)
        raw_changes = _git_checked(worktree_path, ["diff-tree", "-r", "-M", "--raw", "-z", base_commit, tree_sha])
        diff_text = _git_checked(
            worktree_path,
            ["diff", "--text", "--no-ext-diff", "--no-textconv", base_commit, tree_sha, "--", ".", ":!.env*", ":!**/.env*"],
        )
        return CandidateSnapshot(tree_sha, _parse_diff_tree_nul(raw_changes), diff_text)

    @contextmanager
    def export_clean_copy(self, repo_root: str, tree_sha: str, read_only: bool) -> Iterator[str]:
        """Materialize exact tree via temp index + checkout-index (immune to .gitattributes export-ignore)."""
        tmp_dir = Path(tempfile.mkdtemp(prefix="orch-tree-"))
        fd, idx_name = tempfile.mkstemp(prefix=".orch-export-idx-")
        os.close(fd)
        Path(idx_name).unlink(missing_ok=True)
        try:
            idx_env = {"GIT_INDEX_FILE": idx_name}
            _git_checked(repo_root, ["read-tree", tree_sha], extra_env=idx_env)
            _git_checked(repo_root, ["checkout-index", "-a", "-f", f"--prefix={tmp_dir}/"], extra_env=idx_env)
            _strip_env_files(tmp_dir)
            _set_tree_readonly(tmp_dir, read_only)
            yield str(tmp_dir)
        finally:
            Path(idx_name).unlink(missing_ok=True)
            _make_writable_for_cleanup(tmp_dir)
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def create_commit_object(
        self, repo_root: str, expected_parent: str, tree_sha: str, message: str
    ) -> str:
        return _git_checked(repo_root, ["commit-tree", tree_sha, "-p", expected_parent, "-m", message]).strip()

    def update_branch_ref(
        self, repo_root: str, branch_name: str, new_sha: str, expected_parent: str
    ) -> None:
        _git_checked(repo_root, ["update-ref", f"refs/heads/{branch_name}", new_sha, expected_parent])

    def get_commit_parent_and_tree(self, repo_root: str, commit_sha: str) -> tuple[str, str] | None:
        res = run_safe_command(
            ["git", "-C", repo_root, "show", "-s", "--format=%P %T", commit_sha],
            timeout_seconds=5.0,
            extra_env={"LC_ALL": "C"},
        )
        parts = res.stdout.strip().split()
        if res.returncode == 0 and len(parts) == 2:
            return parts[0], parts[1]
        return None
