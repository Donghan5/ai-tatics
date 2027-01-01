"""Milestone 2 application use cases: init, interview, validate, preset, regenerate."""

from __future__ import annotations

from dataclasses import dataclass

from ai_tactics.application.ports import (
    AgentLauncherPort,
    ClockPort,
    ConfigStorePort,
    DraftStorePort,
    HarnessProviderPort,
    HarnessStorePort,
    PresetStorePort,
    ProjectScannerPort,
)
from ai_tactics.domain.ai_harness import (
    build_harness_request_envelope,
    merge_ai_with_mandatory_policies,
    parse_ai_harness_response,
)
from ai_tactics.domain.effective_config import resolve_effective_config
from ai_tactics.domain.errors import ConfigValidationError, ExitCode, TacticsError
from ai_tactics.domain.harness import (
    ALLOWED_HARNESS_PATHS,
    HARNESS_PATH,
    LEGACY_HARNESS_PATHS,
    FileDiff,
    PlannedArtifact,
    compute_file_diffs,
    has_same_guide,
    render_offline_harness,
)
from ai_tactics.domain.handoff import (
    LAUNCHABLE_AGENTS,
    HandoffOutcome,
    LaunchableAgent,
    build_launch_command,
    render_handoff_prompt,
)
from ai_tactics.domain.manifest import (
    MANIFEST_SCHEMA_VERSION,
    HarnessManifest,
    build_artifact_record,
    compute_sha256,
    detect_manual_edits,
    find_artifact_record,
    has_customized_guide,
    parse_manifest,
    plan_legacy_removals,
    preserve_customized_guide,
    serialize_manifest_json,
)
from ai_tactics.domain.orchestrator_template import (
    ORCHESTRATOR_PATH,
    OrchestrationSetup,
    build_orchestrator_draft,
    enable_orchestration,
    render_orchestrator_toml,
)
from ai_tactics.domain.preset import (
    Preset,
    apply_preset_to_scan,
    extract_preset_from_profile,
    parse_preset,
    serialize_preset_json,
    validate_preset_name,
)
from ai_tactics.domain.profile import (
    PROFILE_SCHEMA_VERSION,
    ProjectProfile,
    build_default_profile,
    parse_profile,
    profile_to_dict,
    serialize_profile_json,
)
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.scan import ProjectScanReport
from ai_tactics.domain.version import APP_VERSION

TACTICS_WRITE_ALLOWLIST = ALLOWED_HARNESS_PATHS | LEGACY_HARNESS_PATHS | frozenset({
    ".tactics/profile.json",
    ".tactics/manifest.json",
    ORCHESTRATOR_PATH,
})


