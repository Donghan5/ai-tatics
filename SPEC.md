# AI Tactics — Product & Architecture Specification

**Specification Version:** v0.5  
**Date:** 2026-12-30  
**Status:** Milestones 1–5 core implemented offline (Foundation, Harness Builder, Integrations, Tactical Orchestration, Core Observability); live real-provider runs and extended §19 phase-duration/turnaround metrics remain unverified/partial
**CLI Name:** `orch` (provisional) · **Runtime:** Python 3.11+ (Standard Library First) · **Primary Targets:** Linux & WSL2 (macOS where practical)

> *"Your agents. Your rules. Your tactics."*

---

## 1. Product Vision, Goals, and Non-Goals

### 1.1 Product Vision

**AI Tactics** is an open-source, local-first, provider-agnostic developer tool that enables developers to:

1. **Build Personalized AI Coding Harnesses (Harness Builder)** — Analyze a repository, run a deterministic Python interview (or apply presets/defaults), produce a versioned JSON profile, and generate safe, tailored project instructions and agent integrations, offline or with an approved AI CLI.
2. **Orchestrate Tactical Multi-Agent Workflows (Tactical Orchestrator)** — Coordinate specialized AI roles (planner, implementer, optional debugger, and independent reviewers) with deterministic Python state transitions, Git worktree isolation, automated checks, usage budgets, and human approval.

**Core Independence Guarantee:** The Personalized AI Harness Builder is independently usable without enabling or using the Tactical Multi-Agent Orchestrator. Milestones 1–3 constitute the first independently usable product release.

Developers use their existing AI CLI subscriptions and local authentication where supported. No mandatory cloud service, external database, dedicated API key, or additional subscription is required.

### 1.2 Goals

