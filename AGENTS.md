# AGENTS.md — AI Tactics

Repository instructions for coding agents and contributors developing **AI Tactics** (`orch`). Apply throughout this repository.
Keep this file separate from the harnesses and skills AI Tactics generates for user projects.

## 1. Start here

- Read the user's task, this file, and `SPEC.md` in full. `SPEC.md` is the canonical product and architecture contract; this guide defines engineering rules, architecture boundaries, development workflow, and verification obligations.
- Inspect `git status --short`, relevant source, tests, and `Makefile`. Preserve unrelated work. Distinguish target behavior in `SPEC.md` from shipped behavior in every report; never claim undocumented or unimplemented features exist.
- For scoped tasks, change only what the task requires. For full implementation work, follow Section 8 (Implementation Priorities) milestone by milestone.
- Write code, comments, CLI output, tests, and public documentation in English. Exception: interactive setup screens also ship Korean wording in `cli/interview_text.py`; keep both languages complete. Answer the user in their language.
- Do not publish, push, merge, deploy, select a license, modify personal agent settings, or incur live model charges without explicit authorization. Use temporary `HOME`, `XDG_*`, and `PREFIX` directories for development and tests.

### Critical distinction: internal rules vs. user-generated rules

Strictly separate:
1. **Engineering rules for developing AI Tactics itself** (defined in this file — e.g., hard 40-line function limit, Clean Architecture under `src/ai_tactics/`, standard-library-first runtime).
2. **Configurable engineering rules generated for users** (configured via `orch init`, `orch interview`, and presets as defined in `SPEC.md`).

Never impose this repository's internal coding standards (such as the 40-line function limit or Clean Architecture) as mandatory rules on user projects. Users must remain free to choose their own limits, architectures, and review formations.

## 2. Clean code rules

### Hard limit of 40 physical lines per Python function

**40 passes. 41 fails. No exceptions for tests, entry points, generated Python committed to this project, adapters, decorators, methods, constructors, nested functions, or async functions.**

- Count from the first decorator line, or the `def` / `async def` line when undecorated, through the last body statement's final line, inclusive. Count multiline signatures, decorators, docstrings, blank lines, comments, and nested definitions within that span. Count nested functions independently too.
- Use Python `ast` and `tokenize`. For every `FunctionDef` and `AsyncFunctionDef`, locate the earliest decorator's actual `@` token at the definition's indentation (including multiline decorators); otherwise use `node.lineno`. Compute `node.end_lineno - start_line + 1`. Trailing standalone comments after the last statement are outside the measured span.
- Aim for 10–25 lines. Extract helpers around one decision, transformation, or side effect. No semicolon-packed statements, one-line control suites, opaque comprehensions, giant lambdas, or moving logic into module scope to defeat the limit.
- Implement and maintain `scripts/check_quality.py` using only the standard library. Run it from both `make check` and `make test` via a shared `quality` prerequisite. Scan all tracked and new non-ignored project Python files (including `scripts/`, `tests/`, and root-level files), supporting source archives without Git metadata. Exclude only virtual environments, caches, and build output.
- Fail on syntax errors, unreadable files, and every violation. Report path, start line, qualified name, measured size, and limit across the entire tree. No inline suppressions or per-file exemptions.
- Test boundaries at 39, 40, and 41 lines, stacked/multiline decorators, async methods, nested functions, internal comments, and blank lines using temporary fixture strings. Never claim automated enforcement before running the checker.

### Names must explain intent

Use `snake_case` for functions/variables, `PascalCase` for types, and `UPPER_SNAKE_CASE` for constants. Use a domain verb and specific object; make side effects visible at the call site.

| Avoid | Prefer | Contract |
|---|---|---|
| `process(data)` | `parse_harness_response(payload)` | Converts raw input into domain values |
| `check(repo)` | `find_protected_path_changes(changes, policy)` | Returns policy violations |
| `handle_error(err)` | `classify_provider_failure(result)` | Returns a typed failure category |
| `run_agent()` | `start_reviewer_session(request)` | Starts an external process |
| `update(state)` | `save_run_state_atomically(state)` | Writes durable state |
| `valid(tree)` | `matches_verified_tree(candidate, verified)` | Returns a boolean |

- Prefix predicates with `is_`, `has_`, `can_`, `should_`, or a clear question. Reserve `load` for reads, `save` for writes, `parse` for conversion, and `validate` for enforcing contracts.
- Avoid catch-all modules (`utils.py`, `helpers.py`, `common.py`) and vague names (`data`, `tmp`, `obj`, `manager`) when a domain term fits.

### Function design

