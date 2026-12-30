"""UUID-based run and session ID generator implementing IdGeneratorPort."""

from __future__ import annotations

import uuid


class UuidIdGeneratorAdapter:
    """Generates unique run IDs and fresh per-role session IDs."""

    def new_run_id(self) -> str:
        return f"run-{uuid.uuid4().hex[:10]}"

    def new_session_id(self) -> str:
        return f"sess-{uuid.uuid4().hex[:12]}"
