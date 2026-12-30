"""Unit tests for providers, roster, orchestrator, and effective configuration validation."""

from __future__ import annotations

import tempfile
import tomllib
import unittest
from pathlib import Path

from ai_tactics.adapters.toml_config_store import TomlConfigStoreAdapter
from ai_tactics.domain.effective_config import resolve_effective_config
from ai_tactics.domain.errors import ConfigValidationError, UnsafePathError
from ai_tactics.domain.project_config import parse_orchestrator_config
from ai_tactics.domain.providers import parse_providers_config
from ai_tactics.domain.roster import build_single_tool_roster, parse_roster_config, render_roster_toml


def _valid_orchestrator_raw() -> dict[str, object]:
    return {
        "schema_version": 3,
        "review": {
            "diversity": "prefer_distinct",
            "slots": [
                {"id": "correctness", "focus": "requirements"},
                {"id": "reliability", "focus": "recovery"},
            ],
        },
        "setup": {"commands": []},
        "checks": {"commands": [["pytest"]], "timeout_seconds": 300},
        "paths": {"allowed": ["src/**"], "protected": ["Makefile"], "existing_tests": ["tests/**"]},
        "limits": {
            "max_fix_cycles": 2,
            "max_debugger_calls": 1,
            "repeat_failures": 2,
            "agent_timeout_seconds": 600,
        },
    }


class ConfigAndRosterTests(unittest.TestCase):
    """Verify strict schema validation, cross-file checks, and symlink refusal."""

    def test_providers_config_rejects_float_version_and_unknown_keys(self) -> None:
        cfg = parse_providers_config({
            "schema_version": 1,
            "providers": {"claude": {"enabled": True, "executable": "claude", "bindings": {}}},
        })
        self.assertTrue(cfg.providers["claude"].enabled)
        for bad in ({"schema_version": 1.0}, {"schema_version": 2}, {"schema_version": 1, "extra": True}):
            with self.assertRaises(ConfigValidationError):
                parse_providers_config(bad)

    def test_roster_roundtrip_parses_identically_and_rejects_bad_tool_names(self) -> None:
        roster = build_single_tool_roster("claude")
        reparsed = parse_roster_config(tomllib.loads(render_roster_toml(roster)))
        self.assertEqual(reparsed, roster)
        with self.assertRaises(ConfigValidationError):
            build_single_tool_roster('bad"tool')
        with self.assertRaises(ConfigValidationError):
            parse_roster_config({
                "schema_version": 3.0,
                "quotas": {"main": {"max_calls_per_run": 10}},
                "profiles": {"p": {"tool": "claude", "binding": "b", "tier": "strong", "quota": "main"}},
                "roles": {"planner": ["p"]},
            })

    def test_mixed_provider_budget_and_binding_cross_validation(self) -> None:
        orch = parse_orchestrator_config(_valid_orchestrator_raw())
        roster = parse_roster_config({
            "schema_version": 3,
            "quotas": {"main": {"max_calls_per_run": 12}, "reserve": {"max_calls_per_run": 1}},
            "profiles": {
                "deep": {"tool": "claude", "binding": "local-strong", "tier": "strong", "quota": "main"},
                "res": {"tool": "codex", "binding": "missing-bind", "tier": "strong", "quota": "reserve"},
            },
            "roles": {
                "planner": ["deep"],
                "implementer": ["deep"],
                "debugger": ["res"],
                "correctness": ["deep"],
                "reliability": ["res"],
            },
        })
        providers = parse_providers_config({
            "schema_version": 1,
            "providers": {
                "codex": {"enabled": True, "executable": "codex", "bindings": {"local-debug": {"model_tier": "strong"}}},
            },
        })
        eff = resolve_effective_config(None, providers, roster, orch)
        self.assertFalse(eff.is_valid)
        self.assertTrue(any("unknown binding 'missing-bind'" in e for e in eff.errors))
        self.assertTrue(any("Quota 'reserve' max_calls_per_run=1" in w for w in eff.warnings))

    def test_effective_config_cross_validation_and_warnings(self) -> None:
        raw = _valid_orchestrator_raw()
        raw["review"] = {"diversity": "session", "slots": [{"id": "correctness", "focus": "req"}]}
        raw["paths"] = {"allowed": ["**"], "protected": [], "existing_tests": []}
        orch = parse_orchestrator_config(raw)
        roster = build_single_tool_roster("claude")
        profile = {"workflow": {"independent_reviewers": 2, "max_fix_cycles": 3}}

        eff = resolve_effective_config(None, None, roster, orch, profile_raw=profile)
        self.assertFalse(eff.is_valid)
        self.assertTrue(any("Reduced-assurance" in w for w in eff.warnings))
        self.assertTrue(any("contains '**'" in w for w in eff.warnings))
        self.assertTrue(any("independent_reviewers" in e for e in eff.errors))
        self.assertTrue(any("max_fix_cycles" in e for e in eff.errors))

    def test_toml_store_refuses_symlinks_and_handles_invalid_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg_dir = base / "cfg"
            cfg_dir.mkdir()
            (cfg_dir / "providers.toml").write_bytes(b"\xff\xfe")
            target = base / "target.toml"
            target.write_text("schema_version = 3\n", encoding="utf-8")
            (cfg_dir / "roster.toml").symlink_to(target)
            store = TomlConfigStoreAdapter(config_dir=cfg_dir)
            _, prov_err = store.load_providers_config()
            self.assertIsNotNone(prov_err)
            _, err = store.load_roster_config()
            self.assertIn("symlink", err or "")
            with self.assertRaises(UnsafePathError):
                store.save_roster_toml(render_roster_toml(build_single_tool_roster("claude")))


if __name__ == "__main__":
    unittest.main()
