# AI Tactics (`orch`)

> *"Your agents. Your rules. Your tactics."*

AI Tactics is a local-first, provider-agnostic developer tool for:

1. **Personalized AI Harness Builder** — Deterministic read-only repository scanning, a Python-based interactive interview, versioned JSON profiles, portable presets, offline deterministic templates, AI-assisted harness generation with strict untrusted-output validation, and opt-in reversible agent integrations.
2. **Tactical Multi-Agent Orchestrator** — Role-based multi-agent workflows (Playmaker, Forward, Substitute, independent Center Back reviewers, Goalkeeper validation) with Git worktree isolation, atomic quota reservation, crash-safe 2-phase commit approval, and local observability.

The Harness Builder is independently usable without enabling the Tactical Orchestrator.

---

## Requirements

- Python 3.11+ (standard library only; zero mandatory third-party runtime dependencies)
- Git (for repository scanning, worktree isolation, and orchestration)
- Primary targets: Linux and WSL2 (macOS where practical)

---

## Quick Start

### Install locally (no `sudo`, no network)

```bash
git clone <repository-url>
cd ai-tactics
make install
```

By default `orch` installs to `~/.local/bin/orch` (override with `make install PREFIX=/custom/path`). The installed CLI is self-contained and continues to work even if you move or delete the source checkout.

### 1. Build a Personalized Harness (Offline)

```bash
cd /path/to/your-project
orch doctor
orch init --defaults --offline
orch validate
```

Or run the interactive Python interview:

```bash
orch init --interview --offline
```

### 2. Optional Agent Integrations

```bash
orch integrate claude --dry-run
orch integrate claude
orch integrate skill
# Reversible removal of AI Tactics-owned sections only:
orch integrate claude --remove
```

### 3. Tactical Multi-Agent Orchestration & Observability

Tactical orchestration requires a clean Git working tree (or `--from-head`), a committed `orchestrator.toml` (`schema_version = 3`), and a personal `~/.config/orch/roster.toml`:

```bash
# 1. Create orchestrator.toml in the repo root (see SPEC.md Section 17.3) and commit it:
git add orchestrator.toml && git commit -m "Add orchestrator.toml"

# 2. Initialize your personal roster:
orch roster init --tool claude

# 3. Run, inspect, approve, and analyze:
orch run --task "Implement bounded retry helper"
orch status
orch show <run-id>
orch approve <run-id> -m "Verified tests and independent reviews"
orch history
orch history judge <run-id> correctness:C1 --verdict valid
orch report --compare
```

---

## CLI Command Summary

| Command | Purpose |
|---|---|
| `orch doctor` | Check Python, Git, providers, configs, and repository health |
| `orch providers` | List detected local AI CLIs and capability status |
| `orch config show \| validate` | Inspect or validate effective configuration |
| `orch roster [init]` | Inspect or initialize `~/.config/orch/roster.toml` |
| `orch init [--defaults\|--interview\|--preset\|--manual]` | Scan repository, build `.tactics/profile.json`, and generate harness |
| `orch interview [--section <name>]` | Run full or single-section interactive interview |
| `orch validate` | Validate `profile.json`, `orchestrator.toml`, cross-file rules, and manifest |
| `orch preset save\|list\|show\|export\|import` | Manage portable preference presets in `~/.config/orch/presets/` |
| `orch regenerate [--offline\|--provider <name>]` | Re-render derived harness artifacts while detecting manual edits |
| `orch integrate [claude\|codex\|gemini\|skill]` | Install or `--remove` opt-in managed instruction sections or `SKILL.md` |
| `orch run --task "..." \| -f <file>` | Run tactical workflow in an isolated external Git worktree |
| `orch status` / `orch show <id>` | List or inspect orchestration runs |
| `orch resume <id> [-m "..."]` | Resume paused run or send human clarification |
| `orch review <id>` | Retry missing/invalid reviewer slots on unchanged verified tree |
| `orch approve <id> -m "..."` | Verify snapshot/ref integrity and commit verified tree to `orch/<id>` |
| `orch reject <id> -m "..."` | Mark run rejected while preserving worktree |
| `orch clean <id>` | Remove worktree for finished run |
| `orch history [--limit N] [--status ...]` | Inspect local `history.jsonl` execution log |
| `orch history judge <id> <slot>:<fid> --verdict ...` | Record human-confirmed `valid` or `false_positive` finding verdict |
| `orch report [--compare]` | Compute commit rate, reviewer effectiveness, and workflow comparisons |

All commands support `--json` (single versioned envelope on `stdout`, diagnostics on `stderr`), `--non-interactive`, and `--dry-run` where applicable.

---

## Architecture

AI Tactics follows strict Clean Architecture under `src/ai_tactics/` with inward-only dependencies enforced by automated tests:

- `domain/` — Pure models, validation, interview definitions, prompt/response rules, orchestration policies, and observability metrics (zero I/O).
- `application/` — Use cases and narrow `typing.Protocol` ports.
- `adapters/` — Read-only project scanner, Git worktrees, atomic rollback storage, TOML/JSON/JSONL persistence, subprocess execution, and provider adapters.
- `cli/` — Argument parsing, interactive terminal UI, text/`--json` rendering, and exit code mapping.
- `bootstrap.py` & `__main__.py` — Composition root and entry point.

---

## Provider Capability Verification Matrix

Capabilities below distinguish **locally probed CLI flags** from **unverified live end-to-end execution**. Automated tests use offline fake CLIs and never make live model calls.

| Provider | Tested Local Version | Probed CLI Flags | Live E2E Harness & Orchestration |
|---|---|---|---|
| **Claude Code (`claude`)** | `2.1.358` (`--help` probed) | `--tools` / `--allowedTools`, `-p --output-format json` | **Unverified** (offline fake-CLI tested only) |
| **Codex CLI (`codex`)** | `codex-cli 0.180.0` (`--help` probed) | `exec -s read-only`, `exec --json` | **Unverified** (offline fake-CLI tested only) |
| **Gemini CLI (`gemini`)** | Not installed locally | **Unverified** (excluded from `correctness`/`reliability` review roles) | **Unverified** |
| **Antigravity CLI (`agy`)** | Not installed locally | **Unverified** (excluded from `correctness`/`reliability` review roles) | **Unverified** |
| **Custom Executables** | User-supplied | Current adapter treats resolvable non-built-in executables on `PATH` as custom/test adapters without independent read-only verification | User-verified |

---

## Development & Verification

```bash
make quality   # Enforce 40-line hard limit per Python function
make check     # Run quality gate + Clean Architecture boundary tests
make test      # Run quality gate + full offline unittest suite
make clean     # Remove build/cache artifacts
```

---

## Known Limitations

- Live end-to-end execution against real `claude`, `codex`, `gemini`, and `agy` CLIs has not been verified; offline tests use fake CLIs only.
- Built-in providers without verified read-only enforcement (`gemini`, `agy`) are excluded from independent review roles (`correctness`, `reliability`).
- Real provider token usage capture (from live CLI responses) and extended §19 phase-duration / human-turnaround / per-role call metrics are not yet collected; `reported_tokens` remains `null` / `not reported` until a provider adapter reports actual usage (never fabricated).

---

## License

This project is licensed under the [MIT License](LICENSE).
