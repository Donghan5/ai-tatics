"""Typed domain errors and standard CLI exit codes."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Standard exit codes defined in SPEC.md Section 6.3."""

    SUCCESS = 0
    INPUT_ERROR = 2
    APPROVAL_REQUIRED = 3
    EXECUTION_FAILURE = 4
    PAUSED = 5
    INTERRUPTED = 130


class TacticsError(Exception):
    """Base error with machine-readable code and exit status."""

    def __init__(
        self,
        code: str,
        message: str,
        exit_code: ExitCode = ExitCode.INPUT_ERROR,
        next_actions: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.next_actions = next_actions


class ConfigValidationError(TacticsError):
    """Raised when a configuration file violates its schema or policy contract."""

    def __init__(self, message: str, next_actions: tuple[str, ...] = ()) -> None:
        super().__init__("CONFIG_VALIDATION_ERROR", message, ExitCode.INPUT_ERROR, next_actions)


class UnsafePathError(TacticsError):
    """Raised when a target path is a symlink or escapes allowed boundaries."""

    def __init__(self, message: str) -> None:
        super().__init__("UNSAFE_PATH", message, ExitCode.INPUT_ERROR)


class ExecutionError(TacticsError):
    """Raised on operational execution failures."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, ExitCode.EXECUTION_FAILURE)
