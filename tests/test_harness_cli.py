"""Offline end-to-end CLI tests for Milestone 2: init, validate, regenerate, preset."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_orch(args: list[str], cwd: Path, home: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
    }
    return subprocess.run(
        [sys.executable, "-m", "ai_tactics", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


def _make_git_repo(path: Path, files: dict[str, str]) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


class HarnessCliTests(unittest.TestCase):
    """End-to-end offline tests for Milestone 2 commands and safety invariants."""

    def test_init_dry_run_apply_preserve_agents_and_repeat_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "py-repo"
            _make_git_repo(repo, {"app.py": "x = 1\n", "AGENTS.md": "# custom user rules\n"})

            dry = _run_orch(["init", "--defaults", "--offline", "--dry-run", "--json"], repo, base)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse((repo / ".tactics").exists())

            applied = _run_orch(["init", "--defaults", "--offline", "--json"], repo, base)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertTrue((repo / ".tactics" / "profile.json").is_file())
            self.assertTrue((repo / ".tactics" / "manifest.json").is_file())
            self.assertEqual((repo / "AGENTS.md").read_text(encoding="utf-8"), "# custom user rules\n")

            repeat = _run_orch(["init", "--defaults", "--offline", "--json"], repo, base)
            self.assertEqual(repeat.returncode, 3)
            self.assertEqual(json.loads(repeat.stdout)["error"]["code"], "ALREADY_INITIALIZED")

    def test_validate_and_regenerate_detect_manual_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "app"
            _make_git_repo(repo, {"main.py": "pass\n"})
            self.assertEqual(_run_orch(["init", "--defaults", "--offline"], repo, base).returncode, 0)

            val_ok = _run_orch(["validate", "--json"], repo, base)
            self.assertEqual(val_ok.returncode, 0, val_ok.stderr)
            self.assertTrue(json.loads(val_ok.stdout)["data"]["valid"])

            harness_md = repo / ".tactics" / "harness.md"
            original = harness_md.read_text(encoding="utf-8")
            harness_md.write_text(original.replace("## Safety", "# manual edit\n\n## Safety"), encoding="utf-8")

            val_warn = _run_orch(["validate", "--json"], repo, base)
            self.assertEqual(val_warn.returncode, 0)
            self.assertIn(".tactics/harness.md", json.loads(val_warn.stdout)["data"]["manual_edits"])

            reg_blocked = _run_orch(["regenerate", "--offline", "--json"], repo, base)
            self.assertEqual(reg_blocked.returncode, 3)
            self.assertEqual(json.loads(reg_blocked.stdout)["error"]["code"], "MANUAL_EDIT_CONFLICT")

            reg_forced = _run_orch(["regenerate", "--offline", "--force", "--json"], repo, base)
            self.assertEqual(reg_forced.returncode, 0, reg_forced.stderr)
            self.assertNotIn("# manual edit", harness_md.read_text(encoding="utf-8"))

    def test_preset_lifecycle_and_apply_to_different_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            py_repo = base / "py-repo"
            go_repo = base / "go-repo"
            _make_git_repo(py_repo, {"main.py": "pass\n"})
            _make_git_repo(go_repo, {"go.mod": "module ex\n", "main.go": "package main\n"})

            self.assertEqual(_run_orch(["init", "--defaults", "--offline"], py_repo, base).returncode, 0)
            self.assertEqual(_run_orch(["preset", "save", "personal", "--json"], py_repo, base).returncode, 0)

            listed = _run_orch(["preset", "list", "--json"], py_repo, base)
            self.assertEqual(json.loads(listed.stdout)["data"]["presets"], ["personal"])

            exported = base / "exported.json"
            exp = _run_orch(["preset", "export", "personal", "-o", str(exported), "--json"], py_repo, base)
            self.assertEqual(exp.returncode, 0, exp.stderr)
            imp = _run_orch(["preset", "import", str(exported), "--name", "shared", "--json"], py_repo, base)
            self.assertEqual(imp.returncode, 0, imp.stderr)

            applied = _run_orch(["init", "--preset", "shared", "--offline", "--json"], go_repo, base)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            go_profile = json.loads((go_repo / ".tactics" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(go_profile["project"]["name"], "go-repo")
            self.assertEqual(go_profile["project"]["languages"], ["go"])

    def test_non_interactive_fail_fast_for_init_and_interview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            _make_git_repo(repo, {"main.py": "pass\n"})

            res_init = _run_orch(["init", "--non-interactive", "--json"], repo, base)
            self.assertEqual(res_init.returncode, 2)
            self.assertEqual(json.loads(res_init.stdout)["error"]["code"], "NON_INTERACTIVE_MODE_REQUIRED")

            res_int = _run_orch(["interview", "--non-interactive", "--json"], repo, base)
            self.assertEqual(res_int.returncode, 2)
            self.assertEqual(json.loads(res_int.stdout)["error"]["code"], "INTERACTIVE_REQUIRED")

    def test_untracked_file_corrupt_manifest_and_preset_dry_run_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            _make_git_repo(repo, {"main.py": "pass\n", ".tactics/harness.md": "# my custom testing notes\n"})

            # Untracked .tactics/harness.md must NOT be overwritten without --force
            blocked = _run_orch(["init", "--defaults", "--offline", "--json"], repo, base)
            self.assertEqual(blocked.returncode, 3)
            self.assertEqual((repo / ".tactics" / "harness.md").read_text(encoding="utf-8"), "# my custom testing notes\n")

            # Force init, then corrupt manifest -> regenerate must fail with exit 2 (not overwrite)
            self.assertEqual(_run_orch(["init", "--defaults", "--offline", "--force"], repo, base).returncode, 0)
            (repo / ".tactics" / "manifest.json").write_text("{broken json", encoding="utf-8")
            corrupt = _run_orch(["regenerate", "--offline", "--json"], repo, base)
            self.assertEqual(corrupt.returncode, 2)

            # Preset export --dry-run must NOT overwrite existing file
            self.assertEqual(_run_orch(["preset", "save", "p1"], repo, base).returncode, 0)
            dest = base / "keep.json"
            dest.write_text("original", encoding="utf-8")
            dry_exp = _run_orch(["preset", "export", "p1", "-o", str(dest), "--force", "--dry-run", "--json"], repo, base)
            self.assertEqual(dry_exp.returncode, 0, dry_exp.stderr)
            self.assertEqual(dest.read_text(encoding="utf-8"), "original")


if __name__ == "__main__":
    unittest.main()
