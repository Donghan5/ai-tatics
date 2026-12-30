"""Subprocess-based AI CLI adapter for structured harness generation (isolated, read-only)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from ai_tactics.adapters.subprocess_runner import run_safe_command
from ai_tactics.domain.errors import ExecutionError, UnsafePathError

VERIFIED_BUILTINS: dict[str, str] = {
    "claude": "2.1.358",
    "codex": "0.180.0",
}
UNVERIFIED_BUILTINS = frozenset({"gemini", "agy"})
MAX_PROVIDER_OUTPUT_BYTES = 262144


def _resolve_verified_executable(executable: str, repo_root: str) -> str:
    if not os.path.isabs(executable) and (os.sep in executable or (os.altsep and os.altsep in executable)):
        raise UnsafePathError(f"Refusing relative provider executable path: '{executable}'")
    resolved = shutil.which(executable)
    if not resolved:
        raise ExecutionError("PROVIDER_NOT_FOUND", f"Provider executable '{executable}' not found in PATH.")
    try:
        base = Path(repo_root).resolve()
        cand = Path(resolved).resolve()
        if cand == base or base in cand.parents:
            raise UnsafePathError(f"Refusing to execute provider binary inside repository: {resolved}")
    except OSError as exc:
        raise UnsafePathError(f"Cannot verify provider executable path '{resolved}': {exc}") from exc
    return resolved


def _build_prompt(request_payload: dict[str, object]) -> str:
    serialized = json.dumps(request_payload, indent=2, ensure_ascii=False)
    return (
        "Generate personalized AI coding harness Markdown artifacts strictly matching this request.\n"
        "Return ONLY valid JSON matching {\"schema_version\": 1, \"artifacts\": [{\"path\": \"...\", \"content\": \"...\"}]}.\n"
        "Do NOT write files, do NOT include policy markers, and do NOT include secrets or personal paths.\n\n"
        f"{serialized}\n"
    )


def _classify_provider(provider_name: str, resolved_exe: str) -> str:
    """Classify provider by either configured name or executable basename so aliases cannot bypass safety."""
    names = {provider_name.strip().lower(), Path(resolved_exe).name.lower()}
    for unverified in UNVERIFIED_BUILTINS:
        if unverified in names or any(n.startswith(f"{unverified}-") for n in names):
            return f"unverified:{unverified}"
    if "claude" in names:
        return "claude"
    if "codex" in names:
        return "codex"
    return "custom"


def _build_cli_invocation(
    provider_name: str,
    resolved_exe: str,
    request_payload: dict[str, object],
    extra_args: tuple[str, ...],
) -> tuple[list[str], str]:
    kind = _classify_provider(provider_name, resolved_exe)
    if kind.startswith("unverified:"):
        target = kind.split(":", 1)[1]
        raise ExecutionError(
            "PROVIDER_UNVERIFIED",
            f"Built-in adapter for '{target}' is not yet verified for read-only harness generation.",
        )
    if kind == "claude":
        return (
            [resolved_exe, "-p", "--tools", "", "--strict-mcp-config", "--setting-sources", "", *extra_args],
            _build_prompt(request_payload),
        )
    if kind == "codex":
        return (
            [resolved_exe, "exec", "-s", "read-only", "--skip-git-repo-check", *extra_args, "-"],
            _build_prompt(request_payload),
        )
    # Custom or fake CLI adapter protocol: receive structured JSON request on stdin, emit JSON on stdout.
    return [resolved_exe, *extra_args], json.dumps(request_payload, ensure_ascii=False)


class SubprocessHarnessProviderAdapter:
    """Implements HarnessProviderPort in an isolated empty temp cwd with bounded output."""

    def generate_harness(
        self,
        provider_name: str,
        executable: str,
        request_payload: dict[str, object],
        repo_root: str,
        extra_args: tuple[str, ...] = (),
        timeout_seconds: float = 120.0,
    ) -> str:
        resolved = _resolve_verified_executable(executable, repo_root)
        cmd, stdin_text = _build_cli_invocation(provider_name, resolved, request_payload, extra_args)
        # Execute in a fresh empty directory outside the target repo so .env* and repo hooks are unreachable.
        with tempfile.TemporaryDirectory(prefix="orch-ai-gen-") as isolated_cwd:
            res = run_safe_command(
                cmd,
                timeout_seconds=timeout_seconds,
                max_output_bytes=MAX_PROVIDER_OUTPUT_BYTES,
                extra_env={"AI_TACTICS_WORKER_SESSION": "1"},
                stdin_text=stdin_text,
                cwd=isolated_cwd,
            )
        if res.timed_out:
            raise ExecutionError("PROVIDER_TIMEOUT", f"Provider '{provider_name}' timed out after {timeout_seconds}s.")
        if res.overflow:
            raise ExecutionError("PROVIDER_OUTPUT_TOO_LARGE", f"Provider '{provider_name}' exceeded output limit.")
        if res.error:
            raise ExecutionError("PROVIDER_EXEC_ERROR", f"Provider '{provider_name}' failed: {res.error}")
        if res.returncode != 0:
            detail = res.stderr.strip()[:200] or f"exit code {res.returncode}"
            raise ExecutionError("PROVIDER_FAILED", f"Provider '{provider_name}' failed: {detail}")
        return res.stdout.strip()
