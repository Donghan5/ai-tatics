"""UTC system clock adapter implementing ClockPort."""

from __future__ import annotations

from datetime import datetime, timezone


class SystemClockAdapter:
    """Provides UTC ISO-8601 timestamps."""

    def now_utc_iso(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
