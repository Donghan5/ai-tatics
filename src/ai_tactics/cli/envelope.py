"""Versioned machine-readable JSON output envelope (schema_version = 1)."""

from __future__ import annotations

import json

from ai_tactics.domain.errors import ExitCode, TacticsError

ENVELOPE_SCHEMA_VERSION = 1


def build_success_envelope(
    command: str,
    status: str,
    data: dict[str, object],
    next_actions: tuple[str, ...] = (),
) -> dict[str, object]:
    """Construct a standard v1 JSON success envelope."""
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "command": command,
        "ok": True,
        "exit_code": int(ExitCode.SUCCESS),
        "run_id": None,
        "status": status,
        "phase": None,
        "requires_human_action": False,
        "error": None,
        "next_actions": list(next_actions),
        "data": data,
    }


def build_error_envelope(
    command: str,
    error: TacticsError,
    data: dict[str, object] | None = None,
) -> dict[str, object]:
    """Construct a standard v1 JSON error envelope."""
    return {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "command": command,
        "ok": False,
        "exit_code": int(error.exit_code),
        "run_id": None,
        "status": "error",
        "phase": command,
        "requires_human_action": error.exit_code in (ExitCode.INPUT_ERROR, ExitCode.APPROVAL_REQUIRED),
        "error": {"code": error.code, "message": error.message},
        "next_actions": list(error.next_actions),
        "data": data or {},
    }


def dump_envelope(envelope: dict[str, object]) -> str:
    """Serialize an envelope as deterministic UTF-8 JSON."""
    return json.dumps(envelope, indent=2, ensure_ascii=False)
