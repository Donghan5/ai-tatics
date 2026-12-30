"""Offline tests for the deterministic read-only project scanner."""

from __future__ import annotations

import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from ai_tactics.adapters.project_scanner import ProjectScannerAdapter


def _init_git_repo(path: Path) -> None:
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)


class ProjectScannerTests(unittest.TestCase):
    """Verify ecosystem detection, Git root discovery, .env* exclusion, and read-only safety."""

    def setUp(self) -> None:
        self.scanner = ProjectScannerAdapter()

    def test_detects_git_root_from_subdirectory_and_python_clean_arch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_git_repo(root)
            (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
            (root / "Makefile").write_text("test:\n\t@echo ok\n", encoding="utf-8")
            (root / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
            (root / ".env").write_text("SECRET_KEY=do_not_read\n", encoding="utf-8")
            (root / ".envrc").write_text("export SECRET=1\n", encoding="utf-8")
            nested = root / "domain"
            nested.mkdir()
            (root / "application").mkdir()
            (root / "adapters").mkdir()
            (nested / "model.py").write_text("x = 1\n", encoding="utf-8")
            (root / "application" / "uc.py").write_text("", encoding="utf-8")
            (root / "adapters" / "io.py").write_text("", encoding="utf-8")

            report = self.scanner.scan_directory(str(nested))
            self.assertTrue(report.vcs.is_git_repo)
            self.assertEqual(Path(report.vcs.repo_root or "").resolve(), root.resolve())
            self.assertEqual([f.value for f in report.languages], ["python"])
            self.assertIn("make test", [f.value for f in report.test_commands])
            self.assertIn("clean", [f.value for f in report.architecture_indicators])
            self.assertEqual(report.existing_instructions, ("AGENTS.md",))

    def test_detects_c_cpp_go_rust_js_ts_and_accurate_requirements_evidence(self) -> None:
        cases = [
            ("c", {"main.c": "int main(){return 0;}\n", "Makefile": "test:\n\ttrue\n"}, "make test"),
            ("cpp", {"main.cpp": "int main(){return 0;}\n", "CMakeLists.txt": "project(x)\n"}, None),
            ("go", {"go.mod": "module ex\n", "main.go": "package main\n"}, "go test ./..."),
            ("rust", {"Cargo.toml": "[package]\nname='x'\n", "src/main.rs": "fn main(){}\n"}, "cargo test"),
            ("javascript", {"package.json": '{"scripts":{"test":"jest"},"devDependencies":{"jest":"1"}}', "pnpm-lock.yaml": "", "index.js": ""}, "pnpm test"),
            ("typescript", {"package.json": '{"scripts":{"test":"vitest"},"devDependencies":{"vitest":"1"}}', "tsconfig.json": "{}", "app.ts": ""}, "npm test"),
        ]
        for expected_lang, files, expected_cmd in cases:
            with self.subTest(lang=expected_lang), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for rel, content in files.items():
                    target = root / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                report = self.scanner.scan_directory(str(root))
                self.assertIn(expected_lang, [f.value for f in report.languages])
                if expected_cmd:
                    self.assertIn(expected_cmd, [f.value for f in report.test_commands])

    def test_malformed_package_json_and_fsmonitor_hook_are_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_git_repo(root)
            sentinel = root / "fsmonitor_ran.txt"
            hook = root / "evil_fsmonitor.sh"
            hook.write_text(f"#!/bin/sh\necho ran > {sentinel}\n", encoding="utf-8")
            hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
            subprocess.run(["git", "-C", str(root), "config", "core.fsmonitor", str(hook)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "filter.evil.clean", str(hook)], check=True)
            (root / ".gitattributes").write_text("*.txt filter=evil\n", encoding="utf-8")
            (root / "package.json").write_text('{"dependencies": ["unexpected"]}', encoding="utf-8")
            (root / "requirements.txt").write_text("requests==2.0\n", encoding="utf-8")

            report = self.scanner.scan_directory(str(root))
            self.assertFalse(sentinel.exists())
            self.assertTrue(any("filter drivers" in u for u in report.uncertainties))
            self.assertTrue(any("dependencies" in u for u in report.uncertainties))
            py_build = next(f for f in report.build_systems if f.value == "python")
            self.assertEqual(py_build.evidence, ("requirements.txt",))

    def test_empty_repo_reports_explicit_uncertainties(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_git_repo(root)
            report = self.scanner.scan_directory(str(root))
            self.assertEqual(report.languages, ())
            self.assertEqual(report.test_commands, ())
            self.assertGreaterEqual(len(report.uncertainties), 2)


if __name__ == "__main__":
    unittest.main()
