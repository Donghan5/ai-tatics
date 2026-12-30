"""Offline CLI tests for doctor, providers, config, roster, --json, and exit codes."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_orch(
    args: list[str],
    cwd: Path,
    home: Path,
    extra_bin: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    base_path = "/usr/local/bin:/usr/bin:/bin"
    env = {
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "PATH": f"{extra_bin}{os.pathsep}{base_path}" if extra_bin else base_path,
        "LANG": "C.UTF-8",
    }
    return subprocess.run(
        [sys.executable, "-m", "ai_tactics", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


class CliFoundationTests(unittest.TestCase):
    """End-to-end offline tests for Milestone 1 CLI commands."""

    def test_doctor_works_outside_repo_and_returns_exit_2_on_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proc = _run_orch(["doctor", "--json", "--non-interactive"], cwd=base, home=base)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["schema_version"], 1)
            self.assertTrue(payload["ok"])

            cfg_dir = base / ".config" / "orch"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "roster.toml").write_text("schema_version = 99\n", encoding="utf-8")
            bad = _run_orch(["doctor", "--json"], cwd=base, home=base)
            self.assertEqual(bad.returncode, 2)
            self.assertFalse(json.loads(bad.stdout)["ok"])

    def test_providers_detects_fake_cli_offline_and_shows_bindings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_bin = base / "fakebin"
            fake_bin.mkdir()
            fake_claude = fake_bin / "claude"
            fake_claude.write_text("#!/bin/sh\necho 'claude 9.9.9-fake'\n", encoding="utf-8")
            fake_claude.chmod(fake_claude.stat().st_mode | stat.S_IXUSR)
            work = base / "work"
            work.mkdir()
            cfg_dir = base / ".config" / "orch"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "providers.toml").write_text(
                'schema_version = 1\n[providers.claude]\nenabled = true\nexecutable = "claude"\n'
                '[providers.claude.bindings.local-strong]\nmodel_tier = "strong"\n',
                encoding="utf-8",
            )

            proc = _run_orch(["providers", "--json"], cwd=work, home=base, extra_bin=fake_bin)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            by_name = {p["name"]: p for p in json.loads(proc.stdout)["data"]["providers"]}
            self.assertTrue(by_name["claude"]["available"])
            self.assertEqual(by_name["claude"]["version"], "claude 9.9.9-fake")
            self.assertEqual(by_name["claude"]["bindings"], ["local-strong"])

    def test_roster_init_dry_run_nonmutation_write_and_show(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            roster_file = base / ".config" / "orch" / "roster.toml"
            dry = _run_orch(["roster", "init", "--tool", "codex", "--dry-run", "--json"], cwd=base, home=base)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse(roster_file.exists())

            real = _run_orch(["roster", "init", "--tool", "codex", "--json"], cwd=base, home=base)
            self.assertEqual(real.returncode, 0, real.stderr)
            self.assertTrue(roster_file.exists())

            dup = _run_orch(["roster", "init", "--tool", "codex", "--json"], cwd=base, home=base)
            self.assertEqual(dup.returncode, 2)
            self.assertFalse(json.loads(dup.stdout)["ok"])

            shown = _run_orch(["roster", "--json"], cwd=base, home=base)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertTrue(json.loads(shown.stdout)["data"]["exists"])

    def test_config_show_and_invalid_arguments_envelope_command_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proc = _run_orch(["--json", "unknown-cmd"], cwd=base, home=base)
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["command"], "unknown-cmd")
            self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENTS")

            show = _run_orch(["config", "show", "--json"], cwd=base, home=base)
            self.assertEqual(show.returncode, 0, show.stderr)
            self.assertIn("orchestrator", json.loads(show.stdout)["data"])

            ver = _run_orch(["--json", "--version"], cwd=base, home=base)
            self.assertEqual(ver.returncode, 0, ver.stderr)
            ver_payload = json.loads(ver.stdout)
            self.assertEqual(ver_payload["command"], "version")
            self.assertTrue(ver_payload["ok"])

    def test_doctor_refuses_provider_executable_inside_repo_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            repo_bin = repo / "tools"
            repo_bin.mkdir()
            sentinel = base / "ran.txt"
            evil = repo_bin / "claude"
            evil.write_text(f"#!/bin/sh\necho ran > {sentinel}\necho 1.0\n", encoding="utf-8")
            evil.chmod(evil.stat().st_mode | stat.S_IXUSR)
            nested = repo / "sub" / "dir"
            nested.mkdir(parents=True)

            proc = _run_orch(["doctor", "--json"], cwd=nested, home=base, extra_bin=repo_bin)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(sentinel.exists())


if __name__ == "__main__":
    unittest.main()
