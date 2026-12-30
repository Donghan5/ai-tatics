"""Offline tests for relocatable Makefile installation, upgrade, and uninstall."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _isolated_env(home_dir: Path) -> dict[str, str]:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home_dir),
        "XDG_CONFIG_HOME": str(home_dir / ".config"),
        "XDG_STATE_HOME": str(home_dir / ".local" / "state"),
        "LANG": "C.UTF-8",
    }


class InstallWorkflowTests(unittest.TestCase):
    """Verify install, spaces in PREFIX, relocation, collision/symlink refusal, and uninstall."""

    def test_install_with_spaces_upgrade_relocation_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_copy = base / "source copy"
            shutil.copytree(REPO_ROOT / "src", src_copy / "src")
            shutil.copytree(REPO_ROOT / "scripts", src_copy / "scripts")
            shutil.copy2(REPO_ROOT / "Makefile", src_copy / "Makefile")
            prefix = base / "my install prefix"
            home = base / "home"
            home.mkdir()
            env = _isolated_env(home)

            res1 = subprocess.run(["make", "-C", str(src_copy), "install", f"PREFIX={prefix}"], env=env, capture_output=True, text=True)
            self.assertEqual(res1.returncode, 0, res1.stderr)
            res2 = subprocess.run(["make", "-C", str(src_copy), "install", f"PREFIX={prefix}"], env=env, capture_output=True, text=True)
            self.assertEqual(res2.returncode, 0, res2.stderr)

            shutil.rmtree(src_copy)
            orch_bin = prefix / "bin" / "orch"
            for args in (["--version"], ["--help"], ["doctor", "--json"]):
                proc = subprocess.run([str(orch_bin), *args], env=env, cwd=str(home), capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                if "--json" in args:
                    payload = json.loads(proc.stdout)
                    self.assertEqual(payload["schema_version"], 1)
                    self.assertTrue(payload["ok"])

            user_cfg = home / ".config" / "orch"
            user_cfg.mkdir(parents=True)
            (user_cfg / "keep.txt").write_text("keep", encoding="utf-8")
            un = subprocess.run(["make", "-C", str(REPO_ROOT), "uninstall", f"PREFIX={prefix}"], env=env, capture_output=True, text=True)
            self.assertEqual(un.returncode, 0, un.stderr)
            self.assertFalse(orch_bin.exists())
            self.assertTrue((user_cfg / "keep.txt").exists())

    def test_refuses_unrelated_binary_symlink_parents_and_forged_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = _isolated_env(base / "home")
            (base / "home").mkdir()

            # Unrelated binary collision
            prefix = base / "p1"
            (prefix / "bin").mkdir(parents=True)
            unrelated = prefix / "bin" / "orch"
            unrelated.write_text("#!/bin/sh\necho other\n", encoding="utf-8")
            res = subprocess.run(["make", "-C", str(REPO_ROOT), "install", f"PREFIX={prefix}"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertEqual(unrelated.read_text(encoding="utf-8"), "#!/bin/sh\necho other\n")

            # Symlinked parent directory (PREFIX/bin -> external)
            prefix2 = base / "p2"
            prefix2.mkdir()
            ext_bin = base / "ext_bin"
            ext_bin.mkdir()
            (prefix2 / "bin").symlink_to(ext_bin)
            res2 = subprocess.run(["make", "-C", str(REPO_ROOT), "install", f"PREFIX={prefix2}"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res2.returncode, 0)
            self.assertFalse((ext_bin / "orch").exists())

            # Empty forged marker refuses install
            prefix3 = base / "p3"
            share_dir = prefix3 / "share" / "ai-tactics"
            share_dir.mkdir(parents=True)
            (share_dir / ".ai-tactics-install").write_text("", encoding="utf-8")
            res3 = subprocess.run(["make", "-C", str(REPO_ROOT), "install", f"PREFIX={prefix3}"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res3.returncode, 0)

    def test_relative_prefix_works_from_other_cwd_and_refuses_symlink_releases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            home.mkdir()
            env = _isolated_env(home)

            # Relative PREFIX installed from base, executed from home
            res = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "install_orch.py"), "install", "rel_out"],
                cwd=str(base),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            orch_bin = base / "rel_out" / "bin" / "orch"
            proc = subprocess.run([str(orch_bin), "--version", "--json"], cwd=str(home), env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["ok"])

            # Symlinked releases/ directory refuses upgrade and preserves external sentinel
            ext_dir = base / "external_dir"
            sentinel = ext_dir / "keep_me"
            sentinel.mkdir(parents=True)
            rel_dir = base / "rel_out" / "share" / "ai-tactics" / "releases"
            shutil.rmtree(rel_dir)
            rel_dir.symlink_to(ext_dir)
            bad = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "install_orch.py"), "install", "rel_out"],
                cwd=str(base),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertTrue(sentinel.exists())


if __name__ == "__main__":
    unittest.main()
