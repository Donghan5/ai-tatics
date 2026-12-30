"""Tactical role session launcher supporting fake/custom CLIs and verified read-only isolation."""

from __future__ import annotations

import json
import os
import shutil

from ai_tactics.adapters.ai_harness_provider import UNVERIFIED_BUILTINS, _classify_provider
from ai_tactics.adapters.subprocess_runner import run_safe_command
from ai_tactics.application.orchestration_ports import RoleSessionRequest, RoleSessionResponse
from ai_tactics.domain.tactics_policy import ToolCapability

MAX_AGENT_OUTPUT_BYTES = 262144
AUTH_ERROR_PHRASES = ("unauthorized", "authentication failed", "invalid api key", "not logged in", "auth failed")


class SubprocessAgentRunnerAdapter:
    """Implements AgentRunnerPort with fresh sessions, worker recursion guard, and read-only isolation."""

    def __init__(self, capability_overrides: dict[tuple[str, str], ToolCapability] | None = None) -> None:
        self._overrides = capability_overrides or {}

    def get_tool_capabilities(self, tool: str, binding: str, executable: str) -> ToolCapability:
        if (tool, binding) in self._overrides:
            return self._overrides[(tool, binding)]
        if not os.path.isabs(executable) and (os.sep in executable or (os.altsep and os.altsep in executable)):
            return ToolCapability(read_only_verified=False, model_id=None)
        resolved = shutil.which(executable)
        if not resolved:
            return ToolCapability(read_only_verified=False, model_id=None)
        kind = _classify_provider(tool, resolved)
        if kind.startswith("unverified:") or tool in UNVERIFIED_BUILTINS:
            return ToolCapability(read_only_verified=False, model_id=None)
        # Never fabricate model identity from binding alias; report unverified unless explicitly verified.
        return ToolCapability(read_only_verified=True, model_id=None)

    def _build_command(self, request: RoleSessionRequest, resolved: str) -> tuple[list[str], str]:
        kind = _classify_provider(request.assignment.tool, resolved)
        payload_json = json.dumps(
            {
                "run_id": request.run_id,
                "role_id": request.role_id,
                "session_id": request.session_id,
                "read_only": request.read_only,
                "work_dir": request.work_dir,
                "payload": request.payload,
            },
            ensure_ascii=False,
        )
        if kind == "claude":
            tools = "" if request.read_only else "Read,Edit,Write,Glob,Grep"
            return [resolved, "-p", "--tools", tools, "--strict-mcp-config", "--setting-sources", ""], payload_json
        if kind == "codex":
            sandbox = "read-only" if request.read_only else "workspace-write"
            return [resolved, "exec", "-s", sandbox, "--skip-git-repo-check", "-"], payload_json
        return [resolved], payload_json

    def invoke_role(self, request: RoleSessionRequest) -> RoleSessionResponse:
        if not os.path.isabs(request.executable) and (os.sep in request.executable or (os.altsep and os.altsep in request.executable)):
            return RoleSessionResponse(False, "", "unverified", False, "unsafe_executable", "Refused relative executable path.")
        resolved = shutil.which(request.executable)
        if not resolved:
            return RoleSessionResponse(False, "", "unverified", False, "provider_not_found", f"Executable '{request.executable}' not found.")
        cmd, stdin_text = self._build_command(request, resolved)
        env_extra = {
            "AI_TACTICS_WORKER_SESSION": "1",
            "ORCH_SESSION_ID": request.session_id,
            "ORCH_ROLE_ID": request.role_id,
        }
        res = run_safe_command(
            cmd,
            timeout_seconds=request.timeout_seconds,
            max_output_bytes=MAX_AGENT_OUTPUT_BYTES,
            extra_env=env_extra,
            stdin_text=stdin_text,
            cwd=request.work_dir,
        )
        if res.timed_out:
            return RoleSessionResponse(False, "", request.assignment.model_id, False, "provider_timeout", "Session timed out.")
        if res.overflow:
            return RoleSessionResponse(False, "", request.assignment.model_id, False, "provider_output_too_large", res.error)
        if res.returncode != 0:
            err_msg = res.stderr.strip()[:200] or f"exit code {res.returncode}"
            low = err_msg.lower()
            kind = "provider_auth_error" if any(p in low for p in AUTH_ERROR_PHRASES) else "provider_failed"
            return RoleSessionResponse(False, "", request.assignment.model_id, False, kind, err_msg)
        verified_iso = request.read_only and not os.access(request.work_dir, os.W_OK)
        return RoleSessionResponse(True, res.stdout.strip(), request.assignment.model_id, verified_iso)