- Follow PEP 8 with explicit type annotations for all parameters and return values. Prefer immutable dataclasses and enums for finite states.
- Keep one responsibility and one abstraction level per function. Prefer early returns. Aim for at most 5 parameters and 5 simultaneously live local variables.
- Separate queries from commands. Avoid mutable defaults, hidden global state, boolean mode switches, duplicated business rules, and speculative abstraction.
- Write minimal, meaningful comments explaining non-obvious invariants, tradeoffs, or failure semantics. Avoid narration and decorative banners.
- Catch specific exceptions at boundaries and preserve causes with `raise ... from ...`. Never silently swallow cancellation, infrastructure errors, or failed checks.

## 3. Clean Architecture

Source dependencies point strictly inward. The application layer defines narrow `typing.Protocol` ports; outer adapters implement them; `bootstrap.py` wires concrete implementations in one composition root.

| Location under `src/ai_tactics/` | Responsibilities | Allowed project imports |
|---|---|---|
| `domain/` | Interview definitions, profile schema & validation, effective configuration resolution, provider selection rules, prompt construction, AI response parsing rules, deterministic harness policy rendering, artifact validation rules, preset portability rules, tactical orchestration policies (roles, budgets, findings, failure kinds, transitions, approval) | `domain` only |
| `application/` | Use cases and ports for project scanning, interview sessions, profile validation, harness generation, artifact application, preset management, agent integration, tactical orchestration (`run`, `resume`, `review`, `approve`, `reject`, `clean`), and observability | `application`, `domain` |
| `adapters/` | Read-only project scanner, Git & worktrees, filesystem & atomic rollback writes, manifest/profile/TOML/JSON persistence, offline templates, AI CLI adapters, process-group supervision, locks, check execution, agent file integrators | `adapters`, `application`, `domain` |
| `cli/` | Argument parsing, interactive terminal interview UI, diff/text/`--json` rendering, exit code mapping | `cli`, `application`, `domain` |
| `bootstrap.py` | Load configuration, construct adapters, inject dependencies | All layers |
| `__main__.py` | Invoke composition root and return exit code | `bootstrap` only |

- **Pure domain:** `domain/` must perform zero filesystem, subprocess, network, environment, clock, terminal, or provider I/O. Pass detected facts and timestamps into pure functions.
- **No layer leaks:** `application/` must not depend on `argparse`, Git CLI commands, TOML/JSON file layout, `subprocess`, or provider wire formats. CLI handlers must invoke use cases directly—never shell out to another `orch` command.
- **Enforced boundaries:** Maintain standard-library architecture tests under `tests/` verifying no forbidden imports, no relative-import escapes, no inner re-export leaks, and no cycles (including deliberately invalid fixtures). Run them in `make check`.
- Keep modules cohesive without inventing unnecessary layers.

## 4. Runtime, installation, and engineering constraints

