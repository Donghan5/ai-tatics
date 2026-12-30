"""XDG-compliant personal configuration and state path resolution."""

from __future__ import annotations

import os
from pathlib import Path


def _resolve_xdg_base(env_var: str, fallback: Path) -> Path:
    raw = os.environ.get(env_var, "").strip()
    if raw:
        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate
    return fallback


def resolve_config_dir() -> Path:
    """Return $XDG_CONFIG_HOME/orch (when absolute) or ~/.config/orch."""
    return _resolve_xdg_base("XDG_CONFIG_HOME", Path.home() / ".config") / "orch"


def resolve_state_dir() -> Path:
    """Return $XDG_STATE_HOME/orch (when absolute) or ~/.local/state/orch."""
    return _resolve_xdg_base("XDG_STATE_HOME", Path.home() / ".local" / "state") / "orch"
