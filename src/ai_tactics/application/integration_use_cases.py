"""Milestone 3 application use cases for safe, opt-in agent integrations (SPEC §15)."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.application.ports import ClockPort, ConfigStorePort, HarnessStorePort, ProjectScannerPort
from ai_tactics.domain.errors import ConfigValidationError, ExitCode, TacticsError
from ai_tactics.domain.harness import FileDiff, PlannedArtifact, compute_file_diffs
from ai_tactics.domain.integration import (
    INTEGRATION_ALLOWLIST,
    MANAGED_MARKER_ID,
    PATH_TO_INTEGRATION,
    extract_managed_block,
    remove_managed_section,
    render_managed_section_body,
    render_skill_md,
    resolve_integration_target,
    upsert_managed_section,
)
from ai_tactics.domain.manifest import (
    MANIFEST_SCHEMA_VERSION,
    HarnessManifest,
    ManagedSectionRecord,
    compute_sha256,
    parse_manifest,
    serialize_manifest_json,
)
from ai_tactics.domain.profile import PROFILE_SCHEMA_VERSION, ProjectProfile, parse_profile, serialize_profile_json
from ai_tactics.domain.version import APP_VERSION

INTEGRATION_WRITE_ALLOWLIST = INTEGRATION_ALLOWLIST | frozenset({".tactics/manifest.json"})


@dataclass(frozen=True)
class IntegrationResult:
    """Outcome of `orch integrate` (install/update or --remove)."""

    repo_root: str
    providers: tuple[str, ...]
    removed: bool
    written: bool
    dry_run: bool
    diffs: tuple[FileDiff, ...]


class IntegrationUseCases:
    """Opt-in, idempotent, reversible project integrations enforcing manifest ownership."""

    def __init__(
        self,
        scanner: ProjectScannerPort,
        config_store: ConfigStorePort,
        harness_store: HarnessStorePort,
        clock: ClockPort,
    ) -> None:
        self._scanner = scanner
        self._config_store = config_store
        self._harness_store = harness_store
        self._clock = clock

    def _resolve_root_and_profile(self, working_dir: str) -> tuple[str, ProjectProfile]:
        scan = self._scanner.scan_directory(working_dir)
        if scan.vcs.git_error:
            raise ConfigValidationError(f"Git repository probe failed: {scan.vcs.git_error}")
        root = scan.vcs.repo_root if scan.vcs.is_git_repo and scan.vcs.repo_root else scan.working_dir
        raw, err = self._config_store.load_project_profile_raw(root)
        if err:
            raise ConfigValidationError(err)
        if raw is None:
            raise ConfigValidationError(f"No .tactics/profile.json in {root}. Run 'orch init' first.")
        return root, parse_profile(raw)

    def _load_manifest(self, repo_root: str) -> HarnessManifest | None:
        raw, err = self._harness_store.load_manifest_raw(repo_root)
        if err:
            raise ConfigValidationError(f"Invalid .tactics/manifest.json: {err}")
        return parse_manifest(raw) if raw is not None else None

    def _verify_ownership(
        self, rel_path: str, current_text: str | None, tracked: dict[str, ManagedSectionRecord], is_skill: bool, force: bool
    ) -> None:
        if current_text is None or force:
            return
        record = tracked.get(rel_path)
        if is_skill:
            if record is None or compute_sha256(current_text) != record.sha256:
                raise TacticsError(
                    "MANUAL_EDIT_CONFLICT",
                    f"Unowned or manually modified '{rel_path}' detected.",
                    ExitCode.APPROVAL_REQUIRED,
                    ("Pass '--force' to overwrite/remove, or '--dry-run' to preview.",),
                )
            return
        block = extract_managed_block(current_text)
        if block is not None and (record is None or compute_sha256(block) != record.sha256):
            raise TacticsError(
                "MANUAL_EDIT_CONFLICT",
                f"Unowned or manually modified managed section in '{rel_path}'.",
                ExitCode.APPROVAL_REQUIRED,
                ("Pass '--force' to overwrite/remove, or '--dry-run' to preview.",),
            )

    def _plan_one_target(
        self,
        key: str,
        rel_path: str,
        cur: str | None,
        profile: ProjectProfile,
        remove: bool,
    ) -> tuple[str | None, ManagedSectionRecord | None]:
        if key == "skill":
            if remove:
                return None, None
            text = render_skill_md(profile)
            return text, ManagedSectionRecord(rel_path, "skill", compute_sha256(text))
        if remove:
            return (remove_managed_section(cur) if cur is not None else None), None
        new_text, block = upsert_managed_section(cur, render_managed_section_body(profile))
        return new_text, ManagedSectionRecord(rel_path, MANAGED_MARKER_ID, compute_sha256(block))

    def _build_updated_manifest(
        self,
        profile: ProjectProfile,
        manifest: HarnessManifest | None,
        section_updates: dict[str, ManagedSectionRecord | None],
    ) -> tuple[HarnessManifest, bool]:
        old_secs = manifest.managed_sections if manifest else ()
        merged: dict[str, ManagedSectionRecord] = {s.path: s for s in old_secs}
        for path, rec in section_updates.items():
            if rec is None:
                merged.pop(path, None)
            else:
                merged[path] = rec
        ordered_secs = tuple(merged[k] for k in sorted(merged))
        changed = ordered_secs != old_secs
        if manifest is not None:
            updated = HarnessManifest(
                manifest.schema_version,
                manifest.generator_version,
                manifest.profile_schema_version,
                manifest.profile_sha256,
                manifest.generation_mode,
                self._clock.now_utc_iso() if changed else manifest.generated_at,
                manifest.artifacts,
                ordered_secs,
            )
            return updated, changed
        return (
            HarnessManifest(
                MANIFEST_SCHEMA_VERSION,
                APP_VERSION,
                PROFILE_SCHEMA_VERSION,
                compute_sha256(serialize_profile_json(profile)),
                "offline",
                self._clock.now_utc_iso(),
                (),
                ordered_secs,
            ),
            True,
        )

    def integrate(
        self,
        working_dir: str,
        providers: tuple[str, ...],
        dry_run: bool = False,
        remove: bool = False,
        force: bool = False,
    ) -> IntegrationResult:
        """Apply or remove opt-in agent integrations atomically with ownership checks."""
        root, profile = self._resolve_root_and_profile(working_dir)
        manifest = self._load_manifest(root)
        tracked = {s.path: s for s in (manifest.managed_sections if manifest else ())}
        resolved_providers = providers
        if not resolved_providers and remove:
            resolved_providers = tuple(PATH_TO_INTEGRATION[p] for p in sorted(tracked) if p in PATH_TO_INTEGRATION)
        if not resolved_providers:
            raise ConfigValidationError("Specify at least one integration target: claude, codex, gemini, or skill.")
        existing: dict[str, str | None] = {}
        planned_all: list[PlannedArtifact] = []
        changed_writes: dict[str, str | None] = {}
        section_updates: dict[str, ManagedSectionRecord | None] = {}
        for prov in resolved_providers:
            key, rel_path = resolve_integration_target(prov)
            cur = self._harness_store.read_project_file(root, rel_path, INTEGRATION_ALLOWLIST)
            self._verify_ownership(rel_path, cur, tracked, key == "skill", force)
            existing[rel_path] = cur
            new_val, sec_rec = self._plan_one_target(key, rel_path, cur, profile, remove)
            planned_all.append(PlannedArtifact(rel_path, new_val))
            section_updates[rel_path] = sec_rec
            if new_val != cur:
                changed_writes[rel_path] = new_val
        diffs = compute_file_diffs(tuple(planned_all), existing)
        updated_manifest, manifest_changed = self._build_updated_manifest(profile, manifest, section_updates)
        needs_write = bool(changed_writes) or manifest_changed
        if not dry_run and needs_write:
            writes = dict(changed_writes)
            writes[".tactics/manifest.json"] = serialize_manifest_json(updated_manifest)
            self._harness_store.apply_files_atomically(root, writes, INTEGRATION_WRITE_ALLOWLIST)
        return IntegrationResult(root, resolved_providers, remove, not dry_run and needs_write, dry_run, diffs)
