"""Safe subprocess execution with allowlisted environment and process-group cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
from dataclasses import dataclass

ENV_ALLOWLIST: tuple[str, ...] = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "USER")


@dataclass(frozen=True)
class SubprocessResult:
    """Outcome of a bounded, supervised subprocess invocation."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    error: str | None = None


def build_safe_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a minimal allowlisted environment free of credentials and GIT_* overrides."""
    env = {key: val for key in ENV_ALLOWLIST if (val := os.environ.get(key)) is not None}
    if extra_env:
        env.update(extra_env)
    return env


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        pass


def run_safe_command(
    args: list[str],
    timeout_seconds: float = 5.0,
    max_output_bytes: int = 65536,
    extra_env: dict[str, str] | None = None,
) -> SubprocessResult:
    """Run a command with shell=False, allowlisted env, closed stdin, and process-group cleanup."""
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=build_safe_env(extra_env),
            start_new_session=True,
        )
    except OSError as exc:
        return SubprocessResult(returncode=None, stdout="", stderr="", error=str(exc))
    try:
        out_bytes, err_bytes = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _terminate_process_group(proc)
        return SubprocessResult(returncode=None, stdout="", stderr="", timed_out=True, error="timed out")
    except BaseException:
        _terminate_process_group(proc)
        raise
    stdout = out_bytes[:max_output_bytes].decode("utf-8", errors="replace")
    stderr = err_bytes[:max_output_bytes].decode("utf-8", errors="replace")
    return SubprocessResult(returncode=proc.returncode, stdout=stdout, stderr=stderr)