- **Local-first & zero mandatory dependencies:** Run on Python 3.11+ using the standard library, installed locally without `sudo` or network access.
- **Provider-agnostic:** Support Claude Code, Codex CLI, Gemini CLI, Antigravity CLI (`agy`), and future custom CLI adapters through explicit local bindings and verified capability contracts.
- **Deterministic core:** Python owns scanning, interviewing, profile validation, file application, workflow transitions, retries, budgets, snapshot verification, and human approval. Models never mutate files directly during harness generation or control orchestration transitions.
- **Safe for mature repositories:** Never blindly overwrite existing `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `Makefile`, or project documentation.
- **User sovereignty over rules:** AI Tactics enforces strict internal engineering rules on its own codebase (see `AGENTS.md`), but users are completely free to configure their own coding standards, architecture, and review formations for their projects.
- **Agent-native usability:** Provide deterministic `--json`, `--non-interactive`, and `--dry-run` contracts so external AI coding agents can invoke `orch` safely without inheriting human-only approval authority.

### 1.3 Non-Goals

- Hosted SaaS control plane, cloud telemetry, or mandatory account login.
- External graph engines, heavy orchestration frameworks, vector databases, or third-party agent SDKs as runtime dependencies.
- Parallel multi-writer code generation on the same branch or peer-to-peer agent chat without orchestrator mediation.
- Automatic `git merge`, `git push`, deployment, or bypassing human approval.
- Sandboxing untrusted third-party repositories (Git worktrees isolate repository state, not OS privileges; checks execute only on trusted repositories under declared policy).

---

## 2. Terminology and Versioning

### 2.1 Domain Terminology

| Term | Definition |
|---|---|
| **Harness** | The set of structured project rules, coding standards, architectural guidance, and optional agent integrations generated from a validated profile. |
| **Profile** | A versioned JSON declaration (`.tactics/profile.json`) of a project's development philosophy, coding standards, architecture, workflow policy, permissions, and communication preferences. |
| **Preset** | A portable personal template (`~/.config/orch/presets/<name>.json`) of reusable development preferences, free of project-specific paths, credentials, and private provider bindings. |
| **Manifest** | Machine-maintained metadata (`.tactics/manifest.json`) tracking generator version, profile schema version, generated file paths, SHA-256 content hashes, managed sections, and timestamps. |
| **Tool / Provider** | An executable AI CLI such as Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, or a custom adapter. Distinct tools may still share an underlying model or subscription quota. |
| **Provider Binding** | A personal local alias mapping a logical binding name to an executable, model selection, and verified reasoning/permission flags. |
| **Roster Profile** | A personal orchestration entry in `~/.config/orch/roster.toml` pairing a tool, binding alias, relative tier (`strong` or `standard`), and quota group. |
| **Role** | A tactical responsibility and permission boundary (`human`, `planner`, `implementer`, `debugger`, `validator`, `correctness`, `reliability`, or custom reviewer IDs). |
| **Session** | A single isolated invocation of a role. Reusing a roster profile across roles must still create fresh, isolated sessions. |
| **Effective Configuration** | The deterministic runtime resolution combining detected project facts, `.tactics/profile.json`, `orchestrator.toml`, and personal `~/.config/orch/` bindings. |

### 2.2 Version Separation

AI Tactics strictly separates three version tracks:

1. **Specification Version** (e.g., `v0.5`): Identifies this design document.
2. **Product Release Version** (SemVer, e.g., `0.1.0` for Milestones 1–3, `0.2.0` for Milestone 4, `0.3.0` for Milestone 5): Identifies shipped software releases.
3. **Configuration & Contract Schema Versions** (integer `schema_version` fields):
   - `.tactics/profile.json`: `schema_version = 1`
   - `.tactics/manifest.json`: `schema_version = 1`
   - `~/.config/orch/presets/*.json`: `schema_version = 1`
   - `~/.config/orch/providers.toml`: `schema_version = 1`
   - `orchestrator.toml`: `schema_version = 3` (preserved from v0.4)
   - `~/.config/orch/roster.toml`: `schema_version = 3` (preserved from v0.4)
   - AI generation request/response envelopes & CLI `--json` output envelopes: `schema_version = 1`

---

## 3. User Personas

1. **Solo Developer (Harness-Only User):** Wants consistent AI coding guidelines tailored to their preferred architecture and coding style across multiple personal repositories, using an offline template or their existing AI CLI without adopting multi-agent orchestration.
2. **Senior Engineer / Tech Lead (Mature Project Maintainer):** Maintains an established repository with existing `Makefile`, `AGENTS.md`, or CI checks; needs non-destructive scanning, diff previews, managed sections, and repeatable regeneration.
3. **Tactical Orchestrator User:** Wants high-assurance feature delivery with a planner, implementer, automated verification, and two independent reviewers ("double center back") using either a single AI CLI subscription or a mixed multi-provider roster.
4. **External AI Coding Agent (Agent-Native Caller):** An AI assistant (Claude Code, Codex, Gemini CLI, Antigravity) invoked by a developer in natural language that delegates structured setup, validation, regeneration, or review tasks to `orch --json --non-interactive`.

---

## 4. Installation and Developer Experience

### 4.1 Expected Workflow

```bash
git clone <repository-url>
cd ai-tactics
make install
```

Inside any target repository:

```bash
cd my-project
orch init
```

### 4.2 Installation Requirements

- **Runtime:** Python 3.11 or later, Git, and Make. Standard library first; no mandatory third-party runtime packages.
- **No `sudo` or network access** required for installation or tests.
- **Configurable prefix:** `make install PREFIX=/custom/path` (default `~/.local`, installing the executable at `$PREFIX/bin/orch`). Must handle paths containing spaces.
- **Relocatable installation:** The installed `orch` binary and its bundled templates/resources must continue working (`orch --help`, `orch --version`, `orch doctor`) even after the cloned source checkout is moved or deleted.
- **Atomic & idempotent upgrades:** Re-running `make install` replaces only AI Tactics-owned artifacts atomically.
- **Collision & symlink safety:** Refuse to overwrite an unrelated executable named `orch` and refuse to follow symlinks at installation targets.
- **Shell hygiene:** If `$PREFIX/bin` is not in `PATH`, print copyable shell guidance without editing `~/.bashrc`, `~/.zshrc`, or other shell startup files.
- **Clean removal:** `make uninstall` removes only owned installation artifacts under `PREFIX`, preserving user projects, `~/.config/orch/`, and `~/.local/state/orch/`.
- **Platforms:** Linux and WSL2 are primary targets; macOS is supported where practical.

### 4.3 Required Makefile Targets

| Target | Purpose |
|---|---|
| `make` / `make help` | Display available targets and usage summary |
| `make install` | Install `orch` and package resources under `PREFIX` (default `~/.local`) |
| `make uninstall` | Remove owned installation artifacts from `PREFIX` |
| `make clean` | Remove known local build/cache output only |
| `make quality` | Run `scripts/check_quality.py` (40-line function check, syntax check) |
| `make check` | Run `quality` + architecture dependency tests + static checks |
| `make test` | Run `quality` + full offline `unittest` suite using temporary HOME/XDG/PREFIX |

---

## 5. User Journeys

### 5.1 Journey A — Offline Personalized Harness (Milestones 1–2)

```bash
cd my-python-app
orch init --defaults --offline
orch validate
```

`orch` scans the repo, infers Python + `pytest`, generates `.tactics/profile.json`, `.tactics/manifest.json`, and deterministic `.tactics/*.md` rule files after showing a summary/diff. Existing files are untouched.

### 5.2 Journey B — Interactive Interview with AI-Assisted Generation (Milestone 3)

```bash
cd my-go-service
orch init --interview
# 1. Scanner reports Go, Makefile, existing CLAUDE.md, detected claude & codex CLIs
# 2. User answers short structured interview (philosophy, coding, architecture, etc.)
# 3. User reviews summary and selects provider (e.g., Claude Code or offline)
# 4. orch sends sanitized context + validated profile to provider
# 5. orch validates JSON response, shows file-by-file diff, requests confirmation
# 6. Approved files are written atomically and recorded in .tactics/manifest.json
orch integrate claude --dry-run
orch integrate claude
```

### 5.3 Journey C — Reuse Preferences Across Projects via Presets (Milestone 2)

```bash
orch preset save personal
cd ../another-repo
orch init --preset personal
# Re-scans target repo, merges portable preset with new project facts, generates harness
```

### 5.4 Journey D — Tactical Multi-Agent Feature Delivery (Milestone 4)

```bash
orch doctor
orch run -f task.md
# preparing -> planning -> implementing -> validating -> reviewing (A & B) -> awaiting_approval
orch show <run-id>
orch approve <run-id> -m "Verified cancellation handling and tests"
```

---

## 6. CLI Command Reference

### 6.1 Command Matrix

| Command | Milestone | Description |
|---|---|---|
| `orch --version` / `orch --help` | M1 | Print version or command help |
| `orch doctor` | M1 | Verify Python, Git, providers, configs, budgets, and policies (works outside a Git repo for global checks) |
| `orch providers` | M1 | List detected AI CLIs, local bindings, and verified capabilities |
| `orch config show` / `orch config validate` | M1 | Display effective configuration / validate project and personal configs |
| `orch roster` / `orch roster init` | M1 | Inspect or initialize `~/.config/orch/roster.toml` |
| `orch init [mode flags]` | M2/M3 | Scan repository, configure profile, and generate harness (and optional `orchestrator.toml`) |
| `orch interview [--section <name>]` | M2 | Run full or single-section interactive profile interview |
| `orch validate` | M2 | Validate `.tactics/profile.json`, `orchestrator.toml`, cross-file consistency, and manifest integrity |
| `orch preset save\|list\|show\|export\|import` | M2 | Manage portable preference presets in `~/.config/orch/presets/` |
| `orch regenerate [--dry-run] [--offline]` | M2/M3 | Re-render harness artifacts from current profile while preserving manual edits |
| `orch handoff` | M3 | Print the task that lets the user's own coding agent complete `.tactics/harness.md` (read-only) |
| `orch integrate [provider] [--dry-run] [--remove]` | M3 | Opt-in installation/removal of agent instruction hooks or skills |
| `orch run --task "..." \| -f task.md \| -` | M4 | Execute tactical workflow: prepare → plan → implement → validate → review |
| `orch status` / `orch show <id>` | M4 | List runs or inspect phase, calls, findings, diff, and risks for a run |
| `orch resume <id> [-m "..."]` | M4 | Resume paused run or request bounded follow-up revision |
| `orch review <id>` | M4 | Re-run missing or invalid review slots on an unchanged verified tree |
| `orch approve <id> -m "..." [--accept-finding <slot>:<id> --reason "..."]` | M4 | Commit verified tree to `orch/<id>` branch after human approval |
| `orch reject <id> -m "..."` | M4 | Mark run rejected while preserving workspace for inspection |
| `orch clean <id>` | M4 | Clean up workspace of a finished run (confirm before removing uncommitted changes) |
| `orch history` / `orch report` | M5 | Inspect execution history, provider usage, review effectiveness, and tactical reports |

### 6.2 Global & Agent-Native Flags

- `--json`: Emit exactly one versioned JSON object on `stdout` (including on errors). Diagnostics go to `stderr`. No ANSI escape sequences or child process output on `stdout`.
- `--non-interactive`: Never prompt on `stdin`, never block waiting for interactive input, and never implicitly approve destructive writes or commits.
- `--dry-run`: Compute and display planned actions/diffs without writing files or mutating Git state.

### 6.3 Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `2` | Input, CLI usage, schema, or configuration error |
| `3` | Human approval required (`awaiting_approval` or confirmation needed in non-interactive mode) |
| `4` | Execution failure (provider error, check failure with exhausted budget, write failure) |
| `5` | Paused (recoverable: missing review, conflicting requirements, quota exhaustion, unanswered planner questions) |
| `130` | Interrupted by user (`SIGINT`) |

A `paused` run (exit code `5`) is a recoverable state, not a code failure.

---

## 7. Project Scanner

Before starting an interview or applying defaults, `orch init` (and `orch doctor` inside a repository) runs a deterministic, read-only project scanner.

### 7.1 Scanner Guarantees

- **Git root discovery:** Locate the repository root even when invoked from nested subdirectories.
- **Strictly read-only:** Never execute project commands, never install dependencies, never invoke AI models, and never read secret files (`.env*`, private keys, credentials).
- **Explicit uncertainty:** Every detected fact carries a confidence level (`high`, `medium`, `low`) and evidence path(s). When a required setting (such as a test command) cannot be reliably inferred, `orch` reports the uncertainty explicitly and asks the user or requires `--check "<cmd>"` rather than guessing silently.

### 7.2 Detected Signals & Supported Ecosystems

| Category | Examples Detected |
|---|---|
| **VCS** | Git root, default branch, clean/dirty status |
| **Languages** | C, C++, Python, Go, Rust, JavaScript, TypeScript |
| **Build Systems & Package Managers** | `Makefile`, CMake, Meson, `pyproject.toml`, `uv`, `poetry`, `pip`, `go.mod`, `Cargo.toml`, `package.json` (`npm`, `pnpm`, `yarn`, `bun`) |
| **Frameworks & Test Runners** | `pytest`, `unittest`, `go test`, `cargo test`, `jest`, `vitest`, `ctest`, `make test` |
| **Architecture Indicators** | Existing directory layouts (e.g., `domain/`+`application/`+`adapters/`, `cmd/`+`internal/`, `src/`+`tests/`, monorepo workspaces) |
| **Existing Instructions & Policies** | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.github/copilot-instructions.md`, `orchestrator.toml`, `.tactics/` |
| **Available AI CLIs** | Presence and version probe (`--version` only, no model calls) of `claude`, `codex`, `gemini`, `agy`, or configured custom executables |

---

## 8. Initialization Modes & Python Interview System

### 8.1 Initialization Modes

| Mode | Command | Behavior |
|---|---|---|
| **Recommended** | `orch init --defaults` | Apply sensible defaults derived from scanner facts; skip interactive questions |
| **Interview** | `orch init --interview` | Run the structured Python interview |
| **Preset** | `orch init --preset <name>` | Load `~/.config/orch/presets/<name>.json`, re-scan target project, resolve project-specific fields |
| **Manual** | `orch init --manual` | Configure individual sections/fields explicitly without full guided flow |

Running `orch init` without mode flags:
- In an interactive terminal (TTY): displays a selection menu for the four modes.
- With `--non-interactive` (or non-TTY): requires an explicit mode (`--defaults` or `--preset <name>`) and fails fast with exit code `2` rather than waiting for input.

Additional flags: `--offline`, `--dry-run`, `--non-interactive`, `--json`, `--with-orchestration`, `--check "<command>"`.

`--with-orchestration` sets `workflow.orchestration_enabled` and creates a starter `orchestrator.toml` (Section 17.3) from scanner facts, profile policy, and defaults:

- An existing `orchestrator.toml` is never overwritten, even with `--force`. The created file is user-owned and is not tracked in `manifest.json`.
- Check commands come from repeatable `--check` flags (which require `--with-orchestration`), otherwise from the scan. If the scan is not high-confidence, a TTY prompts; otherwise a lower-confidence command is reported as a note, and a missing one fails with exit code `2`.
- In an already initialized project, `orch init --with-orchestration` without a mode flag keeps the existing profile answers and only adds orchestration.

### 8.2 Initialization & Interview Workflow

```mermaid
flowchart TD
    Start["orch init"] --> Scan["Deterministic Read-Only Project Scanner"]
    Scan --> ModeCheck{"Mode Flag or TTY?"}
    ModeCheck -->|"No TTY & no mode"| Err2["Exit 2: Explicit mode required"]
    ModeCheck -->|"TTY menu / --interview"| Interview["Python Interview Engine"]
    ModeCheck -->|"--defaults"| Defaults["Derive Recommended Defaults"]
    ModeCheck -->|"--preset name"| Preset["Load Portable Preset + Merge Facts"]
    ModeCheck -->|"--manual"| Manual["Section-by-Section Manual Input"]

    Interview --> Review["Review & Edit Answers"]
    Defaults --> Validate
    Preset --> Validate
    Manual --> Validate
    Review --> Validate["Validate JSON Profile & Cross-Field Rules"]

    Validate -->|"Invalid"| Fix["Report Violations / Return to Section"]
    Fix --> Review
    Validate -->|"Valid"| GenChoice{"Offline or AI-Assisted?"}
    GenChoice -->|"--offline / template"| OfflineGen["Deterministic Template Renderer"]
    GenChoice -->|"Approved AI CLI"| AIGen["AI-Assisted Harness Pipeline"]
    OfflineGen --> Diff["Produce File-by-File Diff"]
    AIGen --> Diff
    Diff --> Approve{"--dry-run or User Approval?"}
    Approve -->|"--dry-run"| PrintDiff["Print Diff & Exit 0"]
    Approve -->|"Approved"| Apply["Atomic Write + Update .tactics/manifest.json"]
    Approve -->|"Declined"| Cancel["Abort Without Modifying Files"]
```

### 8.3 Python-Based Interview System

The interview is implemented **entirely in Python** using deterministic, structured, conditional question definitions. No LLM is required to conduct the interview.

**Interaction Capabilities:**
- Question types: single-choice, multiple-choice, boolean, numeric (with min/max bounds), custom text.
- Pre-populated recommended defaults inferred from the scanner.
- Conditional follow-up questions (e.g., ask about `max_debugger_calls` only when orchestration is enabled; skip language-specific typing questions for untyped ecosystems).
- Skip optional questions, navigate back to previous questions, jump to review, and edit any individual section (`A`–`G`) before confirmation.
- Interrupt safety (`Ctrl+C`): optionally save an in-progress draft under `~/.local/state/orch/` so a cancelled interview can be resumed without losing answers.
- Concise default flow: core questions take under 2 minutes; advanced settings live behind an explicit opt-in expansion.

**Setup language:** Interactive setup offers Korean and English, defaulting from the locale; the choice also becomes the default `communication.user_language`. An existing profile's language is reused. Flags, `--json`, and non-interactive output stay English.

**Save and next steps:** Before writing, interactive setup lists each file with its purpose in plain words and requires an explicit `y`. JSON is never printed there; `d` shows the harness text. After saving, it prints numbered next steps. `--dry-run` still prints complete diffs.

**Plain-language rule:** Default questions must be answerable by someone who knows neither AI Tactics nor software terminology. They avoid internal vocabulary (formations, roles, escalation), label every choice, and accept Enter for "not sure". Everything else requires `--advanced` or `--section <name>`. `--provider` is not currently supported with the interview; use `orch handoff`.

### 8.4 Interview Categories

| Section | ID | Topics Covered |
|---|---|---|
| **Project Context** | `context` | Free text only a person can supply: purpose, common AI mistakes, sensitive areas, definition of done. Optional, and never included in presets |
| **A. Development Philosophy** | `philosophy` | Primary priority (`speed`, `maintainability`, `code_quality`, `learning`, `reliability`, `balanced`, `custom`), strictness (`relaxed`, `balanced`, `strict`) |
| **B. Coding Standards** | `coding` | Max function lines (or unlimited), max parameters, max local variables, naming conventions, comment policy, documentation policy, early returns, error handling, type annotations, testing requirements, complexity preferences |
| **C. Architecture** | `architecture` | Preserve existing architecture (default) or choose Clean, Hexagonal, Layered, Modular Monolith, or Custom; dependency direction (`inward`, `layered`, `unconstrained`), principles (`SOLID`, `DRY`, `KISS`, etc.) |
| **D. AI Agent Configuration** | `agents` | Available detected tools, preferred providers, model/reasoning tier preferences, role assignments, call budgets, fallback policy *(stored in personal `~/.config/orch/`, never in shared project profile)* |
| **E. Tactical Workflow** | `workflow` | Planning requirements, implementation strategy, formation (`double_center_back`, `single_reviewer`, `custom`, `checks_only`), independent reviewer count, automated testing, max fix cycles, debugger escalation, approval policy |
| **F. Permissions & Autonomy** | `permissions` | File modification scope, protected directories, `.env*` access, database modifications, dependency installation, network access, git operations (`git_push`), deployment, human approval requirements |
| **G. Communication Preferences** | `communication` | Preferred communication language, documentation/code language, explanation depth, progress reporting frequency, learning-oriented explanations, review feedback verbosity |

**Architectural Preservation Rule:** Existing repository architecture is preserved by default unless the user explicitly opts into architectural restructuring.

---

## 9. JSON Profile Architecture

### 9.1 Profile Schema (`schema_version = 1`)

`.tactics/profile.json` is the canonical declaration of shared project development preferences and policy boundaries.

```json
{
  "schema_version": 1,
  "project": {
    "name": "example-service",
    "languages": ["python"],
    "architecture": "clean",
    "preserve_existing_architecture": true
  },
  "philosophy": {
    "priority": "maintainability",
    "strictness": "strict",
    "custom_priorities": []
  },
  "coding": {
    "max_function_lines": 40,
    "max_parameters": 5,
    "max_local_variables": 5,
    "descriptive_naming": true,
    "minimal_comments": true,
    "early_return": true,
    "type_annotations": "required",
    "error_handling": "explicit",
    "testing_requirement": "required",
    "documentation_policy": "public_api"
  },
  "architecture": {
    "style": "clean",
    "dependency_direction": "inward",
    "principles": ["SOLID", "DRY", "KISS"],
    "separation_of_concerns": true
  },
  "workflow": {
    "orchestration_enabled": true,
    "planning_required": true,
    "formation": "double_center_back",
    "independent_reviewers": 2,
    "max_fix_cycles": 2,
    "automated_testing": true,
    "debugger_escalation": true
  },
  "permissions": {
    "protected_paths": ["orchestrator.toml", ".tactics/profile.json", ".github/**"],
    "modify_environment": false,
    "modify_database": false,
    "install_dependencies": false,
    "network_access": false,
    "git_push": false,
    "deploy": false,
    "human_approval": true
  },
  "communication": {
    "user_language": "en",
    "docs_language": "en",
    "explanation_depth": "concise",
    "progress_reporting": "milestone",
    "learning_mode": false,
    "review_verbosity": "actionable"
  },
  "context": {
    "purpose": "Booking service for small salons",
    "pitfalls": "",
    "sensitive_areas": "Payments and login",
    "done_criteria": ""
  }
}
```

`context` is optional, so earlier `schema_version = 1` profiles remain valid. Each field holds at most 2000 characters.

### 9.2 Validation & Integrity Requirements

- **Strict typing & unknown-key rejection:** Reject missing required keys, wrong types, out-of-range numbers, invalid enum values, and unknown keys.
- **Explicit defaults:** Every optional field resolves to a documented default; defaults are materialized cleanly on write.
- **Cross-field consistency validation:** Detect contradictory combinations, for example:
  - `workflow.formation == "double_center_back"` with `workflow.independent_reviewers < 2`.
  - `workflow.orchestration_enabled == true` with `permissions.human_approval == false` (disallowed in v0.5).
  - `coding.max_function_lines <= 0` when set as an integer (use `null` for no limit).
  - `workflow.independent_reviewers` conflicting with `[[review.slots]]` count in `orchestrator.toml`.
- **Deterministic serialization & atomic writes:** Serialize UTF-8 JSON with sorted keys (or canonical section order), 2-space indentation, trailing newline, written to a temp file in the same directory and replaced via `os.replace`.
- **Zero secrets:** Reject or block any credentials, API keys, tokens, absolute personal home paths, or subscription identifiers in `.tactics/profile.json`.
- **Backward compatibility & migration:** Every schema bump increments `schema_version`. Older supported schemas are migrated explicitly via `orch config migrate` (or prompted during `orch validate`) with backup and diff preview; unsupported future schema versions fail fast with exit code `2`.

---

## 10. Configuration Ownership, Storage, and Precedence

### 10.1 File Layout

**Project Repository (Committed / Shared):**

```text
my-project/
├── AGENTS.md                  # Optional, opt-in managed section only
├── CLAUDE.md                  # Optional, opt-in managed section only
├── GEMINI.md                  # Optional, opt-in managed section only
├── orchestrator.toml          # Optional unless orchestration enabled (execution mechanics)
└── .tactics/
    ├── profile.json           # Canonical declared project preferences & policies
    ├── manifest.json          # Machine-owned artifact metadata & SHA-256 hashes
    └── harness.md             # The single harness: orch-owned rules block + project guide
```

**Personal Configuration (`$XDG_CONFIG_HOME/orch/`, default `~/.config/orch/`):**

```text
~/.config/orch/
├── roster.toml                # Personal role bindings, tiers, and per-run call quotas
├── providers.toml             # Personal CLI executables, binding aliases, verified capabilities
└── presets/
    ├── personal.json          # Portable preference presets
    ├── strict.json
    └── prototype.json
```

**Private Runtime State (`$XDG_STATE_HOME/orch/`, default `~/.local/state/orch/`, mode `0700`):**

```text
~/.local/state/orch/
├── <repo-id>/
│   ├── interviews/            # Resumable interview drafts
│   ├── runs/
│   │   └── <run-id>/
│   │       ├── run.json       # Atomic durable run state under per-run lock
│   │       ├── plan.json
│   │       ├── reviews/
│   │       ├── diffs/
│   │       └── logs/          # Secret-redacted execution logs
│   └── history.jsonl          # Milestone 5 execution metrics & history
```

### 10.2 Single Source of Truth: `profile.json` vs `orchestrator.toml`

To prevent duplicate, diverging policies across files:

| Concern | Canonical Owner | Notes |
|---|---|---|
| Development philosophy, coding limits, architecture style, communication prefs | `.tactics/profile.json` | Never duplicated in `orchestrator.toml` |
| High-level permissions (`git_push`, `deploy`, `modify_environment`, `human_approval`) | `.tactics/profile.json` | Enforced deterministically by Python |
| High-level workflow policy (`formation`, `independent_reviewers`, `max_fix_cycles`) | `.tactics/profile.json` | `orchestrator.toml` must remain consistent; `orch validate` fails on mismatch |
| Concrete execution commands (`[setup]`, `[checks]`, timeouts) | `orchestrator.toml` | Shell-free argument arrays |
| Concrete path globs (`[paths.allowed]`, `protected`, `existing_tests`) | `orchestrator.toml` | Merged as union with `profile.json` protected paths; protected paths always win |
| Concrete review slots (`[[review.slots]]` IDs & focus, `diversity`) | `orchestrator.toml` | Slot count must satisfy `profile.json` `independent_reviewers` |
| Escalation & runtime limits (`max_debugger_calls`, `repeat_failures`, `agent_timeout_seconds`) | `orchestrator.toml` | Operational orchestration knobs |
| Tool executables, local bindings, model tiers, personal quotas | `~/.config/orch/providers.toml` & `roster.toml` | Personal only; never committed |
| Derived Markdown instructions | `.tactics/*.md` | Derived from `profile.json` + scanner facts; tracked in `.tactics/manifest.json` |

### 10.3 Configuration Ownership & Data Flow

```mermaid
flowchart LR
    Scanner["Project Scanner (Read-Only Facts)"] --> Resolver["Effective Config Resolver"]
    Profile[".tactics/profile.json (Shared Preferences)"] --> Resolver
    OrchToml["orchestrator.toml (Execution Mechanics)"] --> Resolver
    Providers["~/.config/orch/providers.toml (Local CLIs)"] --> Resolver
    Roster["~/.config/orch/roster.toml (Role Bindings & Quotas)"] --> Resolver
    Preset["~/.config/orch/presets/*.json (Portable Templates)"] -.->|"Copied & merged on init"| Profile

    Resolver --> HarnessGen["Harness Generator (Offline or AI-Assisted)"]
    HarnessGen --> Derived[".tactics/*.md + manifest.json"]
    Resolver --> Integration["Agent Integrator (Opt-In)"]
    Integration --> RootHooks["AGENTS.md / CLAUDE.md / GEMINI.md (Managed Sections)"]
    Resolver --> Orchestrator["Tactical Orchestrator"]
    Orchestrator --> State["~/.local/state/orch/ (Runs, Locks, History)"]
```

**Precedence Rules (Lowest to Highest):**
1. Built-in recommended defaults.
2. Detected project facts (scanner).
3. Applied portable preset (during `orch init --preset`).
4. Committed `.tactics/profile.json` (shared project policy).
5. Committed `orchestrator.toml` (execution mechanics; cannot weaken `profile.json` mandatory permissions or reviewer counts).
6. Personal `~/.config/orch/providers.toml` and `roster.toml` (personal tool/model bindings and stricter personal quota caps; cannot weaken project safety policies).
7. Explicit CLI flags for the current invocation (e.g., `--dry-run`, `--offline`, `--from-head`, `--check`).

---

## 11. Clean Architecture

Source code under `src/ai_tactics/` strictly follows Clean Architecture with inward-pointing dependencies.

```text
src/ai_tactics/
├── domain/          # Pure entities, value objects, schemas, policies, state machines
├── application/     # Use cases, request/response DTOs, Protocol ports
├── adapters/        # Git, filesystem, scanner, TOML/JSON IO, AI CLIs, processes, locks
├── cli/             # Argparse, interactive terminal UI, text/JSON renderers, exit codes
├── bootstrap.py     # Composition root: loads config, wires adapters to use cases
└── __main__.py      # Entry point calling bootstrap and returning exit code
```

### 11.1 Dependency Direction

```mermaid
flowchart TD
    Main["__main__.py"] --> Bootstrap["bootstrap.py (Composition Root)"]
    Bootstrap --> CLI["cli/ (Parsing, TUI, Rendering)"]
    Bootstrap --> Adapters["adapters/ (Git, FS, Providers, Processes, Storage)"]
    Bootstrap --> App["application/ (Use Cases & Ports)"]
    CLI --> App
    CLI --> Domain["domain/ (Pure Models, Validation & Policies)"]
    Adapters --> App
    Adapters --> Domain
    App --> Domain
```

### 11.2 Layer Responsibilities

- **`domain/`**: Pure Python only (zero filesystem, subprocess, network, clock, environment, or terminal I/O). Houses profile schemas, cross-field validation rules, interview question definitions, effective configuration resolution rules, deterministic policy block rendering, artifact path allowlist rules, role/budget/transition/approval policies, finding models, and failure classification.
- **`application/`**: Orchestrates use cases (`InitProject`, `RunInterview`, `ValidateConfig`, `GenerateHarness`, `ManagePresets`, `RegenerateHarness`, `IntegrateAgent`, `RunOrchestration`, `ResumeRun`, `ReviewRun`, `ApproveRun`, `InspectHistory`) through narrow `typing.Protocol` ports (`ProjectScanner`, `ProfileStore`, `ManifestStore`, `ArtifactWriter`, `HarnessProvider`, `AgentRunner`, `Workspace`, `CheckRunner`, `RunStore`, `Clock`, `IdGenerator`).
- **`adapters/`**: Implements ports for filesystem/atomic writes, Git worktrees and tree snapshots, read-only project scanning, TOML/JSON serialization, secret redaction, process-group supervision, file locks, deterministic templates, and verified AI CLI adapters.
- **`cli/`**: Translates arguments and interactive terminal prompts into application requests; renders human-readable text, unified diffs, or versioned `--json` envelopes; maps outcomes to exit codes.

---

## 12. AI-Assisted Harness Generation

### 12.1 Generation Lifecycle

After project scanning and profile validation, users may generate harness documentation using either deterministic offline templates or an explicitly selected AI CLI (Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, or a custom adapter).

```mermaid
flowchart TD
    S1["1. Scan Repository"] --> S2["2. Interview / Defaults / Preset"]
    S2 --> S3["3. Build JSON Profile"]
    S3 --> S4["4. Validate Profile"]
    S4 --> S5["5. Prepare Sanitized Context"]
    S5 --> S6["6. Select Approved Provider"]
    S6 --> S7["7. Build Structured Generation Request"]
    S7 --> S8["8. Execute AI CLI (Read-Only, No Write Tools)"]
    S8 --> S9["9. Parse Structured JSON Response"]
    S9 --> S10["10. Validate Paths, Bounds & Mandatory Policy Blocks"]
    S10 --> S11["11. Render File-by-File Diff"]
    S11 --> S12["12. Request Explicit User Approval"]
    S12 --> S13["13. Apply Approved Files Atomically"]
    S13 --> S14["14. Record Hashes & Metadata in .tactics/manifest.json"]
```

### 12.2 Request & Response Contracts

**Generation Request Envelope (sent to provider adapter):**

```json
{
  "schema_version": 1,
  "project_context": {
    "name": "example-service",
    "languages": ["python"],
    "build_systems": ["pyproject.toml", "Makefile"],
    "test_frameworks": ["pytest"],
    "existing_instruction_files": ["AGENTS.md"],
    "architecture_indicators": ["src/domain", "src/application", "src/adapters"]
  },
  "profile": {
    "schema_version": 1,
    "project": {
      "name": "example-service",
      "languages": ["python"],
      "architecture": "clean"
    },
    "coding": {
      "max_function_lines": 40,
      "max_parameters": 5
    }
  },
  "requested_artifacts": [
    ".tactics/harness.md"
  ],
  "constraints": {
    "max_artifact_bytes": 32768,
    "max_total_bytes": 131072,
    "must_not_weaken_mandatory_policies": true,
    "no_direct_file_writes": true
  }
}
```

**Expected Structured Response Envelope (returned by provider):**

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "path": ".tactics/harness.md",
      "content": "## Commands\n\n- Run the tests with..."
    }
  ]
}
```

### 12.3 Security & Untrusted-Input Controls

- **Python owns all writes:** The AI CLI is invoked without file-write authority during harness generation. It returns structured JSON only; Python validates and applies every file.
- **Strict allowlist:** Only exact relative paths requested in `requested_artifacts` (inside `.tactics/`) are accepted. Reject absolute paths, `..` traversal, symlinks, hidden escapes, and any path outside the allowlist.
- **Bounded size:** Enforce per-artifact and total byte ceilings to prevent runaway output.
- **Secret & permission safety:** Sanitize project context before sending (exclude `.env*`, credentials, raw secret values). Reject responses that attempt to expand permissions or inject prohibited commands.
- **Explicit provider approval:** Never invoke an unapproved provider or fall back to a paid API silently.

### 12.4 Deterministic Rules vs. AI-Generated Content

| Layer | Rendered & Enforced By | Examples |
|---|---|---|
| **Mandatory Policy Block** | Python (100% deterministic) | Numeric limits (`max_function_lines`, `max_parameters`), permission flags (`git_push: false`, `deploy: false`), protected paths, approval requirements, reviewer counts, configured check commands, execution budgets |
| **Contextual Guidance** | Offline Templates OR AI Provider | Project-specific architectural explanations, idiomatic examples, framework-specific recommendations, onboarding narrative |

**Invariant:** `.tactics/harness.md` begins with a Python-rendered mandatory policy summary block (or references locked policy values directly). An AI-generated narrative can never override a mandatory policy selected during the interview.

**Documented Limitation:** Static validation can verify schema structure, path allowlists, byte limits, and presence of verbatim mandatory policy blocks, but it **cannot guarantee complete semantic consistency** of arbitrary natural-language prose generated by an LLM. Therefore, hard enforcement always relies on deterministic Python checks (profile validation, AST/quality checks, orchestrator path/permission guards), never on prose alone.

### 12.5 Handoff to the User's Own Agent

The primary way to complete a harness is to delegate it to the coding agent the user already works with. After `orch init`, the user tells that agent: *"Run `orch handoff` and follow its instructions."*

- `orch handoff` is read-only and calls no model. It prints one task containing the interview answers, scanner facts with confidence, steps, and limits (`--json`: `data.prompt`).
- The agent explores the repository in its own session, under its own permissions, and replaces only the project guide below the rules block.
- After interactive setup, `orch` may offer to open an installed agent with this task as its first message. It warns about usage, starts only on an explicit choice (Enter means later), and never does so with `--json`, `--non-interactive`, `--dry-run`, or without a terminal. Only CLIs whose interactive prompt arguments were verified are offered (`claude`, `codex`, `agy`); entries disabled in `providers.toml` and executables inside the repository are not.
- That session belongs to the user: it runs in the foreground with the user's own environment, sign-in, and permission prompts, and is not a worker session. When it closes, `orch` reports whether the guide was written and whether the rules block is intact.
- `orch` owns the rules block; the agent or user owns the guide once it is edited. `manifest.json` records this as `ownership: "customized"`, with the block hash in `policy_sha256`.

---

## 13. Offline Generation

The Harness Builder is fully functional offline without network access, AI CLIs, or credentials:

```bash
orch init --defaults --offline
orch regenerate --offline
```

Offline mode uses bundled, deterministic Python templates that render a usable `.tactics/harness.md` directly from the validated `.tactics/profile.json` and scanner facts. A project initialized offline can be upgraded later with AI-assisted prose via `orch regenerate` once a provider is configured.

---

## 14. Presets, Regeneration, and Conflict Resolution

### 14.1 Preset Management

Commands:
- `orch preset save <name>` — Save reusable preferences from the current project profile to `~/.config/orch/presets/<name>.json`.
- `orch preset list` — List available personal presets.
- `orch preset show <name>` — Display a preset (supports `--json`).
- `orch preset export <name>` — Emit a sanitized portable preset to stdout or file.
- `orch preset import <file>` — Validate and import a portable preset.
- `orch init --preset <name>` — Apply a preset to a repository.

**Portability Rules:** Presets exclude project name, project-specific paths, detected build/test commands, credentials, execution history, and personal provider bindings. Applying a preset always re-scans the target repository and resolves project-specific settings freshly.

### 14.2 Manifest Tracking (`.tactics/manifest.json`)

```json
{
  "schema_version": 1,
  "generator_version": "0.1.0",
  "profile_schema_version": 1,
  "profile_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "generation_mode": "offline",
  "generated_at": "2026-12-30T12:00:00Z",
  "artifacts": [
    {
      "path": ".tactics/harness.md",
      "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
      "ownership": "generated",
      "policy_sha256": "60303ae22b998861bce3b28f33eec1be758a213c86c93c076dbe9f558c11c752"
    }
  ],
  "managed_sections": [
    {
      "path": "AGENTS.md",
      "marker_id": "ai-tactics",
      "sha256": "4b227777d4dd1fc61c6f884f48641d02b4d121d3fd328cb08b5531fcacdabf8a"
    }
  ]
}
```

### 14.3 Partial Updates, Regeneration, Conflict Resolution & Rollback

- **Section updates:** `orch interview --section coding` updates only the selected profile section, re-validates cross-field rules, and offers regeneration.
- **Regeneration:** `orch regenerate` (and `--dry-run`) compares current files against SHA-256 hashes in `.tactics/manifest.json`:
  - **Unmodified generated file:** Safe to update after diff preview and confirmation.
  - **Manually edited generated file (hash mismatch):** Flagged as a conflict. Interactive mode offers: keep manual file, overwrite with new generated content, or write `.new` side-by-side. Non-interactive mode refuses to overwrite modified files and exits with code `3` (or `2` if conflicting flags) unless an explicit conflict policy is passed.
  - **Customized guide with an intact rules block:** Not a conflict for offline regeneration, which updates only the rules block. Provider generation would replace the guide, so it is refused without `--force`.
  - **Earlier five-file layout:** Tracked, unmodified legacy files are removed when `harness.md` is created; edited ones are conflicts.
  - **User-authored files outside manifest:** Never touched.
- **Atomic Rollback:** Multi-file updates stage temporary files and snapshot backups before applying. If any write fails mid-apply (disk full, permission error, symlink detected), all previously written files in that transaction are rolled back to their exact pre-apply state and `manifest.json` is left untouched.

---

## 15. Existing Project Integration & Agent-Native Skills

### 15.1 Safe Integration into Mature Projects

`orch integrate` is explicitly opt-in, idempotent, reversible, and separate from `make install` and `orch init`:

```bash
orch integrate              # Interactive selection of detected providers
orch integrate claude       # Add Claude Code integration / managed section
orch integrate codex        # Add Codex CLI integration
orch integrate gemini       # Add Gemini CLI integration
orch integrate --dry-run    # Preview diff without modifying files
orch integrate --remove     # Remove only AI Tactics-owned sections/files
```

- **Never blindly overwrite** `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `Makefile`, or existing docs.
- **Managed sections:** When adding references to an existing instruction file, insert only a clearly bounded block (`<!-- ai-tactics:begin -->` ... `<!-- ai-tactics:end -->`), preview the unified diff, and track its hash in `.tactics/manifest.json`. `--remove` removes only the owned block and preserves all surrounding user edits.
- **Dedicated skill files:** Prefer provider-supported dedicated skill files (e.g., provider-neutral `SKILL.md` template) where verified; provide manual setup instructions for unsupported environments. Skills cover natural-language workflows such as:
  - *"Initialize AI Tactics for this project."*
  - *"Update my coding preferences."*
  - *"Regenerate the project harness."*
  - *"Apply my personal development preset."*
  - *"Review this implementation using AI Tactics."*

### 15.2 Agent-Native Machine Contract & Recursion Prevention

All agent-facing commands support `--json` and `--non-interactive`.

**Standard JSON Output Envelope (`schema_version = 1`):**

```json
{
  "schema_version": 1,
  "command": "validate",
  "ok": true,
  "exit_code": 0,
  "run_id": null,
  "status": "valid",
  "phase": null,
  "requires_human_action": false,
  "error": null,
  "next_actions": ["Run 'orch regenerate --dry-run' to preview harness updates."],
  "data": {
    "profile_valid": true,
    "warnings": []
  }
}
```

**Error JSON Envelope:**

```json
{
  "schema_version": 1,
  "command": "init",
  "ok": false,
  "exit_code": 2,
  "run_id": null,
  "status": "error",
  "phase": "init",
  "requires_human_action": true,
  "error": {
    "code": "NON_INTERACTIVE_MODE_REQUIRED",
    "message": "Non-interactive init requires --defaults or --preset <name>."
  },
  "next_actions": ["Re-run with 'orch init --defaults --non-interactive'."],
  "data": {}
}
```

**Recursion & Privilege Prevention:**
- Worker sessions spawned by `orch` must never recursively invoke `orch run`, `orch approve`, `orch reject`, or `orch resume`.
- Prevention is enforced via execution permissions and CLI runtime guards (environment markers alone are insufficient as a security boundary).
- An external AI agent invoking `orch` never inherits human-only approval, merge, push, or deployment permissions.

---

## 16. Provider Abstraction & Personal Roster

### 16.1 Supported Providers

AI Tactics maintains a provider-agnostic adapter layer targeting:
- Claude Code (`claude`)
- Codex CLI (`codex`)
- Gemini CLI (`gemini`)
- Antigravity CLI (`agy`)
- Custom user-defined CLI adapters

Before relying on any provider's CLI flags, read-only permissions, model selection, session isolation, or completion events, those capabilities must be verified against official documentation and local `--help`/probe output and recorded with tested versions. Unverified capabilities are explicitly labeled and restricted (e.g., a tool without verified read-only enforcement is excluded from independent review roles).

### 16.2 Personal Configuration Examples

**`~/.config/orch/providers.toml` (`schema_version = 1`):**

```toml
schema_version = 1

[providers.claude]
enabled = true
executable = "claude"

[providers.claude.bindings.local-strong]
model_tier = "strong"
extra_args = []

[providers.claude.bindings.local-standard]
model_tier = "standard"
extra_args = []

[providers.codex]
enabled = true
executable = "codex"

[providers.codex.bindings.local-debug]
model_tier = "strong"
extra_args = []
```

**`~/.config/orch/roster.toml` (`schema_version = 3` — Single-Tool Example):**

```toml
schema_version = 3

[profiles.deep]
tool = "claude"
binding = "local-strong"
tier = "strong"
quota = "main"

[profiles.daily]
tool = "claude"
binding = "local-standard"
tier = "standard"
quota = "main"

[quotas.main]
max_calls_per_run = 12

[roles]
planner = ["deep"]
implementer = ["daily"]
debugger = ["deep"]
correctness = ["deep"]
reliability = ["deep"]
```

**`~/.config/orch/roster.toml` (Mixed-Provider Example — Conserving Codex Quota):**

```toml
schema_version = 3

[profiles.deep]
tool = "claude"
binding = "local-strong"
tier = "strong"
quota = "main"

[profiles.daily]
tool = "agy"
binding = "local-gemini"
tier = "standard"
quota = "daily"

[profiles.reserve]
tool = "codex"
binding = "local-debug"
tier = "strong"
quota = "reserve"

[quotas.main]
max_calls_per_run = 10

[quotas.daily]
max_calls_per_run = 4

[quotas.reserve]
max_calls_per_run = 1

[roles]
planner = ["deep"]
implementer = ["daily"]
debugger = ["reserve"]
correctness = ["deep"]
reliability = ["deep"]
```

In this mixed setup, `codex` is reserved for `debugger` only; if no test fails repeatedly, Codex calls remain `0`. Assigning `reliability = ["reserve"]` uses Codex on every review cycle and requires increasing `quotas.reserve.max_calls_per_run`; `orch doctor` warns about insufficient budgets and shared quota groups.

---

## 17. Tactical Multi-Agent Orchestration (Milestone 4)

### 17.1 Positions, Roles, and Authority

| Position | Role ID | Preferred Tier | Responsibility & Authority |
|---|---|---|---|
| **Manager** | `human` | Human | Set constraints, resolve conflicts, grant exceptions, final commit approval |
| **Playmaker** | `planner` | `strong` | Read-only. Break task into verifiable acceptance criteria and open questions; cannot alter protected paths or checks |
| **Forward** | `implementer` | `standard` | Scoped implementation, adding new tests, ordinary error & review fixes |
| **Substitute** | `debugger` | `strong` | Optional targeted debugging on repeated identical test failures |
| **Goalkeeper** | `validator` | Deterministic | Enforce path scope & existing-test integrity, run check commands, freeze candidate Git tree |
| **Left Center Back** | `correctness` | `strong` | Read-only review: requirements, algorithms, edge cases, regressions, missing tests |
| **Right Center Back** | `reliability` | `strong` | Read-only review: failure recovery, data integrity, permissions, concurrency, resource lifetimes |

Both Center Backs review the entire change and may independently block on any critical issue even outside their primary focus. Additional custom reviewer slots may be added in `orchestrator.toml` with unique IDs and matching role entries in `roster.toml`.

### 17.2 Review Formations & Diversity Policies

- **Recommended default formation:** `double_center_back` (2 independent reviewers: `correctness` and `reliability`), even when the developer only has a single AI tool (4 separate sessions: planner, implementer, reviewer A, reviewer B).
- **Configurable review policies:** Users may explicitly configure additional reviewers (`>= 3`) or a **reduced-assurance workflow** (`single_reviewer` or `checks_only`) in `.tactics/profile.json` and `orchestrator.toml`. Reduced-assurance configurations are prominently labeled in `orch doctor`, `orch show`, and approval prompts.
- **No silent slot removal:** Once a formation is configured, `orch` never silently drops a reviewer slot due to missing candidates, quota exhaustion, or provider errors.
- **Diversity policies:**
  - `session`: Requires isolated fresh sessions only.
  - `prefer_distinct` (default): Prefers verified distinct underlying models across reviewer slots; falls back to the same model in separate sessions with an explicit warning if distinct models are unavailable.
  - `require_distinct`: Requires verified distinct underlying models for every reviewer slot; rejects unverified model identities and fails during preparation if unsatisfied.
- **Limits of independence:** Two sessions of the same model may share blind spots, and distinct models do not guarantee statistical independence. Approval summaries display session isolation status, reported model ID (or `unverified`), tool, and shared quota group.

### 17.3 Project Execution Policy (`orchestrator.toml`, `schema_version = 3`)

```toml
schema_version = 3

[review]
diversity = "prefer_distinct"

[[review.slots]]
id = "correctness"
focus = "requirements, edge cases, regressions, test coverage"

[[review.slots]]
id = "reliability"
focus = "failure recovery, data integrity, permissions, concurrency, resource lifetimes"

[setup]
commands = []

[checks]
commands = [["go", "build", "./..."], ["go", "test", "-json", "./..."]]
timeout_seconds = 600

[paths]
allowed = ["src/**", "tests/**"]
protected = ["orchestrator.toml", ".tactics/profile.json", "AGENTS.md", "CLAUDE.md", "GEMINI.md", "Makefile", ".github/**", "go.mod", "go.sum"]
existing_tests = ["**/*_test.go", "tests/**"]

[limits]
max_fix_cycles = 2
max_debugger_calls = 1
repeat_failures = 2
agent_timeout_seconds = 1800
```

*Note:* When `.tactics/profile.json` is present, `orchestrator.toml` values such as `limits.max_fix_cycles` and `[[review.slots]]` count are cross-validated against `profile.json` by `orch validate`. Commands always execute as argument arrays with `shell=False`.

### 17.4 Tactical Orchestration Workflow

```mermaid
flowchart TD
    Prep["1. Preparing (Pin commit, config, roster, external worktree orch/<id>)"] --> Plan["2. Planning (Playmaker, read-only)"]
    Plan -->|"Open questions"| PausedQ["Paused: Await Human Answers"]
    PausedQ -->|"orch resume"| Plan
    Plan --> Impl["3. Implementing (Forward, scoped worktree)"]
    Impl --> Val["4. Validating (Goalkeeper: scope, tests, checks on clean tree copy)"]

    Val -->|"Scope/test/check fail + budget left"| Esc{"Same check & test ID failed N times?"}
    Esc -->|"Yes & debugger configured"| Debug["Substitute (Debugger)"]
    Esc -->|"No"| Impl
    Debug --> Val
    Val -->|"Fail + budget exhausted"| Failed["Failed (Terminal)"]

    Val -->|"Pass: Freeze verified tree"| RevA["5a. Center Back A (Fresh read-only copy & session)"]
    RevA --> RevB["5b. Center Back B (Fresh read-only copy & session)"]
    RevB --> Judge{"6. Deterministic Decision Engine"}

    Judge -->|"Missing/malformed/reused session"| PausedR["Paused (Preserve valid reviews; retry missing slot)"]
    Judge -->|"Conflicting requirements"| PausedC["Paused (Human resolves conflict)"]
    Judge -->|"Any high finding + fix budget left"| Impl
    Judge -->|"Any high finding + budget exhausted"| Blocked["Blocked: Require per-finding human exception"]
    Judge -->|"All valid & zero high findings"| WaitApp["Awaiting Approval (Exit 3)"]

    WaitApp -->|"orch approve"| Commit["Verify tree & expected ref -> Commit to orch/<id>"]
    WaitApp -->|"orch reject"| Rejected["Rejected (Preserve workspace)"]
    Blocked -->|"orch approve --accept-finding ..."| Commit
```

### 17.5 Independent Review Contract

- **Identical validated inputs:** Each reviewer receives the original task, human-confirmed constraints, acceptance criteria, base commit, identical candidate tree/diff, automated check results, and its own focus prompt.
- **Strict isolation:** Reviewers must not receive planner rationale, implementer commentary, other reviewers' findings, or prior review logs. Each runs in a fresh session against a separate read-only copy with shared memory, session resume, and cross-artifact access blocked. If isolation cannot be verified, the review is not marked independently complete.
- **Sequential default:** Reviews run sequentially by default; no code changes occur until all configured reviewers complete.
- **Invalidation:** Any edit to code or acceptance criteria invalidates all prior check and review results; the full check and review cycle restarts on the new tree.

### 17.6 Decision Precedence Table

Rules are evaluated top-to-bottom; the first matching rule applies. Unresolved findings persist across pause/resume.

| Priority | Condition | Action |
|---|---|---|
| 1 | Scope violation, check failure, or snapshot mismatch | Block approval. Code/check failure triggers bounded fix; snapshot mismatch halts immediately |
| 2 | Any missing review, persistent malformed output, or reused session | Transition to `paused`. Preserve valid reviews; retry only missing/invalid slots on unchanged input |
| 3 | Conflicting required changes between reviewers | Transition to `paused`. Present both evidences for human resolution |
| 4 | One or more `high` findings with fix budget remaining | Combine all review findings into a single fix cycle |
| 5 | One or more `high` findings with fix budget exhausted | Block standard approval. Allow commit only with explicit per-finding `--accept-finding <slot>:<id>` and recorded reason |
| 6 | All configured reviews valid and zero `high` findings | Transition to `awaiting_approval` (display `med`, record `nit`) |

### 17.7 Handoff Schemas

Every artifact is tagged with `run_id`, `attempt`, `role_id`, `session_id`, `profile`, reported `model` (or `unverified`), `base_commit`, `candidate_tree`, and `input_version`. Stale or mismatched artifacts are rejected.

**`plan.json`:**

```json
{
  "steps": ["Distinguish request cancellation from cache errors"],
  "criteria": [
    {
      "id": "AC1",
      "expected": "Cancelled requests do not start a database query",
      "check": "TestCancelledRequest"
    }
  ],
  "questions": []
}
```

**`reviews/reliability.json`:**

```json
{
  "findings": [
    {
      "id": "R1",
      "severity": "high",
      "criterion": "AC1",
      "file": "src/cache.go",
      "line": 42,
      "evidence": "Cancellation error is handled as a cache miss and triggers a DB query.",
      "required_change": "Return early on context cancellation without querying the DB.",
      "verification": "Send a cancelled request and assert DB query count is 0."
    }
  ]
}
```

- `high` requires file location, evidence, `required_change`, and `verification` (`criterion` may be `null`).
- Malformed responses are retried at most once within quota; repeated failure transitions to `paused`.
- Combined feedback passed to the implementer is capped at 12 KiB while preserving every `high` finding ID and file reference.

### 17.8 Budgets, Escalation, and Failure Classification

- **Default budget:** 1 initial implementation + 2 fix cycles. Combined multi-reviewer feedback consumes 1 fix cycle. Review calls are tracked separately from fix cycles under quota groups.
- **Debugger escalation:** Triggered only when the exact same check command array and stable test ID fail `repeat_failures` (default 2) consecutive times, within remaining fix budget and `max_debugger_calls` (default 1). If no debugger is configured, the implementer continues. Unknown test IDs, distinct failures, scope violations, review findings, auth errors, and timeouts never trigger debugger substitution.
- **Atomic quota reservation:** Quota counters are reserved atomically before launching a provider. Auth failures, timeouts, and user interrupts do not consume fix cycles, but already-started call records are retained. Resuming a run never resets quotas.

### 17.9 Isolation, Snapshot Integrity, and Approval

- Reject dirty working trees by default unless `--from-head` is explicitly passed (which excludes uncommitted changes). Never modify the user's original branch, index, or working files.
- Create an external Git worktree on branch `orch/<id>`. Build candidate trees via a temporary Git index, checking additions, edits, renames, deletions, and file modes. Symlink and submodule modifications are blocked in v0.5.
- Run setup and check commands on a clean copy of the candidate tree. Halt if setup/checks mutate tracked source files.
- Before committing on `orch approve`, verify that candidate tree, validated tree, and every reviewed tree match identically, all required review slots are complete, and the target ref `orch/<id>` still points to the expected commit.
- Persist `run.json` atomically under a per-run lock. On crash recovery, compare the last completed stage and commit ID against Git refs to prevent double charging, duplicate commits, or silent state loss.

---

## 18. Permissions, Security, and Failure Handling

### 18.1 Security Controls

- **Command execution:** Always use argument arrays with `shell=False`. Pass an explicit environment variable allowlist. Run child CLIs in dedicated process groups and terminate the entire group on timeout or cancellation.
- **Secret hygiene:** Exclude `.env*` files from scanner content reads, AI prompts, diffs, snapshots, and reviews. Redact detected secrets before writing logs. Keep credentials and private paths out of committed project files and portable presets.
- **Filesystem safety:** Refuse symlink destinations for installation, configuration, and artifact writes. Validate every generated path against strict allowlists.
- **Protected paths & tests:** Protected paths always take precedence over `allowed` globs. Existing tests cannot be modified, deleted, or renamed unless explicitly pre-approved by the human before the run; adding new tests is permitted.
- **Worktree caveat:** Git worktrees are not OS sandboxes. Only run `orch` checks on trusted repositories.

### 18.2 Failure Handling & Recovery

- **Typed failure categories:** `input_error`, `schema_error`, `policy_violation`, `provider_auth_error`, `provider_quota_exhausted`, `provider_timeout`, `provider_malformed_output`, `check_failed`, `snapshot_mismatch`, `conflict_detected`, `interrupted`.
- **No silent degradation:** Never swallow cancellations, infrastructure failures, or check failures. Never silently switch providers or weaken configured policies.
- **Recovery:** Interrupted harness writes roll back atomically. Interrupted orchestration runs resume from `run.json` without resetting budgets or duplicating commits.

---

## 19. Observability and Optimization (Milestone 5)

Milestone 5 adds local-only observability stored under `~/.local/state/orch/<repo-id>/history.jsonl`:

- **Execution history:** Run outcomes, durations, phases, and fix cycle counts.
- **Provider usage statistics:** Calls per role, reported tokens (only where reported by the provider; never fabricated), quota exhaustion events.
- **Review effectiveness:** Unique findings per reviewer, overlapping findings, human-confirmed false positives (unjudged findings excluded from false-positive rates), and marginal defect catch rate vs. cost of additional reviewers.
- **Human intervention metrics:** Pause reasons, human decision turnaround, exception grants.
- **Workflow comparison & reports:** `orch history` and `orch report` compare formations, providers, and profiles across runs (human-readable and `--json`).

---

## 20. Testing Strategy

All automated tests run via `make test` using Python's `unittest` with **zero network access, zero paid AI calls, and zero real credentials**, using fake CLIs, disposable Git repositories, and temporary `HOME`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME`, and `PREFIX` directories.

### Required Test Coverage

1. **Quality & Architecture Gates (`make check`):** 40-line function boundary tests (39/40/41 lines, stacked/multiline decorators, async methods, nested functions, comments/blank lines) and Clean Architecture forbidden-import / cycle tests (including deliberately invalid fixtures).
2. **Installation & Packaging:** `make install`, upgrade, `make uninstall`, custom `PREFIX` with spaces, collision/symlink refusal, relocatability after moving source checkout.
3. **Project Scanner:** Detection across C, C++, Python, Go, Rust, JS/TS, Makefile; subdirectory Git root resolution; read-only guarantee; `.env*` exclusion; explicit uncertainty reporting.
4. **Interview & Defaults:** Recommended defaults, conditional follow-ups, skip/back/edit navigation, cancellation draft & resumption, partial section update (`orch interview --section`), non-interactive fail-fast.
5. **Profile & Config Validation:** Strict JSON schema validation, invalid/contradictory profiles, `profile.json` vs `orchestrator.toml` cross-validation, configuration precedence, schema migration errors.
6. **Presets:** Save/list/show/export/import, portability stripping (no paths/secrets/provider bindings), re-scan on apply to a different repository.
7. **Harness Generation (Offline & Fake AI):** Offline deterministic generation, fake AI CLI structured request/response, malformed AI JSON rejection, unsafe path traversal/symlink/oversized response rejection, mandatory policy block preservation.
8. **Regeneration, Integration & Rollback:** Existing instruction preservation (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`), managed section idempotent update & `--remove`, manual edit detection via manifest hashes, repeated `orch init`, atomic rollback on simulated mid-write failure, `--dry-run` zero-side-effect guarantee.
9. **Agent-Native CLI:** Versioned `--json` success and error envelopes, stdout/stderr separation, exit codes, non-interactive guarantees, recursive orchestration refusal.
10. **Tactical Orchestration:** Single-tool & mixed-provider assignment, shared quotas, model diversity (`session`, `prefer_distinct`, `require_distinct`), reviewer isolation (seeded marker in A invisible to B and vice versa), independent blocking, duplicate finding deduplication, missing review pause & targeted `orch review`, invalidation after edit, repeated vs. unrelated test failure escalation, auth/timeout non-escalation, protected path & existing-test protection, snapshot tampering, ref movement, approval exceptions, concurrent resume, crash/commit recovery, and orphan process-group cleanup.

---

## 21. Development Roadmap & Acceptance Criteria

### Milestone 1 — Foundation
- **Scope:** Python package layout (`src/ai_tactics/`), Makefile & relocatable installation, `orch` CLI entry point, configuration loading & validation (`config show/validate`, `roster`, `providers`), read-only project scanner, provider detection, `orch doctor`, automated quality gate (`scripts/check_quality.py`), and Clean Architecture import tests.
- **Acceptance Criteria:**
  - `make install PREFIX=<tmp>` succeeds offline; `orch --help`, `orch --version`, and `orch doctor` pass after removing the source checkout.
  - `make check` and `make test` pass offline, catching 41-line function fixtures and forbidden-import fixtures.
  - Scanner accurately detects all supported ecosystems without executing project code or reading `.env*`.

### Milestone 2 — Personalized Harness Builder (Offline)
- **Scope:** Python interview engine (categories A–G, conditional questions, navigation, draft resume), initialization modes (`--defaults`, `--interview`, `--preset`, `--manual`, TTY menu), JSON profile schema & validator, preset management (`save/list/show/export/import`), offline deterministic template renderer, `.tactics/manifest.json`, diff preview, atomic writes with rollback, `orch validate`, `orch interview --section`, and `orch regenerate --offline`.
- **Acceptance Criteria:**
  - `orch init --defaults --offline` and `orch init --interview` produce valid `.tactics/profile.json`, `.tactics/manifest.json`, and a usable `.tactics/harness.md` with zero network/AI calls.
  - Contradictory profiles are rejected with typed errors; manual edits to generated artifacts are detected on regeneration; simulated mid-write failures roll back cleanly.
  - Presets exported from one project apply cleanly to a different project after re-scanning.

### Milestone 3 — AI-Assisted Harness Generation & Integrations *(First Product Release)*
- **Scope:** Verified AI CLI adapters (starting with fake CLI tests, then locally verified adapters), structured generation request/response contracts, untrusted-output validation (allowlists, size bounds, mandatory policy blocks), file-by-file diff approval, `orch regenerate` with AI, `orch integrate` (`claude`, `codex`, `gemini`, `--dry-run`, `--remove`), provider-neutral `SKILL.md`, and full `--json` / `--non-interactive` contracts.
- **Acceptance Criteria:**
  - Fake AI CLI end-to-end tests verify valid generation, malformed response rejection, and path-traversal/symlink/oversized rejection.
  - `orch integrate` updates managed sections idempotently without disturbing user content, and `--remove` restores files cleanly.
  - Verified adapter capabilities and tested CLI versions are documented; unverified adapters are isolated and labeled.
  - Milestones 1–3 deliver a complete, independently usable Personalized AI Harness Builder.

### Milestone 4 — Tactical Multi-Agent Orchestration
- **Scope:** Role assignment, diversity policies, deterministic state machine (`run`, `status`, `show`, `resume`, `review`, `approve`, `reject`, `clean`), Git worktree & tree snapshot isolation, automated Goalkeeper checks, independent Center Back review sessions, budgets & debugger escalation, failure classification, durable `run.json` + locks, human approval & per-finding exceptions, crash recovery, and recursion prevention.
- **Acceptance Criteria:**
  - All orchestration acceptance tests pass offline with fake CLIs: single-tool 4-session execution, seeded-marker bidirectional reviewer isolation, independent blocking, single combined fix cycle, targeted missing-review resume, full invalidation on edit, non-bypassable protected paths/tests/checks/ref-movement, and crash/commit recovery.
  - Real-provider validation (where tools are locally available) compares at least 3 tasks from a common base commit across available single/mixed setups; unavailable combinations are explicitly marked unverified.

### Milestone 5 — Observability and Optimization
- **Scope:** Local `history.jsonl` recording, `orch history`, `orch report`, provider usage & token summaries (reported only), review effectiveness & false-positive tracking, human intervention metrics, and cross-run workflow comparison.
- **Acceptance Criteria:**
  - Completed runs append structured metrics without leaking secrets; `orch report --json` computes accurate unique vs. duplicate finding rates and excludes unjudged findings from false-positive calculations.

---

## 22. Open Decisions & Assumptions

### Confirmed Requirements
- Local-first Python 3.11+ standard-library-first architecture; no mandatory cloud/DB/API keys.
- Two-pillar product: independently usable Harness Builder (M1–M3) + Tactical Orchestrator (M4) + Observability (M5).
- Strict internal engineering rules (40-line limit, Clean Architecture) decoupled from user-configurable generated project rules.
- Python owns all file writes, validation, transitions, budgets, and human approval.

### Proposed Defaults (Subject to Maintainer Confirmation)
- Default installation prefix: `~/.local/bin/orch`.
- Default harness directory: `.tactics/` with `profile.json`, `manifest.json`, and modular Markdown files.
- Default orchestration formation: `double_center_back` (2 independent reviewers), 1 implementation + 2 fix cycles, `prefer_distinct` diversity.
- Managed section delimiters: `<!-- ai-tactics:begin -->` and `<!-- ai-tactics:end -->`.

### Open Decisions Requiring Maintainer Confirmation
1. **Final CLI binary & distribution name:** Confirm whether `orch` has naming collisions in target ecosystems or should have an alternative/alias.
2. **Open-source license & copyright holder:** To be chosen by the maintainer prior to public release.
3. **Concrete provider CLI flags & isolation capabilities:** Exact non-interactive flags, read-only enforcement, session isolation flags, and model-reporting behavior for Claude Code, Codex CLI, Gemini CLI, and Antigravity CLI must be empirically verified on target versions during Milestone 3/4.
4. **Legacy preview commands (`orch prompt`, `orch check`):** Confirm whether standalone manual prompt/check subcommands should be retained as optional conveniences or retired now that Milestones 1–3 focus on the Harness Builder.
5. **Orchestration `max_fix_cycles` representation:** Confirm whether `orchestrator.toml` should omit `max_fix_cycles` when `.tactics/profile.json` is present (strict zero-duplication) or allow explicit matching/validated override for standalone `orchestrator.toml` usage.