@dataclass(frozen=True)
class OrchestrationPlan:
    """Resolved profile, execution policy, and optional new orchestrator.toml for one apply."""

    profile: ProjectProfile
    config: OrchestratorConfig | None
    new_files: tuple[PlannedArtifact, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class HarnessApplyResult:
    """Outcome of `orch init` or `orch regenerate`."""

    repo_root: str
    mode: str
    written: bool
    dry_run: bool
    diffs: tuple[FileDiff, ...]
    manual_edits: tuple[str, ...]
    profile: ProjectProfile
    notes: tuple[str, ...] = ()
    needs_handoff: bool = False


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of `orch validate`."""

    repo_root: str
    valid: bool
    profile_valid: bool
    manifest_valid: bool
    manual_edits: tuple[str, ...]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]


class HarnessUseCases:
    """Use cases for Milestone 2 Personalized Harness Builder (offline)."""

    def __init__(
        self,
        scanner: ProjectScannerPort,
        config_store: ConfigStorePort,
        harness_store: HarnessStorePort,
        preset_store: PresetStorePort,
        draft_store: DraftStorePort,
        clock: ClockPort,
        ai_provider: HarnessProviderPort | None = None,
        agent_launcher: AgentLauncherPort | None = None,
    ) -> None:
        self._scanner = scanner
        self._config_store = config_store
        self._harness_store = harness_store
        self._preset_store = preset_store
        self._draft_store = draft_store
        self._clock = clock
        self._ai_provider = ai_provider
        self._agent_launcher = agent_launcher

    def resolve_target_root(self, working_dir: str) -> tuple[str, ProjectScanReport]:
        """Scan directory and return target root (Git root if in repo, else working_dir)."""
        scan = self._scanner.scan_directory(working_dir)
        if scan.vcs.git_error:
            raise ConfigValidationError(f"Git repository probe failed: {scan.vcs.git_error}")
        root = scan.vcs.repo_root if scan.vcs.is_git_repo and scan.vcs.repo_root else scan.working_dir
        return root, scan

    def _load_manifest_safe(self, repo_root: str) -> tuple[HarnessManifest | None, str | None]:
        raw, err = self._harness_store.load_manifest_raw(repo_root)
        if err:
            return None, err
        if raw is None:
            return None, None
        try:
            return parse_manifest(raw), None
        except ConfigValidationError as exc:
            return None, exc.message

    def _read_existing_files(
        self, repo_root: str, planned: tuple[PlannedArtifact, ...]
    ) -> dict[str, str | None]:
        result: dict[str, str | None] = {
            ".tactics/profile.json": self._harness_store.read_project_file(repo_root, ".tactics/profile.json")
        }
        for item in planned:
            result[item.path] = self._harness_store.read_project_file(repo_root, item.path)
        return result

    def _preserve_customized_guides(
        self, repo_root: str, manifest: HarnessManifest | None, planned: tuple[PlannedArtifact, ...]
    ) -> tuple[PlannedArtifact, ...]:
        existing = self._read_existing_files(repo_root, planned)
        return tuple(
            preserve_customized_guide(item, find_artifact_record(manifest, item.path), existing[item.path])
            for item in planned
        )

    def _detect_conflicts(
        self,
        manifest: HarnessManifest | None,
        planned: tuple[PlannedArtifact, ...],
        existing: dict[str, str | None],
    ) -> tuple[str, ...]:
        tracked = {a.path for a in manifest.artifacts} if manifest else set()
        conflicts = set(detect_manual_edits(manifest, existing))
        for item in planned:
            cur = existing.get(item.path)
            if cur is not None and item.path not in tracked and cur != item.content:
                conflicts.add(item.path)
            record = find_artifact_record(manifest, item.path)
            if cur is not None and item.content is not None and has_customized_guide(record, cur):
                if not has_same_guide(cur, item.content):
                    conflicts.add(item.path)
        return tuple(sorted(conflicts))

    def _check_apply_conflicts(
        self,
        existing: dict[str, str | None],
        conflicts: tuple[str, ...],
        force: bool,
        allow_existing_profile: bool,
    ) -> None:
        if not allow_existing_profile and existing.get(".tactics/profile.json") is not None and not force:
            raise TacticsError(
                "ALREADY_INITIALIZED",
                "Project already has .tactics/profile.json. Use --force or 'orch regenerate'.",
                ExitCode.APPROVAL_REQUIRED,
                ("Run 'orch regenerate' to update derived files, or pass '--force'.",),
            )
        if conflicts and not force:
            raise TacticsError(
                "MANUAL_EDIT_CONFLICT",
                f"Untracked or manually edited file(s) detected: {', '.join(conflicts)}.",
                ExitCode.APPROVAL_REQUIRED,
                ("Pass '--force' to overwrite manual edits, or '--dry-run' to inspect diff.",),
            )

    def _build_manifest(
        self,
        profile_json: str,
        planned: tuple[PlannedArtifact, ...],
        existing_manifest: HarnessManifest | None,
        generation_mode: str = "offline",
    ) -> HarnessManifest:
        return HarnessManifest(
            schema_version=MANIFEST_SCHEMA_VERSION,
            generator_version=APP_VERSION,
            profile_schema_version=PROFILE_SCHEMA_VERSION,
            profile_sha256=compute_sha256(profile_json),
            generation_mode=generation_mode,
            generated_at=self._clock.now_utc_iso(),
            artifacts=tuple(build_artifact_record(item) for item in planned if item.content is not None),
            managed_sections=existing_manifest.managed_sections if existing_manifest else (),
        )

    def _load_validated_orch(self, repo_root: str, scan: ProjectScanReport, profile: ProjectProfile) -> OrchestratorConfig | None:
        orch_cfg, orch_err = self._config_store.load_orchestrator_config(repo_root)
        if orch_err:
            raise ConfigValidationError(orch_err)
        eff = resolve_effective_config(scan, None, None, orch_cfg, profile_raw=profile_to_dict(profile))
        if not eff.is_valid:
            raise ConfigValidationError("; ".join(eff.errors))
        return orch_cfg

    def _plan_orchestration(
        self, repo_root: str, scan: ProjectScanReport, profile: ProjectProfile, setup: OrchestrationSetup | None
    ) -> OrchestrationPlan:
        """Plan a new orchestrator.toml when requested; an existing file is never replaced."""
        if setup is None:
            return OrchestrationPlan(profile, self._load_validated_orch(repo_root, scan, profile))
        enabled = enable_orchestration(profile)
        existing = self._load_validated_orch(repo_root, scan, enabled)
        if existing is not None:
            return OrchestrationPlan(enabled, existing, notes=("Kept existing orchestrator.toml unchanged.",))
        draft = build_orchestrator_draft(enabled, scan, setup)
        new_file = PlannedArtifact(ORCHESTRATOR_PATH, render_orchestrator_toml(draft.config))
        return OrchestrationPlan(enabled, draft.config, (new_file,), draft.notes)

    def _resolve_approved_provider(self, provider_name: str) -> tuple[str, tuple[str, ...]]:
        if self._ai_provider is None:
            raise ConfigValidationError("No AI harness provider adapter is configured.")
        prov_cfg, prov_err = self._config_store.load_providers_config()
        if prov_err:
            raise ConfigValidationError(prov_err)
        if prov_cfg is None or provider_name not in prov_cfg.providers:
            raise ConfigValidationError(
                f"Provider '{provider_name}' is not declared in ~/.config/orch/providers.toml."
            )
        entry = prov_cfg.providers[provider_name]
        if not entry.enabled:
            raise ConfigValidationError(
                f"Provider '{provider_name}' is disabled in providers.toml; enable it explicitly first."
            )
        return entry.executable, ()

    def _finalize_apply(
        self,
        repo_root: str,
        plan: OrchestrationPlan,
        planned: tuple[PlannedArtifact, ...],
        manifest: HarnessManifest | None,
        mode: str,
        generation_mode: str,
        dry_run: bool,
        force: bool,
        allow_existing_profile: bool,
    ) -> HarnessApplyResult:
        planned = (*planned, *plan_legacy_removals(manifest))
        existing = self._read_existing_files(repo_root, planned)
        conflicts = self._detect_conflicts(manifest, planned, existing)
        profile_json = serialize_profile_json(plan.profile)
        all_planned = (PlannedArtifact(".tactics/profile.json", profile_json), *planned, *plan.new_files)
        diffs = compute_file_diffs(all_planned, existing)
        if not dry_run:
            self._check_apply_conflicts(existing, conflicts, force, allow_existing_profile)
            files_to_write: dict[str, str | None] = {item.path: item.content for item in all_planned}
            manifest_obj = self._build_manifest(profile_json, planned, manifest, generation_mode)
            files_to_write[".tactics/manifest.json"] = serialize_manifest_json(manifest_obj)
            self._harness_store.apply_files_atomically(repo_root, files_to_write, TACTICS_WRITE_ALLOWLIST)
        return HarnessApplyResult(
            repo_root, mode, not dry_run, dry_run, diffs, conflicts, plan.profile, plan.notes,
            needs_handoff=generation_mode == "offline" and not any(item.is_customized for item in planned),
        )

    def apply_profile_offline(
        self,
        repo_root: str,
        scan: ProjectScanReport,
        profile: ProjectProfile,
        mode: str,
        dry_run: bool = False,
        force: bool = False,
        allow_existing_profile: bool = False,
        setup: OrchestrationSetup | None = None,
    ) -> HarnessApplyResult:
        """Validate effective config, check manifest & conflicts, preview diffs, and apply offline."""
        plan = self._plan_orchestration(repo_root, scan, profile, setup)
        manifest, man_err = self._load_manifest_safe(repo_root)
        if man_err and not force:
            raise ConfigValidationError(f"Invalid .tactics/manifest.json: {man_err}")
        planned = render_offline_harness(plan.profile, scan, plan.config)
        if not force:
            planned = self._preserve_customized_guides(repo_root, manifest, planned)
        return self._finalize_apply(
            repo_root, plan, planned, manifest, mode, "offline", dry_run, force, allow_existing_profile
        )

    def apply_profile_ai(
        self,
        repo_root: str,
        scan: ProjectScanReport,
        profile: ProjectProfile,
        provider_name: str,
        mode: str,
        dry_run: bool = False,
        force: bool = False,
        allow_existing_profile: bool = False,
        setup: OrchestrationSetup | None = None,
    ) -> HarnessApplyResult:
        """Pre-check conflicts, invoke approved AI CLI, validate output, and merge policy blocks."""
        plan = self._plan_orchestration(repo_root, scan, profile, setup)
        manifest, man_err = self._load_manifest_safe(repo_root)
        if man_err and not force:
            raise ConfigValidationError(f"Invalid .tactics/manifest.json: {man_err}")
        offline_planned = render_offline_harness(plan.profile, scan, plan.config)
        existing = self._read_existing_files(repo_root, offline_planned)
        pre_conflicts = self._detect_conflicts(manifest, offline_planned, existing)
        if not dry_run:
            self._check_apply_conflicts(existing, pre_conflicts, force, allow_existing_profile)
        executable, extra_args = self._resolve_approved_provider(provider_name)
        if self._ai_provider is None:
            raise ConfigValidationError("No AI harness provider adapter is configured.")
        request = build_harness_request_envelope(plan.profile, scan)
        raw_response = self._ai_provider.generate_harness(provider_name, executable, request, repo_root, extra_args)
        ai_artifacts = parse_ai_harness_response(raw_response, profile=plan.profile)
        merged = merge_ai_with_mandatory_policies(plan.profile, scan, plan.config, ai_artifacts)
        return self._finalize_apply(
            repo_root, plan, merged, manifest, mode, "ai", dry_run, force, allow_existing_profile
        )

    def init_defaults(
        self,
        working_dir: str,
        dry_run: bool = False,
        force: bool = False,
        provider: str | None = None,
        setup: OrchestrationSetup | None = None,
    ) -> HarnessApplyResult:
        root, scan = self.resolve_target_root(working_dir)
        profile = build_default_profile(scan)
        if provider:
            return self.apply_profile_ai(root, scan, profile, provider, f"defaults:ai:{provider}", dry_run, force, setup=setup)
        return self.apply_profile_offline(root, scan, profile, "defaults", dry_run, force, setup=setup)

    def init_preset(
        self,
        working_dir: str,
        preset_name: str,
        dry_run: bool = False,
        force: bool = False,
        provider: str | None = None,
        setup: OrchestrationSetup | None = None,
    ) -> HarnessApplyResult:
        clean_name = validate_preset_name(preset_name)
        preset = parse_preset(self._preset_store.load_preset_raw(clean_name), expected_name=clean_name)
        root, scan = self.resolve_target_root(working_dir)
        profile = apply_preset_to_scan(preset, scan)
        if provider:
            mode = f"preset:{clean_name}:ai:{provider}"
            return self.apply_profile_ai(root, scan, profile, provider, mode, dry_run, force, setup=setup)
        return self.apply_profile_offline(root, scan, profile, f"preset:{clean_name}", dry_run, force, setup=setup)

    def load_existing_profile(self, repo_root: str) -> ProjectProfile:
        raw, err = self._config_store.load_project_profile_raw(repo_root)
        if err:
            raise ConfigValidationError(err)
        if raw is None:
            raise ConfigValidationError(f"No .tactics/profile.json found in {repo_root}. Run 'orch init' first.")
        return parse_profile(raw)

    def load_optional_profile(self, repo_root: str) -> ProjectProfile | None:
        raw, err = self._config_store.load_project_profile_raw(repo_root)
        if err:
            raise ConfigValidationError(err)
        return parse_profile(raw) if raw is not None else None

    def regenerate_offline(
        self,
        working_dir: str,
        dry_run: bool = False,
        force: bool = False,
        provider: str | None = None,
        explicit_offline: bool = False,
        setup: OrchestrationSetup | None = None,
    ) -> HarnessApplyResult:
        root, scan = self.resolve_target_root(working_dir)
        profile = self.load_existing_profile(root)
        if provider:
            return self.apply_profile_ai(
                root, scan, profile, provider, f"regenerate:ai:{provider}", dry_run, force, True, setup
            )
        manifest, _ = self._load_manifest_safe(root)
        if manifest is not None and manifest.generation_mode == "ai" and not explicit_offline:
            raise ConfigValidationError(
                "Current harness was generated with AI. Specify '--provider <name>' or '--offline' explicitly."
            )
        return self.apply_profile_offline(root, scan, profile, "regenerate", dry_run, force, True, setup)

    def build_handoff(self, working_dir: str) -> str:
        """Return instructions for the user's own coding agent to complete the harness."""
        root, scan = self.resolve_target_root(working_dir)
        profile = self.load_existing_profile(root)
        if self._harness_store.read_project_file(root, HARNESS_PATH) is None:
            raise ConfigValidationError(
                f"No {HARNESS_PATH} found in {root}.", ("Run 'orch regenerate --offline' first.",)
            )
        return render_handoff_prompt(profile, scan)

    def _find_agent_executable(self, agent: LaunchableAgent, repo_root: str) -> str | None:
        if self._agent_launcher is None:
            return None
        config, error = self._config_store.load_providers_config()
        if error:
            raise ConfigValidationError(error)
        entry = config.providers.get(agent.name) if config else None
        if entry is not None and not entry.enabled:
            return None
        return self._agent_launcher.resolve_executable(entry.executable if entry else agent.name, repo_root)

    def list_launchable_agents(self, working_dir: str) -> tuple[LaunchableAgent, ...]:
        """Return installed agents the user has not disabled, without running them."""
        root, _ = self.resolve_target_root(working_dir)
        return tuple(agent for agent in LAUNCHABLE_AGENTS if self._find_agent_executable(agent, root))

    def open_handoff_session(self, working_dir: str, agent: LaunchableAgent) -> HandoffOutcome:
        """Open the chosen agent with the handoff task, then report what it left behind."""
        root, _ = self.resolve_target_root(working_dir)
        executable = self._find_agent_executable(agent, root)
        if self._agent_launcher is None or executable is None:
            raise ConfigValidationError(f"{agent.label} is not available.")
        command = build_launch_command(agent, executable, self.build_handoff(working_dir))
        self._agent_launcher.open_session(command, root)
        return self.inspect_handoff(working_dir)

    def inspect_handoff(self, working_dir: str) -> HandoffOutcome:
        """Classify the harness by previewing a regeneration, without writing anything."""
        preview = self.regenerate_offline(working_dir, dry_run=True, explicit_offline=True)
        if preview.manual_edits:
            return HandoffOutcome.RULES_CHANGED
        return HandoffOutcome.NOT_WRITTEN if preview.needs_handoff else HandoffOutcome.COMPLETED

    def _validate_manifest_integrity(
        self, root: str, profile_text: str | None, warnings: list[str], errors: list[str]
    ) -> tuple[bool, tuple[str, ...]]:
        manifest, man_err = self._load_manifest_safe(root)
        if man_err:
            errors.append(man_err)
            return False, ()
        if manifest is None:
            warnings.append("Missing .tactics/manifest.json; manual-edit tracking is inactive.")
            return False, ()
        if profile_text is not None and compute_sha256(profile_text) != manifest.profile_sha256:
            warnings.append(".tactics/profile.json has changed since last generation; run 'orch regenerate'.")
        current = {a.path: self._harness_store.read_project_file(root, a.path) for a in manifest.artifacts}
        if plan_legacy_removals(manifest):
            warnings.append(
                "Harness uses the earlier five-file layout; run 'orch regenerate --offline', "
                "then re-run any 'orch integrate' you use."
            )
        missing = sorted(path for path, text in current.items() if text is None)
        if missing:
            warnings.append(f"Missing generated artifact(s): {', '.join(missing)}")
        manual_edits = detect_manual_edits(manifest, current)
        if manual_edits:
            warnings.append(f"Rules managed by orch were edited by hand in: {', '.join(manual_edits)}")
        return True, manual_edits

    def validate_project(self, working_dir: str) -> ValidationResult:
        """Validate profile.json, orchestrator.toml, cross-file consistency, and manifest integrity."""
        root, scan = self.resolve_target_root(working_dir)
        errors, warnings = [], []
        profile_valid, normalized_profile = False, None
        profile_raw, prof_err = self._config_store.load_project_profile_raw(root)
        if prof_err:
            errors.append(prof_err)
        elif profile_raw is None:
            errors.append(f"Missing .tactics/profile.json in {root}.")
        else:
            try:
                normalized_profile = profile_to_dict(parse_profile(profile_raw))
                profile_valid = True
            except ConfigValidationError as exc:
                errors.append(exc.message)
        orch_cfg, orch_err = self._config_store.load_orchestrator_config(root)
        if orch_err:
            errors.append(orch_err)
        eff = resolve_effective_config(scan, None, None, orch_cfg, profile_raw=normalized_profile)
        warnings.extend(eff.warnings)
        errors.extend(eff.errors)
        prof_text = self._harness_store.read_project_file(root, ".tactics/profile.json") if profile_valid else None
        manifest_valid, manual_edits = self._validate_manifest_integrity(root, prof_text, warnings, errors)
        return ValidationResult(
            root, len(errors) == 0, profile_valid, manifest_valid, manual_edits, tuple(warnings), tuple(errors)
        )

    def preset_save(self, working_dir: str, name: str, force: bool = False, dry_run: bool = False) -> tuple[str | None, Preset]:
        root, _ = self.resolve_target_root(working_dir)
        preset = extract_preset_from_profile(self.load_existing_profile(root), name)
        if dry_run:
            return None, preset
        saved = self._preset_store.save_preset_json(preset.name, serialize_preset_json(preset), overwrite=force)
        return saved, preset

    def preset_list(self) -> tuple[str, ...]:
        return self._preset_store.list_presets()

    def preset_show(self, name: str) -> Preset:
        clean = validate_preset_name(name)
        return parse_preset(self._preset_store.load_preset_raw(clean), expected_name=clean)

    def preset_export(
        self, name: str, output_path: str | None = None, force: bool = False, dry_run: bool = False
    ) -> tuple[Preset, str, str | None]:
        preset = self.preset_show(name)
        content = serialize_preset_json(preset)
        if dry_run or not output_path:
            return preset, content, None
        return preset, content, self._preset_store.write_external_file(output_path, content, overwrite=force)

    def preset_import(
        self, source_path: str, name: str | None = None, force: bool = False, dry_run: bool = False
    ) -> tuple[str | None, Preset]:
        preset = parse_preset(self._preset_store.read_external_json(source_path), expected_name=name)
        target_name = validate_preset_name(name) if name else preset.name
        if target_name != preset.name:
            preset = Preset(preset.schema_version, target_name, preset.sections)
        if dry_run:
            return None, preset
        saved = self._preset_store.save_preset_json(preset.name, serialize_preset_json(preset), overwrite=force)
        return saved, preset

    def load_interview_draft(self, repo_root: str) -> dict[str, object] | None:
        return self._draft_store.load_draft(repo_root)

    def save_interview_draft(self, repo_root: str, draft: dict[str, object]) -> str:
        return self._draft_store.save_draft(repo_root, draft)

    def clear_interview_draft(self, repo_root: str) -> None:
        self._draft_store.clear_draft(repo_root)
