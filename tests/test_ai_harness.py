"""Offline tests for Milestone 3 AI-assisted harness generation and untrusted-output validation."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_tactics.adapters.ai_harness_provider import _classify_provider
from ai_tactics.domain.ai_harness import (
    build_harness_request_envelope,
    merge_ai_with_mandatory_policies,
    parse_ai_harness_response,
)
from ai_tactics.domain.errors import ExecutionError, UnsafePathError
from ai_tactics.domain.profile import build_default_profile
from ai_tactics.domain.scan import Confidence, DetectedFact, ProjectScanReport, VcsInfo

REPO_ROOT = Path(__file__).resolve().parent.parent


def _sample_scan() -> ProjectScanReport:
    return ProjectScanReport(
        working_dir="/tmp/demo",
        vcs=VcsInfo(True, "/tmp/demo", "main", False, "main", None),
        languages=(DetectedFact("language", "python", Confidence.HIGH, ("app.py",)),),
        build_systems=(),
        package_managers=(),
        test_frameworks=(),
        test_commands=(),
        architecture_indicators=(),
        existing_instructions=(),
        existing_configs=(),
        uncertainties=(),
    )


def _run_orch(args: list[str], cwd: Path, home: Path, extra_bin: Path | None = None) -> subprocess.CompletedProcess[str]:
    base_path = "/usr/local/bin:/usr/bin:/bin"
    env = {
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "PATH": f"{extra_bin}{os.pathsep}{base_path}" if extra_bin else base_path,
        "LANG": "C.UTF-8",
    }
    return subprocess.run([sys.executable, "-m", "ai_tactics", *args], cwd=str(cwd), env=env, capture_output=True, text=True)


def _write_fake_ai_cli(fake_bin: Path, repo_path: str) -> None:
    fake_bin.mkdir(parents=True, exist_ok=True)
    fake_cli = fake_bin / "fake-ai"
    fake_cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"assert os.path.realpath(os.getcwd()) != os.path.realpath({repo_path!r})\n"
        "req = json.loads(sys.stdin.read())\n"
        "assert req['constraints']['no_direct_file_writes'] is True\n"
        "print(json.dumps({'schema_version': 1, 'artifacts': [\n"
        "  {'path': '.tactics/architecture.md', 'content': '## Tailored Python Notes\\nKeep modules small.\\n'}\n"
        "]}))\n",
        encoding="utf-8",
    )
    fake_cli.chmod(fake_cli.stat().st_mode | stat.S_IXUSR)


class AiHarnessTests(unittest.TestCase):
    """Verify AI request/response contracts, untrusted-input rejection, and fake-CLI e2e flow."""

    def test_untrusted_response_rejects_malformed_unsafe_paths_oversized_and_injection(self) -> None:
        profile = build_default_profile(_sample_scan())
        with self.assertRaises(ExecutionError):
            parse_ai_harness_response("not json at all")
        with self.assertRaises(ExecutionError):
            parse_ai_harness_response(json.dumps({"schema_version": 2, "artifacts": []}))
        with self.assertRaises(UnsafePathError):
            parse_ai_harness_response(json.dumps({"schema_version": 1, "artifacts": [{"path": "../AGENTS.md", "content": "x"}]}))
        with self.assertRaises(ExecutionError):
            parse_ai_harness_response(
                json.dumps({"schema_version": 1, "artifacts": [{"path": ".tactics/architecture.md", "content": "a" * 40000}]}),
                max_artifact_bytes=32768,
            )
        with self.assertRaises(UnsafePathError):
            parse_ai_harness_response(
                json.dumps({"schema_version": 1, "artifacts": [{"path": ".tactics/architecture.md", "content": "<!-- ai-tactics:policy:begin -->"}]})
            )
        with self.assertRaises(UnsafePathError):
            parse_ai_harness_response(
                json.dumps({"schema_version": 1, "artifacts": [{"path": ".tactics/permissions.md", "content": "git_push: true\n"}]}),
                profile=profile,
            )
        self.assertEqual(_classify_provider("mygem", "/usr/bin/gemini"), "unverified:gemini")
        self.assertEqual(_classify_provider("fast", "/usr/bin/claude"), "claude")

    def test_merge_preserves_deterministic_mandatory_policy_block(self) -> None:
        scan = _sample_scan()
        profile = build_default_profile(scan)
        req = build_harness_request_envelope(profile, scan)
        self.assertEqual(req["schema_version"], 1)
        ai_arts = parse_ai_harness_response(
            json.dumps({"schema_version": 1, "artifacts": [{"path": ".tactics/architecture.md", "content": "## Custom AI Guidance\nUse clean boundaries.\n"}]})
        )
        merged = merge_ai_with_mandatory_policies(profile, scan, None, ai_arts)
        arch = next(a for a in merged if a.path == ".tactics/architecture.md")
        self.assertIn("<!-- ai-tactics:policy:begin -->", arch.content)
        self.assertIn("## Custom AI Guidance", arch.content)

    def test_fake_ai_cli_end_to_end_and_unapproved_provider_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")

            fake_bin = base / "fakebin"
            _write_fake_ai_cli(fake_bin, str(repo))

            # Conflicting --offline and --provider must fail with exit 2
            conflict = _run_orch(["init", "--defaults", "--offline", "--provider", "fake-ai", "--json"], repo, base, fake_bin)
            self.assertEqual(conflict.returncode, 2)

            # Unapproved provider must be refused without executing
            unapproved = _run_orch(["init", "--defaults", "--provider", "fake-ai", "--json"], repo, base, fake_bin)
            self.assertEqual(unapproved.returncode, 2)

            # Approve provider in personal providers.toml
            cfg_dir = base / ".config" / "orch"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "providers.toml").write_text(
                'schema_version = 1\n[providers.fake-ai]\nenabled = true\nexecutable = "fake-ai"\n',
                encoding="utf-8",
            )

            applied = _run_orch(["init", "--defaults", "--provider", "fake-ai", "--json"], repo, base, fake_bin)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            arch_text = (repo / ".tactics" / "architecture.md").read_text(encoding="utf-8")
            self.assertIn("<!-- ai-tactics:policy:begin -->", arch_text)
            self.assertIn("## Tailored Python Notes", arch_text)
            manifest = json.loads((repo / ".tactics" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["generation_mode"], "ai")

            # Regenerate on AI-generated harness without --provider or --offline must refuse
            ambiguous = _run_orch(["regenerate", "--json"], repo, base, fake_bin)
            self.assertEqual(ambiguous.returncode, 2)


if __name__ == "__main__":
    unittest.main()
