"""Safe subprocess execution with allowlisted env, bounded streaming reads, and group cleanup."""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from dataclasses import dataclass

ENV_ALLOWLIST: tuple[str, ...] = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "USER")


@dataclass(frozen=True)
class SubprocessResult:
    """Outcome of a bounded, supervised subprocess invocation."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    overflow: bool = False
    error: str | None = None


def build_safe_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a minimal allowlisted environment free of credentials and GIT_* overrides."""
    env = {key: val for key in ENV_ALLOWLIST if (val := os.environ.get(key)) is not None}
    if extra_env:
        env.update(extra_env)
    return env


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    for sig, wait_s in ((signal.SIGTERM, 0.5), (signal.SIGKILL, 1.0)):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            pass
        try:
            proc.wait(timeout=wait_s)
        except subprocess.TimeoutExpired:
            pass


def _close_streams(proc: subprocess.Popen[bytes]) -> None:
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _read_bounded_streams(
    proc: subprocess.Popen[bytes], timeout_seconds: float, max_output_bytes: int
) -> tuple[bytes, bytes, bool, bool]:
    """Incrementally read stdout/stderr up to max_output_bytes with hard deadline."""
    deadline = time.monotonic() + timeout_seconds
    sel = selectors.DefaultSelector()
    buffers: dict[int, bytearray] = {}
    for stream, tag in ((proc.stdout, "out"), (proc.stderr, "err")):
        if stream is not None:
            sel.register(stream, selectors.EVENT_READ, tag)
            buffers[stream.fileno()] = bytearray()
    out_fd = proc.stdout.fileno() if proc.stdout is not None else -1
    err_fd = proc.stderr.fileno() if proc.stderr is not None else -1
    try:
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return bytes(buffers.get(out_fd, b"")), bytes(buffers.get(err_fd, b"")), True, False
            for key, _ in sel.select(timeout=min(remaining, 0.2)):
                chunk = os.read(key.fd, 8192)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                buf = buffers[key.fd]
                buf.extend(chunk)
                if len(buf) > max_output_bytes:
                    return bytes(buffers.get(out_fd, b"")), bytes(buffers.get(err_fd, b"")), False, True
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
        return bytes(buffers.get(out_fd, b"")), bytes(buffers.get(err_fd, b"")), False, False
    except subprocess.TimeoutExpired:
        return bytes(buffers.get(out_fd, b"")), bytes(buffers.get(err_fd, b"")), True, False
    finally:
        sel.close()
        _close_streams(proc)


def _write_stdin_if_needed(proc: subprocess.Popen[bytes], stdin_text: str | None) -> None:
    if stdin_text is None or proc.stdin is None:
        return
    try:
        proc.stdin.write(stdin_text.encode("utf-8"))
        proc.stdin.flush()
    except BrokenPipeError:
        pass
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass


def run_safe_command(
    args: list[str],
    timeout_seconds: float = 5.0,
    max_output_bytes: int = 65536,
    extra_env: dict[str, str] | None = None,
    stdin_text: str | None = None,
    cwd: str | None = None,
) -> SubprocessResult:
    """Run a command with shell=False, allowlisted env, bounded reads, and group cleanup."""
    stdin_mode = subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL
    try:
        proc = subprocess.Popen(
            args,
            stdin=stdin_mode,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=build_safe_env(extra_env),
            cwd=cwd,
            start_new_session=True,
        )
    except OSError as exc:
        return SubprocessResult(returncode=None, stdout="", stderr="", error=str(exc))
    try:
        _write_stdin_if_needed(proc, stdin_text)
        out_b, err_b, timed_out, overflow = _read_bounded_streams(proc, timeout_seconds, max_output_bytes)
    except BaseException:
        _terminate_process_group(proc)
        raise
    if timed_out:
        _terminate_process_group(proc)
        return SubprocessResult(None, "", "", timed_out=True, error="timed out")
    if overflow:
        _terminate_process_group(proc)
        return SubprocessResult(None, "", "", overflow=True, error=f"output exceeded {max_output_bytes} bytes")
    return SubprocessResult(
        proc.returncode,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )
