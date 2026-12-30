"""Milestone 4 Tactical Multi-Agent Orchestration use cases (SPEC §17)."""

from __future__ import annotations

from dataclasses import replace

from ai_tactics.application.observability_use_cases import ObservabilityUseCases
from ai_tactics.application.orchestration_ports import (
    AgentRunnerPort,
    CheckRunnerPort,
    IdGeneratorPort,
    RoleSessionRequest,
    RunStorePort,
    WorkspacePort,
)
from ai_tactics.application.ports import ClockPort, ConfigStorePort, ProjectScannerPort
from ai_tactics.domain.errors import ConfigValidationError, ExecutionError, ExitCode, TacticsError
from ai_tactics.domain.orchestration import (
    RUN_STATE_SCHEMA_VERSION,
    FailureKind,
    ReviewResult,
    RoleAssignment,
    RunState,
    RunStatus,
    parse_plan_json,
    parse_review_json,
)
from ai_tactics.domain.project_config import OrchestratorConfig
from ai_tactics.domain.providers import ProvidersConfig
from ai_tactics.domain.roster import RosterConfig
from ai_tactics.domain.tactics_policy import (
    ToolCapability,
    assign_roles,
    evaluate_review_decision,
    should_escalate_to_debugger,
    summarize_review_feedback,
    validate_approval_gate,
    validate_changed_paths,
)


