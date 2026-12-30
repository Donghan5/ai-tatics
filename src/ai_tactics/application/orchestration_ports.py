"""Narrow Protocol ports for Milestone 4 Tactical Multi-Agent Orchestration."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from ai_tactics.domain.orchestration import CheckResult, FileChange, RoleAssignment, RunState
from ai_tactics.domain.tactics_policy import ToolCapability


@dataclass(frozen=True)
class CandidateSnapshot:
    """Frozen Git tree snapshot and file deltas computed from a worktree."""

    tree_sha: str
    changes: tuple[FileChange, ...]
    diff_text: str


@dataclass(frozen=True)
class RoleSessionRequest:
    """Isolated invocation request for a single tactical role session."""

    run_id: str
    role_id: str
    session_id: str
    assignment: RoleAssignment
    executable: str
    work_dir: str
    read_only: bool
    payload: dict[str, object]
    timeout_seconds: float


@dataclass(frozen=True)
class RoleSessionResponse:
    """Structured outcome returned by an agent runner adapter."""

    ok: bool
    output: str
    model_reported: str
    verified_isolation: bool
    failure_kind: str | None = None
    error: str | None = None


class WorkspacePort(Protocol):
    """Git worktree, temporary-index snapshot, clean-copy export, and commit port."""

    def is_working_tree_clean(self, repo_root: str) -> bool: ...

    def get_head_commit(self, repo_root: str) -> str: ...

    def get_branch_ref(self, repo_root: str, branch_name: str) -> str | None: ...

    def create_worktree(self, repo_root: str, run_id: str, base_commit: str, branch_name: str) -> str: ...

    def remove_worktree(self, repo_root: str, worktree_path: str) -> None: ...

    def freeze_candidate_tree(self, worktree_path: str, base_commit: str) -> CandidateSnapshot: ...

    def export_clean_copy(self, repo_root: str, tree_sha: str, read_only: bool) -> AbstractContextManager[str]: ...

    def create_commit_object(
        self, repo_root: str, expected_parent: str, tree_sha: str, message: str
    ) -> str: ...

    def update_branch_ref(
        self, repo_root: str, branch_name: str, new_sha: str, expected_parent: str
    ) -> None: ...

    def get_commit_parent_and_tree(self, repo_root: str, commit_sha: str) -> tuple[str, str] | None: ...


class CheckRunnerPort(Protocol):
    """Deterministic Goalkeeper check execution on a clean tree copy."""

    def run_checks(
        self,
        clean_dir: str,
        setup_commands: tuple[tuple[str, ...], ...],
        check_commands: tuple[tuple[str, ...], ...],
        timeout_seconds: float,
    ) -> tuple[CheckResult, ...]: ...


class AgentRunnerPort(Protocol):
    """Provider-agnostic tactical role session launcher."""

    def get_tool_capabilities(
        self, tool: str, binding: str, executable: str
    ) -> ToolCapability: ...

    def invoke_role(self, request: RoleSessionRequest) -> RoleSessionResponse: ...


class RunStorePort(Protocol):
    """Atomic run.json persistence and per-run exclusive locking."""

    def acquire_run_lock(self, repo_root: str, run_id: str) -> AbstractContextManager[None]: ...

    def save_run_state_atomically(self, state: RunState) -> str: ...

    def load_run_state(self, repo_root: str, run_id: str) -> RunState: ...

    def list_run_states(self, repo_root: str) -> tuple[RunState, ...]: ...

    def save_artifact(self, repo_root: str, run_id: str, rel_path: str, content: str) -> str: ...


class IdGeneratorPort(Protocol):
    """Deterministic or random ID generator for runs and sessions."""

    def new_run_id(self) -> str: ...

    def new_session_id(self) -> str: ...
