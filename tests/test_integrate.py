"""Offline tests for Milestone 3 `orch integrate`, managed sections, and SKILL.md."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_tactics.domain.errors import ConfigValidationError
from ai_tactics.domain.integration import remove_managed_section, upsert_managed_section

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
    return subprocess.run([sys.executable, "-m", "ai_tactics", *args], cwd=str(cwd), env=env, capture_output=True, text=True)


class IntegrationTests(unittest.TestCase):
    """Verify idempotent managed sections, preservation of user edits, dry-run, and removal."""

    def test_managed_section_upsert_is_idempotent_and_removal_preserves_user_text(self) -> None:
        user_doc = "# My Project Rules\n\nKeep tests fast.\n"
        updated1, _ = upsert_managed_section(user_doc, "Managed body v1")
        updated2, _ = upsert_managed_section(updated1, "Managed body v1")
        self.assertEqual(updated1, updated2)
        self.assertIn("# My Project Rules", updated1)
        self.assertIn("Managed body v1", updated1)

        restored = remove_managed_section(updated1)
        self.assertEqual(restored, user_doc)

        with self.assertRaises(ConfigValidationError):
            upsert_managed_section("<!-- ai-tactics:begin -->\nunclosed\n", "body")

    def test_cli_integrate_dry_run_apply_idempotent_and_remove(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            orig_claude = "# Existing Claude Instructions\n\nDo not delete me.\n"
            (repo / "CLAUDE.md").write_text(orig_claude, encoding="utf-8")

            self.assertEqual(_run_orch(["init", "--defaults", "--offline"], repo, base).returncode, 0)

            dry = _run_orch(["integrate", "claude", "skill", "--dry-run", "--json"], repo, base)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), orig_claude)
            self.assertFalse((repo / ".tactics" / "SKILL.md").exists())

            applied = _run_orch(["integrate", "claude", "skill", "--json"], repo, base)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            claude_after = (repo / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("Do not delete me.", claude_after)
            self.assertIn("<!-- ai-tactics:begin -->", claude_after)
            self.assertTrue((repo / ".tactics" / "SKILL.md").is_file())
            manifest = json.loads((repo / ".tactics" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual({s["path"] for s in manifest["managed_sections"]}, {"CLAUDE.md", ".tactics/SKILL.md"})

            # Re-running integrate is idempotent (written=False)
            again = _run_orch(["integrate", "claude", "skill", "--json"], repo, base)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertFalse(json.loads(again.stdout)["data"]["written"])
            self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), claude_after)

            # Bare `orch integrate --remove` removes all tracked managed sections
            removed = _run_orch(["integrate", "--remove", "--json"], repo, base)
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), orig_claude)
            self.assertFalse((repo / ".tactics" / "SKILL.md").exists())
            manifest2 = json.loads((repo / ".tactics" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest2["managed_sections"], [])

    def test_integrate_refuses_symlinked_instruction_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(_run_orch(["init", "--defaults", "--offline"], repo, base).returncode, 0)

            outside = base / "outside.md"
            outside.write_text("outside", encoding="utf-8")
            (repo / "GEMINI.md").symlink_to(outside)

            res = _run_orch(["integrate", "gemini", "--json"], repo, base)
            self.assertEqual(res.returncode, 2)
            self.assertEqual(outside.read_text(encoding="utf-8"), "outside")

    def test_integrate_protects_unowned_skill_and_preserves_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(_run_orch(["init", "--defaults", "--offline"], repo, base).returncode, 0)

            # Unowned user-authored SKILL.md must NOT be overwritten or deleted
            user_skill = repo / ".tactics" / "SKILL.md"
            user_skill.write_text("# My hand-written skill\n", encoding="utf-8")
            self.assertEqual(_run_orch(["integrate", "skill", "--json"], repo, base).returncode, 3)
            self.assertEqual(_run_orch(["integrate", "skill", "--remove", "--json"], repo, base).returncode, 3)
            self.assertEqual(user_skill.read_text(encoding="utf-8"), "# My hand-written skill\n")

            # CRLF CLAUDE.md roundtrip preserves CRLF line endings
            crlf_orig = b"# User CRLF\r\n\r\nKeep CRLF.\r\n"
            claude_md = repo / "CLAUDE.md"
            claude_md.write_bytes(crlf_orig)
            self.assertEqual(_run_orch(["integrate", "claude", "--json"], repo, base).returncode, 0)
            self.assertIn(b"\r\n", claude_md.read_bytes())
            self.assertEqual(_run_orch(["integrate", "claude", "--remove", "--json"], repo, base).returncode, 0)
            self.assertEqual(claude_md.read_bytes(), crlf_orig)


if __name__ == "__main__":
    unittest.main()
