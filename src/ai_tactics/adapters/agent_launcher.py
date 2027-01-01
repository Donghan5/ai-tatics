"""Open the user's own coding agent in the current terminal."""

from __future__ import annotations

import subprocess

from ai_tactics.adapters.provider_detector import resolve_safe_executable
from ai_tactics.domain.errors import ExecutionError


class TerminalAgentLauncherAdapter:
    """Implements AgentLauncherPort for sessions the user starts and controls.

    Unlike worker sessions, these inherit the full environment: they must behave exactly as if
    the user had typed the command, including its sign-in and permission prompts.
    """

    def resolve_executable(self, executable: str, repo_root: str) -> str | None:
        """Return a trusted absolute path, or None when missing or located inside the repository."""
        resolved, _ = resolve_safe_executable(executable, repo_root)
        return resolved

    def open_session(self, command: tuple[str, ...], working_dir: str) -> None:
        """Run the agent in the foreground until the user closes it."""
        try:
            process = subprocess.Popen(list(command), cwd=working_dir)
        except OSError as exc:
            raise ExecutionError("AGENT_LAUNCH_FAILED", f"Could not open {command[0]}: {exc}") from exc
        while True:
            try:
                process.wait()
                return
            except KeyboardInterrupt:
                # Ctrl+C belongs to the agent's own screen; keep waiting until it exits.
                continue
