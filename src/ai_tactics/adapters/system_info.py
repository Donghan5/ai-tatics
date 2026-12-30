"""Read-only system environment probes for Python and Git."""

from __future__ import annotations

import shutil
import sys

from ai_tactics.adapters.subprocess_runner import run_safe_command


class SystemInfoAdapter:
    """Implements SystemInfoPort using sys and read-only git --version."""

    def get_python_version(self) -> tuple[int, int, int]:
        info = sys.version_info
        return (info.major, info.minor, info.micro)

    def get_git_version(self) -> str | None:
        git_bin = shutil.which("git")
        if not git_bin:
            return None
        res = run_safe_command([git_bin, "--version"], timeout_seconds=5.0)
        output = res.stdout.strip()
        return output if res.returncode == 0 and output else None