- **Runtime:** Python 3.11+, standard library first, zero mandatory third-party runtime dependencies. Target Linux and WSL2 first; keep macOS compatibility where practical.
- **Makefile:** Support `make`, `make help`, `make install`, `make uninstall`, `make clean`, `make quality`, `make check`, and `make test`.
- **Installation:** No `sudo` or network access; configurable `PREFIX` (default `~/.local`); support spaces in paths; atomic idempotent upgrades; refuse unrelated binary collisions and symlinks; print `PATH` guidance without editing shell startup files; installed `orch` must remain functional after moving/deleting the source checkout.
- **Configuration ownership:** Honor `SPEC.md` Section 10 strictly. Avoid duplicating manually maintained policies between `.tactics/profile.json` and `orchestrator.toml`. Keep credentials, personal paths, and private provider bindings out of committed project files and portable presets. Honor XDG overrides (`XDG_CONFIG_HOME`, `XDG_STATE_HOME`).
- **Harness safety:** Python owns all validation, diff preview, atomic writes, manifest hashing, and rollback. Treat AI-generated harness output as untrusted input (strict path allowlists, bounded sizes, no symlinks, no path traversal, deterministic mandatory policy blocks). Never blindly overwrite `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `Makefile`, or user-authored docs.
- **Tactical orchestration invariants:** Preserve all invariants in `SPEC.md` Section 17: single writer per run, `shell=False` with allowlisted env, `.env*` exclusion, external Git worktree, clean-copy Goalkeeper checks, verified independent reviewer isolation, no silent removal of configured review slots, atomic quota reservation without resume resets, tree/ref verification before human-only commit approval, and recursion prevention in worker sessions.
- **Agent-native CLI:** Support `--json` (single versioned envelope on `stdout`, diagnostics on `stderr`, no ANSI), `--non-interactive` (never hang or implicitly approve), `--dry-run`, and standard exit codes (`0`, `2`, `3`, `4`, `5`, `130`).

## 5. Provider verification requirements

- Support Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, and custom adapters through narrow ports.
- Verify official documentation and local CLI `--help` / probe output before relying on flags, read-only enforcement, model selection, session isolation, or completion events. Record tested versions.
- Isolate unsupported adapters and explicitly label unverified capabilities. Exclude tools without verified read-only enforcement from independent review roles.
- Prefer authenticated local CLIs. Never silently switch to a paid API or send code to an unapproved provider. Never claim real provider support from fake-CLI tests alone.

## 6. Development workflow

1. Read relevant `SPEC.md` sections before designing changes.
2. Keep changes scoped to the active milestone or user task.
3. Write pure domain logic and unit tests first, then application use cases/ports, then adapters and CLI wiring.
4. Run targeted `unittest` modules during iteration; run `make check` and `make test` before completing any code task.
5. Inspect `git status` and `git diff` to ensure no stray files, secrets, or unintended modifications remain.

## 7. Testing obligations

All automated tests must run offline via `make test` using `unittest`, fake CLIs, disposable Git repos, and temporary `HOME`/`XDG_*`/`PREFIX` paths—without network access, credentials, or paid calls.

Cover behavior and failure paths across all active milestones (see `SPEC.md` Section 20):
- Quality gate (39/40/41-line boundaries, decorators, async, nested) and Clean Architecture forbidden-import tests.
- Installation, upgrade, uninstall, spaces in `PREFIX`, collision/symlink refusal, and source relocation.
- Read-only project scanning across supported ecosystems, `.env*` exclusion, and explicit uncertainty.
- Python interview navigation, conditional questions, draft resume, partial `--section` updates, defaults, and non-interactive fail-fast.
- Strict JSON profile validation, contradictory settings, `profile.json` vs `orchestrator.toml` cross-validation, and precedence.
- Preset portability and re-scanning on apply; offline generation; fake AI CLI generation, malformed JSON, and unsafe path/symlink/size rejection.
- Existing instruction preservation, managed section idempotent updates and `--remove`, manual-edit conflict detection, repeated `orch init`, `--dry-run`, and atomic rollback after simulated partial write failure.
- Agent-native `--json` envelopes, exit codes, and recursive invocation refusal.
- Tactical orchestration: single/mixed providers, shared quotas, diversity policies, bidirectional seeded-marker reviewer isolation, independent blocking, deduplication, missing review resume, edit invalidation, debugger escalation vs. non-escalation, protected paths/tests, snapshot/ref integrity, approval exceptions, concurrent resume, crash/commit recovery, and orphan process-group cleanup.

## 8. Implementation priorities

Implement and verify each milestone in order before advancing (see `SPEC.md` Section 21 for acceptance criteria):

1. **Milestone 1 — Foundation:** Package layout, `scripts/check_quality.py`, architecture tests, Makefile & relocatable install, CLI entry point, config/roster/provider management, read-only project scanner, and `orch doctor`.
2. **Milestone 2 — Personalized Harness Builder (Offline):** Python interview engine, init modes, JSON profile schema & validation, preset management, offline deterministic templates, manifest tracking, diff preview, atomic rollback, `orch validate`, and `orch regenerate --offline`.
3. **Milestone 3 — AI-Assisted Harness Generation & Integrations *(Release 1)*:** Fake-CLI then verified AI adapters, structured generation pipeline, untrusted-output validation, `orch integrate` (`--dry-run`, `--remove`), `SKILL.md`, and full `--json`/`--non-interactive` contracts.
4. **Milestone 4 — Tactical Multi-Agent Orchestration:** Role assignment, diversity policies, worktree/snapshot isolation, Goalkeeper checks, independent Center Back reviews, budgets/escalation, `run.json` recovery, human approval, and recursion prevention.
5. **Milestone 5 — Observability & Optimization:** Local `history.jsonl`, provider usage and review effectiveness metrics, `orch history`, and `orch report`.

Continue independent work when a specific real provider is unavailable locally, isolating and documenting unverified provider capabilities.

## 9. Documentation maintenance rules

- Keep `SPEC.md` and `AGENTS.md` consistent in terminology, schema versions, CLI commands, and milestones.
- Do not duplicate full schemas, long CLI examples, or diagrams from `SPEC.md` inside `AGENTS.md`; reference `SPEC.md` sections instead.
- When shipped behavior changes, update `README.md`, architecture/provider capability docs, and known limitations accordingly without claiming unimplemented milestones are complete.
- Keep license and release publication decisions with the maintainer.

## 10. Definition of Done

A task is complete only when:
- All requested behavior matches `SPEC.md` and preserves unrelated work.
- `make check` (including `scripts/check_quality.py` and architecture tests) and `make test` pass offline (when code exists).
- New or changed behavior has offline tests covering both happy paths and failure modes.
- No secrets, credentials, personal paths, or live model calls were introduced.
- The final report states changed behavior, files touched, verification actually run, unverified capabilities, and any open decisions or deviations.
