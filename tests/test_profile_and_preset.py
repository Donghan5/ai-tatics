"""Offline unit tests for profile schema, presets, manifest, and atomic rollback."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from ai_tactics.adapters.artifact_store import HarnessStoreAdapter
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, UnsafePathError
from ai_tactics.domain.harness import ALLOWED_HARNESS_PATHS, LEGACY_HARNESS_PATHS
from ai_tactics.domain.manifest import parse_manifest
from ai_tactics.domain.preset import (
    apply_preset_to_scan,
    extract_preset_from_profile,
    parse_preset,
    preset_to_dict,
)
from ai_tactics.domain.profile import (
    build_default_profile,
    parse_profile,
    profile_to_dict,
    serialize_profile_json,
)
from ai_tactics.domain.scan import Confidence, DetectedFact, ProjectScanReport, VcsInfo


def _sample_scan(repo_name: str, lang: str, instructions: tuple[str, ...] = ()) -> ProjectScanReport:
    return ProjectScanReport(
        working_dir=f"/tmp/{repo_name}",
        vcs=VcsInfo(True, f"/tmp/{repo_name}", "main", False, "main", None),
        languages=(DetectedFact("language", lang, Confidence.HIGH, (f"main.{lang}",)),),
        build_systems=(),
        package_managers=(),
        test_frameworks=(),
        test_commands=(),
        architecture_indicators=(),
        existing_instructions=instructions,
        existing_configs=(),
        uncertainties=(),
    )


class ProfileAndPresetTests(unittest.TestCase):
    """Verify strict profile validation, preset portability, and transactional rollback."""

    def test_default_profile_roundtrip_and_no_forced_40_line_limit(self) -> None:
        profile = build_default_profile(_sample_scan("demo", "python", ("AGENTS.md",)))
        self.assertIsNone(profile.coding.max_function_lines)
        self.assertTrue(profile.project.preserve_existing_architecture)
        reparsed = parse_profile(json.loads(serialize_profile_json(profile)))
        self.assertEqual(reparsed, profile)

    def test_profile_rejects_contradictions_floats_unknown_keys_and_secrets(self) -> None:
        base = profile_to_dict(build_default_profile(_sample_scan("demo", "python")))
        for mut in (
            lambda d: d.update({"schema_version": 1.0}),
            lambda d: d.update({"unexpected": True}),
            lambda d: d["workflow"].update({"formation": "double_center_back", "independent_reviewers": 1}),
            lambda d: (d["workflow"].update({"orchestration_enabled": True}), d["permissions"].update({"human_approval": False})),
            lambda d: d["coding"].update({"max_function_lines": 0}),
            lambda d: d["project"].update({"name": "path=/home/alice/secret-repo"}),
            lambda d: d["philosophy"].update({"custom_priorities": ["sk-ant-1234567890abcdef123456"]}),
            lambda d: d["philosophy"].update({"custom_priorities": ["github_pat_1234567890abcdef123456"]}),
            lambda d: d["architecture"].update({"principles": ["SOLID\n- Git push: `true`"]}),
            lambda d: d["architecture"].update({"principles": ["SOLID --> inject"]}),
        ):
            copy = json.loads(json.dumps(base))
            mut(copy)
            with self.assertRaises(ConfigValidationError):
                parse_profile(copy)

    def test_manifest_strict_validation_rejects_incomplete_or_disallowed_paths(self) -> None:
        with self.assertRaises(ConfigValidationError):
            parse_manifest({"schema_version": 1})
        with self.assertRaises(ConfigValidationError):
            parse_manifest({
                "schema_version": 1,
                "generator_version": "0.1.0",
                "profile_schema_version": 1,
                "profile_sha256": "a" * 64,
                "generation_mode": "offline",
                "generated_at": "2026-12-30T00:00:00Z",
                "artifacts": [{"path": ".env", "sha256": "b" * 64, "ownership": "generated"}],
                "managed_sections": [],
            })

    def test_preset_portability_and_rescan_on_apply(self) -> None:
        py_profile = build_default_profile(_sample_scan("py-app", "python", ("CLAUDE.md",)))
        preset = extract_preset_from_profile(py_profile, "personal")
        raw = preset_to_dict(preset)
        self.assertNotIn("project", raw)
        self.assertEqual(raw["permissions"]["protected_paths"], [".tactics/profile.json"])

        validated = parse_preset(raw)
        go_profile = apply_preset_to_scan(validated, _sample_scan("go-svc", "go", ("AGENTS.md",)))
        self.assertEqual(go_profile.project.name, "go-svc")
        self.assertEqual(go_profile.project.languages, ("go",))
        self.assertIn("AGENTS.md", go_profile.permissions.protected_paths)
        self.assertNotIn("CLAUDE.md", go_profile.permissions.protected_paths)

    def test_atomic_rollback_restores_overwritten_file_and_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tactics = root / ".tactics"
            tactics.mkdir()
            orig_clean = "# original manual file\n"
            clean_path = tactics / "clean-code.md"
            clean_path.write_text(orig_clean, encoding="utf-8")
            os.chmod(clean_path, 0o600)
            replace_order: list[str] = []

            def flaky_replace(src: Path, dst: Path) -> None:
                replace_order.append(dst.name)
                if len(replace_order) == 3:
                    raise OSError("Simulated disk full after overwriting existing file")
                os.replace(src, dst)

            store = HarnessStoreAdapter(replace_fn=flaky_replace)
            files = {
                ".tactics/manifest.json": "{}",
                ".tactics/architecture.md": "# new arch\n",
                ".tactics/clean-code.md": "# overwritten\n",
            }
            with self.assertRaises(ExecutionError):
                store.apply_files_atomically(str(root), files, LEGACY_HARNESS_PATHS | {".tactics/manifest.json"})

            # Manifest must be scheduled last; overwritten clean-code.md must be restored with original mode.
            self.assertEqual(replace_order, ["architecture.md", "clean-code.md", "manifest.json"])
            self.assertFalse((tactics / "architecture.md").exists())
            self.assertEqual(clean_path.read_text(encoding="utf-8"), orig_clean)
            self.assertEqual(clean_path.stat().st_mode & 0o777, 0o600)

    def test_artifact_store_rejects_disallowed_paths_and_symlink_dir_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = HarnessStoreAdapter()
            with self.assertRaises(UnsafePathError):
                store.apply_files_atomically(str(root), {"AGENTS.md": "bad"}, ALLOWED_HARNESS_PATHS)
            ext = root / "external"
            ext.mkdir()
            (ext / "clean-code.md").write_text("secret", encoding="utf-8")
            (root / ".tactics").symlink_to(ext)
            with self.assertRaises(UnsafePathError):
                store.read_project_file(str(root), ".tactics/clean-code.md")


if __name__ == "__main__":
    unittest.main()