class OrchestrationUseCases:
    """Deterministic Python state machine for `run`, `status`, `show`, `resume`, `review`, `approve`, `reject`, `clean`."""

    def __init__(
        self,
        scanner: ProjectScannerPort,
        config_store: ConfigStorePort,
        workspace: WorkspacePort,
        check_runner: CheckRunnerPort,
        agent_runner: AgentRunnerPort,
        run_store: RunStorePort,
        clock: ClockPort,
        id_gen: IdGeneratorPort,
        observability: ObservabilityUseCases | None = None,
    ) -> None:
        self._scanner = scanner
        self._config_store = config_store
        self._workspace = workspace
        self._check_runner = check_runner
        self._agent_runner = agent_runner
        self._run_store = run_store
        self._clock = clock
        self._id_gen = id_gen
        self._observability = observability

    def _record_terminal_history(self, state: RunState) -> None:
        if self._observability is not None:
            try:
                self._observability.record_run_completion(state)
            except (TacticsError, OSError):
                # History persistence is best-effort and must never fail an already-committed approval.
                return

    def _resolve_repo_configs(
        self, working_dir: str
    ) -> tuple[str, OrchestratorConfig, RosterConfig, ProvidersConfig | None]:
        scan = self._scanner.scan_directory(working_dir)
        if scan.vcs.git_error:
            raise ConfigValidationError(f"Git probe failed: {scan.vcs.git_error}")
        if not scan.vcs.is_git_repo or not scan.vcs.repo_root:
            raise ConfigValidationError("Tactical orchestration requires a Git repository.")
        orch, o_err = self._config_store.load_orchestrator_config(scan.vcs.repo_root)
        if o_err or orch is None:
            raise ConfigValidationError(o_err or "Missing orchestrator.toml in repository root.")
        roster, r_err = self._config_store.load_roster_config()
        if r_err or roster is None:
            raise ConfigValidationError(r_err or "Missing ~/.config/orch/roster.toml. Run 'orch roster init'.")
        prov_cfg, p_err = self._config_store.load_providers_config()
        if p_err:
            raise ConfigValidationError(p_err)
        return scan.vcs.repo_root, orch, roster, prov_cfg

    def _resolve_executable(self, tool: str, prov_cfg: ProvidersConfig | None) -> str:
        if prov_cfg and tool in prov_cfg.providers:
            entry = prov_cfg.providers[tool]
            if not entry.enabled:
                raise ConfigValidationError(f"Provider '{tool}' is disabled in providers.toml.")
            return entry.executable
        return tool

    def _collect_capabilities(
        self, roster: RosterConfig, prov_cfg: ProvidersConfig | None
    ) -> dict[tuple[str, str], ToolCapability]:
        caps: dict[tuple[str, str], ToolCapability] = {}
        for prof in roster.profiles.values():
            exe = self._resolve_executable(prof.tool, prov_cfg)
            caps[(prof.tool, prof.binding)] = self._agent_runner.get_tool_capabilities(prof.tool, prof.binding, exe)
        return caps

    def _reserve_quota(self, state: RunState, assignment: RoleAssignment, roster: RosterConfig) -> RunState:
        used = state.quota_usage.get(assignment.quota, 0)
        limit = roster.quotas[assignment.quota].max_calls_per_run
        if used >= limit:
            paused = replace(
                state,
                status=RunStatus.PAUSED,
                pause_reason=f"Quota group '{assignment.quota}' exhausted ({used}/{limit}).",
                quota_exhaustion_events=state.quota_exhaustion_events + 1,
                updated_at=self._clock.now_utc_iso(),
            )
            self._run_store.save_run_state_atomically(paused)
            raise TacticsError("PROVIDER_QUOTA_EXHAUSTED", paused.pause_reason or "Quota exhausted.", ExitCode.PAUSED)
        new_usage = dict(state.quota_usage)
        new_usage[assignment.quota] = used + 1
        invoked = tuple(sorted(set(state.invoked_providers) | {assignment.tool}))
        updated = replace(state, quota_usage=new_usage, invoked_providers=invoked, updated_at=self._clock.now_utc_iso())
        self._run_store.save_run_state_atomically(updated)
        return updated

    def _run_planner(
        self, state: RunState, orch: OrchestratorConfig, roster: RosterConfig, prov_cfg: ProvidersConfig | None
    ) -> RunState:
        assignment = state.assignments["planner"]
        exe = self._resolve_executable(assignment.tool, prov_cfg)
        for attempt in range(2):
            state = self._reserve_quota(state, assignment, roster)
            sid = self._id_gen.new_session_id()
            with self._workspace.export_clean_copy(state.repo_root, state.base_commit, read_only=True) as ro_dir:
                req = RoleSessionRequest(
                    state.run_id, "planner", sid, assignment, exe, ro_dir, True,
                    {"role": "planner", "task": state.task, "base_commit": state.base_commit},
                    float(orch.agent_timeout_seconds),
                )
                resp = self._agent_runner.invoke_role(req)
            if not resp.ok:
                return self._pause_state(state, f"Planner failed ({resp.failure_kind}): {resp.error}")
            try:
                plan = parse_plan_json(resp.output)
                self._run_store.save_artifact(state.repo_root, state.run_id, "plan.json", resp.output)
                if plan.questions:
                    return replace(
                        state, plan=plan, status=RunStatus.PAUSED, phase="planning",
                        pause_reason=f"Planner has open question(s): {'; '.join(plan.questions)}",
                        updated_at=self._clock.now_utc_iso(),
                    )
                return replace(state, plan=plan, phase="implementing", updated_at=self._clock.now_utc_iso())
            except ExecutionError as exc:
                if attempt == 1:
                    return self._pause_state(state, f"Planner output malformed after retry: {exc.message}")
        return state

    def _pause_state(self, state: RunState, reason: str) -> RunState:
        paused = replace(state, status=RunStatus.PAUSED, pause_reason=reason, updated_at=self._clock.now_utc_iso())
        self._run_store.save_run_state_atomically(paused)
        return paused

    def _validate_candidate(
        self, state: RunState, orch: OrchestratorConfig, snap_tree: str, changes: tuple[object, ...]
    ) -> tuple[RunState, str | None, bool]:
        violations = validate_changed_paths(changes, orch)  # type: ignore[arg-type]
        state = replace(
            state,
            attempt=state.attempt + 1,
            input_version=state.input_version + 1,
            candidate_tree=snap_tree,
            verified_tree=None,
            reviewed_tree=None,
            reviews={},
            checks=(),
            phase="validating",
            updated_at=self._clock.now_utc_iso(),
        )
        if violations:
            self._run_store.save_run_state_atomically(state)
            return state, "Scope violations:\n" + "\n".join(violations), False
        with self._workspace.export_clean_copy(state.repo_root, snap_tree, read_only=False) as check_dir:
            checks = self._check_runner.run_checks(check_dir, orch.setup_commands, orch.check_commands, float(orch.checks_timeout_seconds))
        passed = bool(checks) and all(c.passed for c in checks)
        fcp = passed if state.first_check_passed is None else state.first_check_passed
        state = replace(
            state, checks=checks, verified_tree=snap_tree if passed else None,
            first_check_passed=fcp,
            phase="reviewing" if passed else "validating", updated_at=self._clock.now_utc_iso(),
        )
        self._run_store.save_run_state_atomically(state)
        return state, None, passed

    def _run_writer_and_checks(
        self,
        state: RunState,
        orch: OrchestratorConfig,
        roster: RosterConfig,
        prov_cfg: ProvidersConfig | None,
        feedback: str,
        role_id: str,
    ) -> tuple[RunState, str, bool]:
        assignment = state.assignments[role_id]
        exe = self._resolve_executable(assignment.tool, prov_cfg)
        state = self._reserve_quota(state, assignment, roster)
        sid = self._id_gen.new_session_id()
        plan_dict = {"steps": list(state.plan.steps), "criteria": [c.expected for c in state.plan.criteria]} if state.plan else {}
        req = RoleSessionRequest(
            state.run_id, role_id, sid, assignment, exe, state.worktree_path, False,
            {"role": role_id, "task": state.task, "plan": plan_dict, "feedback": feedback, "attempt": state.attempt + 1},
            float(orch.agent_timeout_seconds),
        )
        resp = self._agent_runner.invoke_role(req)
        if not resp.ok:
            return self._pause_state(state, f"{role_id} failed ({resp.failure_kind}): {resp.error}"), "", False
        snap = self._workspace.freeze_candidate_tree(state.worktree_path, state.base_commit)
        state, scope_err, passed = self._validate_candidate(state, orch, snap.tree_sha, snap.changes)
        return state, (scope_err or snap.diff_text), passed

    def _build_review_payload(
        self, state: RunState, slot_id: str, focus: str, verified_tree: str, diff_text: str
    ) -> dict[str, object]:
        # Strict isolation: ZERO planner rationale, ZERO implementer notes, ZERO other reviewers' findings.
        criteria = [{"id": c.criterion_id, "expected": c.expected, "check": c.check} for c in (state.plan.criteria if state.plan else ())]
        checks = [{"command": list(c.command), "passed": c.passed} for c in state.checks]
        return {
            "role": "reviewer", "slot_id": slot_id, "focus": focus, "task": state.task,
            "base_commit": state.base_commit, "candidate_tree": verified_tree,
            "criteria": criteria, "checks": checks, "diff": diff_text,
        }

    def _invoke_single_reviewer(
        self,
        state: RunState,
        slot_id: str,
        focus: str,
        diff_text: str,
        orch: OrchestratorConfig,
        roster: RosterConfig,
        prov_cfg: ProvidersConfig | None,
    ) -> tuple[RunState, ReviewResult]:
        assignment = state.assignments[slot_id]
        exe = self._resolve_executable(assignment.tool, prov_cfg)
        verified_tree = state.verified_tree or ""
        payload = self._build_review_payload(state, slot_id, focus, verified_tree, diff_text)
        for attempt in range(2):
            state = self._reserve_quota(state, assignment, roster)
            sid = self._id_gen.new_session_id()
            with self._workspace.export_clean_copy(state.repo_root, verified_tree, read_only=True) as ro_dir:
                req = RoleSessionRequest(
                    state.run_id, slot_id, sid, assignment, exe, ro_dir, True, payload, float(orch.agent_timeout_seconds)
                )
                resp = self._agent_runner.invoke_role(req)
            if not resp.ok:
                return state, ReviewResult(slot_id, sid, assignment.profile_name, resp.model_reported, resp.verified_isolation, verified_tree, state.input_version, (), False, resp.error)
            try:
                findings = parse_review_json(resp.output, slot_id)
                self._run_store.save_artifact(state.repo_root, state.run_id, f"reviews/{slot_id}.json", resp.output)
                return state, ReviewResult(slot_id, sid, assignment.profile_name, resp.model_reported, resp.verified_isolation, verified_tree, state.input_version, findings, True)
            except ExecutionError as exc:
                if attempt == 1:
                    return state, ReviewResult(slot_id, sid, assignment.profile_name, resp.model_reported, resp.verified_isolation, verified_tree, state.input_version, (), False, exc.message)
        return state, ReviewResult(slot_id, "", assignment.profile_name, "unverified", False, verified_tree, state.input_version, (), False, "review failed")

    def _run_missing_reviews(
        self,
        state: RunState,
        diff_text: str,
        orch: OrchestratorConfig,
        roster: RosterConfig,
        prov_cfg: ProvidersConfig | None,
    ) -> RunState:
        reviews = dict(state.reviews)
        for slot in orch.review_slots:
            existing = reviews.get(slot.slot_id)
            if existing is not None and existing.valid and existing.verified_isolation and existing.candidate_tree == state.verified_tree:
                continue
            state, result = self._invoke_single_reviewer(state, slot.slot_id, slot.focus, diff_text, orch, roster, prov_cfg)
            reviews[slot.slot_id] = result
            accumulated = state.recorded_findings + (result.findings if result.valid else ())
            state = replace(state, reviews=dict(reviews), recorded_findings=accumulated, updated_at=self._clock.now_utc_iso())
            self._run_store.save_run_state_atomically(state)
        all_valid = all(
            (r := reviews.get(s.slot_id)) is not None and r.valid and r.verified_isolation
            for s in orch.review_slots
        )
        return replace(state, reviews=reviews, reviewed_tree=state.verified_tree if all_valid else None, updated_at=self._clock.now_utc_iso())

    def _handle_check_failure(
        self, state: RunState, orch: OrchestratorConfig, detail_or_diff: str
    ) -> tuple[RunState, str, str, bool]:
        failed_chk = next((c for c in state.checks if not c.passed), None)
        f_kind = FailureKind.CHECK_FAILED if failed_chk else FailureKind.SCOPE_VIOLATION
        f_key = f"{' '.join(failed_chk.command)}::{failed_chk.failed_test_id}" if (failed_chk and failed_chk.failed_test_id) else None
        escalate, consec = should_escalate_to_debugger(
            orch, "debugger" in state.assignments, f_kind, f_key,
            state.last_failure_key, state.consecutive_failures, state.fix_cycles_used, state.debugger_calls_used,
        )
        if state.fix_cycles_used >= orch.max_fix_cycles:
            failed = replace(state, status=RunStatus.FAILED, pause_reason="Checks failed and fix budget exhausted.", updated_at=self._clock.now_utc_iso())
            self._run_store.save_run_state_atomically(failed)
            self._record_terminal_history(failed)
            return failed, "", "", True
        next_role = "debugger" if escalate else "implementer"
        next_state = replace(
            state,
            fix_cycles_used=state.fix_cycles_used + 1,
            debugger_calls_used=state.debugger_calls_used + (1 if escalate else 0),
            last_failure_key=f_key,
            consecutive_failures=consec,
        )
        fb = (failed_chk.output_tail if failed_chk else detail_or_diff) or "Fix failing checks."
        return next_state, next_role, fb, False

    def _execute_cycles(
        self,
        state: RunState,
        orch: OrchestratorConfig,
        roster: RosterConfig,
        prov_cfg: ProvidersConfig | None,
        initial_feedback: str = "",
    ) -> RunState:
        feedback, role_id = initial_feedback, "implementer"
        while True:
            state, detail_or_diff, passed = self._run_writer_and_checks(state, orch, roster, prov_cfg, feedback, role_id)
            if state.status == RunStatus.PAUSED:
                return state
            if not passed:
                state, role_id, feedback, terminal = self._handle_check_failure(state, orch, detail_or_diff)
                if terminal:
                    return state
                continue
            state = self._run_missing_reviews(state, detail_or_diff, orch, roster, prov_cfg)
            decision = evaluate_review_decision(orch, state.reviews, state.fix_cycles_used, state.candidate_tree == state.verified_tree, True)
            if decision.action in ("awaiting_approval", "blocked_exceptions"):
                reason = None if decision.action == "awaiting_approval" else decision.reason
                done = replace(state, status=RunStatus.AWAITING_APPROVAL, phase="awaiting_approval", pause_reason=reason, updated_at=self._clock.now_utc_iso())
                self._run_store.save_run_state_atomically(done)
                return done
            if decision.action == "fix":
                feedback, role_id = summarize_review_feedback(state.reviews), "implementer"
                state = replace(state, fix_cycles_used=state.fix_cycles_used + 1, last_failure_key=None, consecutive_failures=0)
                continue
            return self._pause_state(state, decision.reason)

    def run_task(self, working_dir: str, task: str, from_head: bool = False) -> RunState:
        """Start a new tactical orchestration run: prepare -> plan -> implement -> validate -> review."""
        if not task or not task.strip():
            raise ConfigValidationError("Task description must be non-empty.")
        repo_root, orch, roster, prov_cfg = self._resolve_repo_configs(working_dir)
        if not from_head and not self._workspace.is_working_tree_clean(repo_root):
            raise ConfigValidationError("Working tree has uncommitted changes. Commit/stash or pass '--from-head'.")
        caps = self._collect_capabilities(roster, prov_cfg)
        assignments, div_warnings = assign_roles(orch, roster, caps)
        run_id = self._id_gen.new_run_id()
        base_commit = self._workspace.get_head_commit(repo_root)
        branch_name = f"orch/{run_id}"
        n_slots = len(orch.review_slots)
        formation = "double_center_back" if n_slots == 2 else ("single_reviewer" if n_slots == 1 else ("checks_only" if n_slots == 0 else f"multi_reviewer_{n_slots}"))
        with self._run_store.acquire_run_lock(repo_root, run_id):
            wt_path = self._workspace.create_worktree(repo_root, run_id, base_commit, branch_name)
            now = self._clock.now_utc_iso()
            state = RunState(
                RUN_STATE_SCHEMA_VERSION, run_id, repo_root, base_commit, branch_name, wt_path,
                task.strip(), RunStatus.RUNNING, "planning", 0, 0, 0, 1,
                None, None, None, None, None, assignments, div_warnings, {}, None, (), {}, None, 0, {}, None, None, now, now,
                configured_formation=formation,
            )
            self._run_store.save_run_state_atomically(state)
            state = self._run_planner(state, orch, roster, prov_cfg)
            if state.status == RunStatus.PAUSED:
                return state
            return self._execute_cycles(state, orch, roster, prov_cfg)

    def list_runs(self, working_dir: str) -> tuple[RunState, ...]:
        scan = self._scanner.scan_directory(working_dir)
        if not scan.vcs.is_git_repo or not scan.vcs.repo_root:
            raise ConfigValidationError("Run status requires a Git repository.")
        return self._run_store.list_run_states(scan.vcs.repo_root)

    def show_run(self, working_dir: str, run_id: str) -> RunState:
        scan = self._scanner.scan_directory(working_dir)
        if not scan.vcs.is_git_repo or not scan.vcs.repo_root:
            raise ConfigValidationError("Run inspection requires a Git repository.")
        return self._run_store.load_run_state(scan.vcs.repo_root, run_id)

    def review_run(self, working_dir: str, run_id: str) -> RunState:
        """Re-run only missing/invalid review slots on an unchanged verified tree."""
        repo_root, orch, roster, prov_cfg = self._resolve_repo_configs(working_dir)
        with self._run_store.acquire_run_lock(repo_root, run_id):
            state = self._run_store.load_run_state(repo_root, run_id)
            if state.status in (RunStatus.COMMITTED, RunStatus.REJECTED, RunStatus.FAILED):
                raise ConfigValidationError(f"Run '{run_id}' is in terminal status '{state.status.value}' and cannot be re-reviewed.")
            if not state.verified_tree:
                raise ConfigValidationError("Run has no verified tree to review.")
            snap = self._workspace.freeze_candidate_tree(state.worktree_path, state.base_commit)
            if snap.tree_sha != state.verified_tree:
                return self._pause_state(state, "Candidate tree changed since verification; full re-validation required.")
            state = self._run_missing_reviews(state, snap.diff_text, orch, roster, prov_cfg)
            decision = evaluate_review_decision(orch, state.reviews, state.fix_cycles_used, True, True)
            if decision.action in ("awaiting_approval", "blocked_exceptions"):
                done = replace(state, status=RunStatus.AWAITING_APPROVAL, phase="awaiting_approval", pause_reason=None if decision.action == "awaiting_approval" else decision.reason, updated_at=self._clock.now_utc_iso())
                self._run_store.save_run_state_atomically(done)
                return done
            return self._pause_state(state, decision.reason)

    def resume_run(self, working_dir: str, run_id: str, message: str | None = None) -> RunState:
        """Resume a paused run from its persisted phase without resetting quotas."""
        repo_root, orch, roster, prov_cfg = self._resolve_repo_configs(working_dir)
        with self._run_store.acquire_run_lock(repo_root, run_id):
            state = self._run_store.load_run_state(repo_root, run_id)
            if state.status in (RunStatus.COMMITTED, RunStatus.REJECTED, RunStatus.FAILED):
                raise ConfigValidationError(f"Run '{run_id}' is in terminal status '{state.status.value}'.")
            if state.status == RunStatus.AWAITING_APPROVAL:
                if not message:
                    raise ConfigValidationError("Provide '-m \"instructions\"' to request a follow-up fix.")
                if state.fix_cycles_used >= orch.max_fix_cycles:
                    raise ConfigValidationError("No remaining fix cycles in this run; start a new run.")
                state = replace(state, status=RunStatus.RUNNING, fix_cycles_used=state.fix_cycles_used + 1, updated_at=self._clock.now_utc_iso())
                return self._execute_cycles(state, orch, roster, prov_cfg, initial_feedback=message)
            if state.phase == "reviewing" and state.verified_tree and not message:
                snap = self._workspace.freeze_candidate_tree(state.worktree_path, state.base_commit)
                if snap.tree_sha != state.verified_tree:
                    return self._pause_state(state, "Candidate tree changed since verification.")
                state = self._run_missing_reviews(replace(state, status=RunStatus.RUNNING, pause_reason=None), snap.diff_text, orch, roster, prov_cfg)
                decision = evaluate_review_decision(orch, state.reviews, state.fix_cycles_used, True, True)
                if decision.action in ("awaiting_approval", "blocked_exceptions"):
                    done = replace(state, status=RunStatus.AWAITING_APPROVAL, phase="awaiting_approval", pause_reason=None if decision.action == "awaiting_approval" else decision.reason, updated_at=self._clock.now_utc_iso())
                    self._run_store.save_run_state_atomically(done)
                    return done
                return self._pause_state(state, decision.reason)
            if state.phase == "planning":
                extra = f"\nHuman clarification: {message}" if message else ""
                state = replace(state, task=state.task + extra, status=RunStatus.RUNNING, pause_reason=None)
                state = self._run_planner(state, orch, roster, prov_cfg)
                return state if state.status == RunStatus.PAUSED else self._execute_cycles(state, orch, roster, prov_cfg)
            return self._execute_cycles(replace(state, status=RunStatus.RUNNING, pause_reason=None), orch, roster, prov_cfg, initial_feedback=message or "")

    def _reconcile_pending_commit(self, state: RunState, cur_ref: str | None) -> RunState | None:
        if cur_ref and state.commit_sha and cur_ref == state.commit_sha:
            was_committed = state.status == RunStatus.COMMITTED
            committed = replace(state, status=RunStatus.COMMITTED, phase="committed", pending_commit_sha=None, updated_at=self._clock.now_utc_iso())
            self._run_store.save_run_state_atomically(committed)
            if not was_committed:
                self._record_terminal_history(committed)
            return committed
        if cur_ref and state.pending_commit_sha and cur_ref == state.pending_commit_sha:
            info = self._workspace.get_commit_parent_and_tree(state.repo_root, cur_ref)
            if info == (state.base_commit, state.verified_tree):
                committed = replace(state, status=RunStatus.COMMITTED, phase="committed", commit_sha=cur_ref, pending_commit_sha=None, updated_at=self._clock.now_utc_iso())
                self._run_store.save_run_state_atomically(committed)
                self._record_terminal_history(committed)
                return committed
        return None

    def approve_run(
        self, working_dir: str, run_id: str, message: str, accepted_findings: dict[str, str] | None = None
    ) -> RunState:
        """Verify snapshot, checks, reviews, and ref, then 2-phase commit verified tree to orch/<id>."""
        if not message or not message.strip():
            raise ConfigValidationError("Approval requires a non-empty '-m \"reason\"' message.")
        repo_root, orch, _, _ = self._resolve_repo_configs(working_dir)
        with self._run_store.acquire_run_lock(repo_root, run_id):
            state = self._run_store.load_run_state(repo_root, run_id)
            cur_ref = self._workspace.get_branch_ref(repo_root, state.branch_name)
            recovered = self._reconcile_pending_commit(state, cur_ref)
            if recovered is not None:
                return recovered
            snap = self._workspace.freeze_candidate_tree(state.worktree_path, state.base_commit)
            if snap.tree_sha != state.candidate_tree:
                raise TacticsError("SNAPSHOT_MISMATCH", "Worktree changed after verification; re-run checks and reviews.", ExitCode.EXECUTION_FAILURE)
            merged_accepted = {**state.accepted_findings, **(accepted_findings or {})}
            validate_approval_gate(state, orch, merged_accepted, cur_ref)
            # 2-phase commit: persist pending_commit_sha BEFORE update-ref for crash recovery.
            commit_sha = self._workspace.create_commit_object(repo_root, state.base_commit, state.verified_tree or "", message.strip())
            pending = replace(state, pending_commit_sha=commit_sha, accepted_findings=merged_accepted, updated_at=self._clock.now_utc_iso())
            self._run_store.save_run_state_atomically(pending)
            self._workspace.update_branch_ref(repo_root, state.branch_name, commit_sha, state.base_commit)
            committed = replace(
                pending, status=RunStatus.COMMITTED, phase="committed", commit_sha=commit_sha,
                pending_commit_sha=None, pause_reason=None, updated_at=self._clock.now_utc_iso(),
            )
            self._run_store.save_run_state_atomically(committed)
            self._record_terminal_history(committed)
            return committed

    def reject_run(self, working_dir: str, run_id: str, message: str) -> RunState:
        """Mark non-terminal run rejected while preserving the worktree for inspection."""
        repo_root, _, _, _ = self._resolve_repo_configs(working_dir)
        with self._run_store.acquire_run_lock(repo_root, run_id):
            state = self._run_store.load_run_state(repo_root, run_id)
            if state.status in (RunStatus.COMMITTED, RunStatus.REJECTED, RunStatus.FAILED):
                raise ConfigValidationError(f"Run '{run_id}' is already in terminal status '{state.status.value}'.")
            rejected = replace(state, status=RunStatus.REJECTED, phase="rejected", rejection_reason=message.strip(), updated_at=self._clock.now_utc_iso())
            self._run_store.save_run_state_atomically(rejected)
            self._record_terminal_history(rejected)
            return rejected

    def clean_run(self, working_dir: str, run_id: str, force: bool = False) -> RunState:
        """Remove worktree for a finished run, refusing uncommitted changes without --force."""
        repo_root, _, _, _ = self._resolve_repo_configs(working_dir)
        with self._run_store.acquire_run_lock(repo_root, run_id):
            state = self._run_store.load_run_state(repo_root, run_id)
            if not force and state.status not in (RunStatus.COMMITTED, RunStatus.REJECTED, RunStatus.FAILED):
                raise ConfigValidationError(f"Run '{run_id}' is active ({state.status.value}); pass --force to clean.")
            if not force and state.status != RunStatus.COMMITTED and not self._workspace.is_working_tree_clean(state.worktree_path):
                raise TacticsError("UNCOMMITTED_WORKTREE_CHANGES", "Worktree has uncommitted changes; pass --force to discard.", ExitCode.APPROVAL_REQUIRED)
            self._workspace.remove_worktree(repo_root, state.worktree_path)
            return state
