"""Executable module entry point for `python3 -m ai_tactics` and `orch`."""

from __future__ import annotations

from ai_tactics.bootstrap import run_cli


def main() -> int:
    """Invoke the composition root and return its exit code."""
    return run_cli()


if __name__ == "__main__":
    raise SystemExit(main())
