"""Deterministic Goalkeeper check runner verifying source immutability on clean copies."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from ai_tactics.adapters.subprocess_runner import run_safe_command
from ai_tactics.domain.orchestration import CheckResult

PYTEST_FAIL_RE = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)
UNITTEST_FAIL_RE = re.compile(r"^(?:FAIL|ERROR):\s+(\S+\s+\([^)]+\))", re.MULTILINE)


def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in ("__pycache__", ".pytest_cache"))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.is_file() and not p.is_symlink():
                rel = str(p.relative_to(root))
                hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def _extract_failed_test_id(stdout: str, stderr: str) -> str | None:
    combined = stdout + "\n" + stderr
    for line in stdout.splitlines():
        if line.startswith("{") and '"Action":"fail"' in line.replace(" ", ""):
            try:
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("Action") == "fail" and isinstance(ev.get("Test"), str):
                    pkg = ev.get("Package", "")
                    return f"{pkg}:{ev['Test']}" if pkg else ev["Test"]
            except json.JSONDecodeError:
                pass
    for pattern in (PYTEST_FAIL_RE, UNITTEST_FAIL_RE):
        match = pattern.search(combined)
        if match:
            return match.group(1).strip()
    return None


class SubprocessCheckRunnerAdapter:
    """Implements CheckRunnerPort sequentially, verifying tracked source immutability."""

    def run_checks(
        self,
        clean_dir: str,
        setup_commands: tuple[tuple[str, ...], ...],
        check_commands: tuple[tuple[str, ...], ...],
        timeout_seconds: float,
    ) -> tuple[CheckResult, ...]:
        root = Path(clean_dir)
        before_hashes = _snapshot_tree_hashes(root)
        for cmd in setup_commands:
            res = run_safe_command(list(cmd), timeout_seconds=timeout_seconds, cwd=clean_dir)
            if res.returncode != 0:
                tail = (res.stdout + "\n" + res.stderr)[-2000:].strip()
                return (CheckResult(cmd, res.returncode if res.returncode is not None else 124, False, None, tail),)
            if _snapshot_tree_hashes(root) != before_hashes:
                return (CheckResult(cmd, 1, False, None, "Setup command mutated tracked source files."),)
        results: list[CheckResult] = []
        for cmd in check_commands:
            res = run_safe_command(list(cmd), timeout_seconds=timeout_seconds, cwd=clean_dir)
            mutated = _snapshot_tree_hashes(root) != before_hashes
            passed = res.returncode == 0 and not res.timed_out and not res.error and not mutated
            tail = "Check command mutated tracked source files." if mutated else (res.stdout + "\n" + res.stderr)[-2000:].strip()
            failed_id = None if (passed or mutated) else _extract_failed_test_id(res.stdout, res.stderr)
            results.append(CheckResult(cmd, res.returncode if res.returncode is not None else 124, passed, failed_id, tail))
            if not passed:
                break
        return tuple(results)
