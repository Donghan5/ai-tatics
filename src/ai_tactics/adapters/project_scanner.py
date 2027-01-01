"""Deterministic, read-only project scanner supporting 8 ecosystems."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ai_tactics.adapters.subprocess_runner import SubprocessResult, run_safe_command
from ai_tactics.domain.scan import Confidence, DetectedFact, ProjectScanReport, VcsInfo

SKIP_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "target",
    "build",
    "dist",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
})

INSTRUCTION_FILES: tuple[str, ...] = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".github/copilot-instructions.md",
)

CONFIG_FILES: tuple[str, ...] = (
    "orchestrator.toml",
    ".tactics/profile.json",
    ".tactics/manifest.json",
)

EXT_TO_LANG: dict[str, str] = {
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".py": "python",
    ".go": "go",
    ".rs": "rust",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}


def _run_git_readonly(cwd: Path, args: list[str]) -> SubprocessResult:
    cmd = [
        "git",
        "--no-optional-locks",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.autocrlf=false",
        "-c",
        "filter.lfs.smudge=",
        "-c",
        "filter.lfs.clean=",
        "-c",
        "filter.lfs.process=",
        "-C",
        str(cwd),
        *args,
    ]
    return run_safe_command(cmd, timeout_seconds=5.0, extra_env={"LC_ALL": "C"})


def _check_dirty_safely(root_path: Path) -> tuple[bool | None, str | None]:
    filters = _run_git_readonly(root_path, ["config", "--name-only", "--get-regexp", r"^filter\."])
    if filters.returncode == 0 and filters.stdout.strip():
        return None, "Repository configures Git filter drivers; dirty status skipped to stay strictly read-only."
    porcelain = _run_git_readonly(
        root_path,
        ["status", "--porcelain", "--ignore-submodules=all", "--untracked-files=normal", "--", ".", ":!.env*"],
    )
    if porcelain.returncode != 0:
        return None, "Git status probe failed; dirty status could not be determined."
    return bool(porcelain.stdout.strip()), None


def _detect_vcs(working_dir: Path) -> tuple[VcsInfo, str | None]:
    top = _run_git_readonly(working_dir, ["rev-parse", "--show-toplevel"])
    if top.error:
        return VcsInfo(False, None, None, None, None, f"git probe error: {top.error}"), None
    if top.returncode != 0:
        if "not a git repository" in top.stderr.lower():
            return VcsInfo(False, None, None, None, None, None), None
        msg = top.stderr.strip() or f"git exited with code {top.returncode}"
        return VcsInfo(False, None, None, None, None, msg), None
    root = top.stdout.strip()
    root_path = Path(root)
    cur = _run_git_readonly(root_path, ["symbolic-ref", "--short", "HEAD"])
    current_branch = cur.stdout.strip() if cur.returncode == 0 and cur.stdout.strip() else None
    default_res = _run_git_readonly(root_path, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    default_branch = (
        default_res.stdout.strip().removeprefix("origin/")
        if default_res.returncode == 0 and default_res.stdout.strip()
        else None
    )
    is_dirty, dirty_note = _check_dirty_safely(root_path)
    return VcsInfo(True, root, default_branch, is_dirty, current_branch, None), dirty_note


def _is_secret_name(name: str) -> bool:
    return name.startswith(".env")


def _collect_relative_files(
    root: Path, max_files: int = 2000
) -> tuple[list[str], bool, list[str]]:
    collected: list[str] = []
    errors: list[str] = []
    truncated = False

    def on_error(exc: OSError) -> None:
        errors.append(f"Directory scan error: {exc}")

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not _is_secret_name(d))
        rel_dir = Path(dirpath).relative_to(root)
        for filename in sorted(filenames):
            if _is_secret_name(filename):
                continue
            rel = str(rel_dir / filename) if str(rel_dir) != "." else filename
            collected.append(rel.replace("\\", "/"))
            if len(collected) >= max_files:
                truncated = True
                return collected, truncated, errors
    return collected, truncated, errors


def _detect_languages(files: list[str]) -> tuple[DetectedFact, ...]:
    evidence_map: dict[str, list[str]] = {}
    for rel in files:
        lang = EXT_TO_LANG.get(Path(rel).suffix.lower())
        if lang:
            evidence_map.setdefault(lang, []).append(rel)
    if "cpp" in evidence_map and "c" in evidence_map:
        if not any(p.endswith(".c") for p in evidence_map["c"]):
            evidence_map.pop("c", None)
    return tuple(
        DetectedFact("language", lang, Confidence.HIGH, tuple(paths[:3]))
        for lang, paths in sorted(evidence_map.items())
    )


def _detect_source_globs(files: list[str]) -> tuple[DetectedFact, ...]:
    evidence_map: dict[str, list[str]] = {}
    for rel in files:
        path = Path(rel)
        if path.suffix.lower() not in EXT_TO_LANG or path.parts[0].startswith("."):
            continue
        glob = f"{path.parts[0]}/**" if len(path.parts) > 1 else f"*{path.suffix}"
        evidence_map.setdefault(glob, []).append(rel)
    return tuple(
        DetectedFact("source_glob", glob, Confidence.HIGH, tuple(paths[:3]))
        for glob, paths in sorted(evidence_map.items())
    )


def _read_optional_text(path: Path) -> tuple[str | None, str | None]:
    if path.is_symlink() or not path.is_file():
        return None, None
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Could not read {path.name}: {exc}"


def _parse_package_json(
    root: Path, uncertainties: list[str]
) -> tuple[dict[str, object], dict[str, object]] | None:
    text, err = _read_optional_text(root / "package.json")
    if err:
        uncertainties.append(err)
        return None
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        uncertainties.append(f"Malformed package.json: {exc}")
        return None
    if not isinstance(data, dict):
        uncertainties.append("Malformed package.json: expected a JSON object.")
        return None
    deps: dict[str, object] = {}
    for key in ("dependencies", "devDependencies"):
        val = data.get(key)
        if isinstance(val, dict):
            deps.update(val)
        elif val is not None:
            uncertainties.append(f"package.json '{key}' is not a JSON object.")
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    return deps, scripts


def _detect_js_details(
    root: Path,
    file_set: set[str],
    pkg_managers: list[DetectedFact],
    test_frameworks: list[DetectedFact],
    test_commands: list[DetectedFact],
    uncertainties: list[str],
) -> None:
    if "pnpm-lock.yaml" in file_set:
        pm, ev = "pnpm", "pnpm-lock.yaml"
    elif "yarn.lock" in file_set:
        pm, ev = "yarn", "yarn.lock"
    elif "bun.lockb" in file_set or "bun.lock" in file_set:
        pm, ev = "bun", "bun.lockb" if "bun.lockb" in file_set else "bun.lock"
    else:
        pm, ev = "npm", "package.json"
    conf = Confidence.HIGH if ev != "package.json" else Confidence.MEDIUM
    pkg_managers.append(DetectedFact("package_manager", pm, conf, (ev,)))
    parsed = _parse_package_json(root, uncertainties)
    if parsed is None:
        return
    deps, scripts = parsed
    if "vitest" in deps:
        test_frameworks.append(DetectedFact("test_framework", "vitest", Confidence.HIGH, ("package.json",)))
    if "jest" in deps:
        test_frameworks.append(DetectedFact("test_framework", "jest", Confidence.HIGH, ("package.json",)))
    if isinstance(scripts.get("test"), str):
        test_commands.append(DetectedFact("test_command", f"{pm} test", Confidence.HIGH, ("package.json",)))


def _detect_python_details(
    root: Path,
    file_set: set[str],
    pkg_managers: list[DetectedFact],
    test_frameworks: list[DetectedFact],
    test_commands: list[DetectedFact],
    uncertainties: list[str],
) -> None:
    if "uv.lock" in file_set:
        pkg_managers.append(DetectedFact("package_manager", "uv", Confidence.HIGH, ("uv.lock",)))
    elif "poetry.lock" in file_set:
        pkg_managers.append(DetectedFact("package_manager", "poetry", Confidence.HIGH, ("poetry.lock",)))
    elif "pyproject.toml" in file_set:
        pkg_managers.append(DetectedFact("package_manager", "pip", Confidence.MEDIUM, ("pyproject.toml",)))
    elif "requirements.txt" in file_set:
        pkg_managers.append(DetectedFact("package_manager", "pip", Confidence.MEDIUM, ("requirements.txt",)))
    text, err = _read_optional_text(root / "pyproject.toml")
    if err:
        uncertainties.append(err)
    pytest_ev = next((f for f in ("pytest.ini", "conftest.py") if f in file_set), None)
    if pytest_ev or (text and "pytest" in text):
        ev = pytest_ev or "pyproject.toml"
        test_frameworks.append(DetectedFact("test_framework", "pytest", Confidence.HIGH, (ev,)))
        test_commands.append(DetectedFact("test_command", "pytest", Confidence.HIGH, (ev,)))
    elif any(f.startswith("tests/test_") and f.endswith(".py") for f in file_set):
        test_frameworks.append(DetectedFact("test_framework", "unittest", Confidence.MEDIUM, ("tests/",)))
        test_commands.append(DetectedFact("test_command", "python3 -m unittest discover -s tests", Confidence.MEDIUM, ("tests/",)))
    elif any(f.startswith("test_") and f.endswith(".py") for f in file_set):
        test_frameworks.append(DetectedFact("test_framework", "unittest", Confidence.MEDIUM, ("test_*.py",)))
        test_commands.append(DetectedFact("test_command", "python3 -m unittest discover", Confidence.MEDIUM, ("test_*.py",)))


def _detect_ecosystems(
    root: Path, file_set: set[str], uncertainties: list[str]
) -> tuple[tuple[DetectedFact, ...], tuple[DetectedFact, ...], tuple[DetectedFact, ...], tuple[DetectedFact, ...]]:
    builds, pkgs, frameworks, commands = [], [], [], []
    if "Makefile" in file_set or "GNUmakefile" in file_set:
        mk = "Makefile" if "Makefile" in file_set else "GNUmakefile"
        builds.append(DetectedFact("build_system", "make", Confidence.HIGH, (mk,)))
        mk_text, _ = _read_optional_text(root / mk)
        if mk_text and re.search(r"^test\s*:", mk_text, re.MULTILINE):
            commands.append(DetectedFact("test_command", "make test", Confidence.HIGH, (mk,)))
    if "CMakeLists.txt" in file_set:
        builds.append(DetectedFact("build_system", "cmake", Confidence.HIGH, ("CMakeLists.txt",)))
        cm_text, _ = _read_optional_text(root / "CMakeLists.txt")
        if cm_text and ("enable_testing" in cm_text or "add_test" in cm_text):
            frameworks.append(DetectedFact("test_framework", "ctest", Confidence.HIGH, ("CMakeLists.txt",)))
    if "meson.build" in file_set:
        builds.append(DetectedFact("build_system", "meson", Confidence.HIGH, ("meson.build",)))
    if "go.mod" in file_set:
        builds.append(DetectedFact("build_system", "go", Confidence.HIGH, ("go.mod",)))
        pkgs.append(DetectedFact("package_manager", "go", Confidence.HIGH, ("go.mod",)))
        frameworks.append(DetectedFact("test_framework", "go test", Confidence.HIGH, ("go.mod",)))
        commands.append(DetectedFact("test_command", "go test ./...", Confidence.HIGH, ("go.mod",)))
    if "Cargo.toml" in file_set:
        builds.append(DetectedFact("build_system", "cargo", Confidence.HIGH, ("Cargo.toml",)))
        pkgs.append(DetectedFact("package_manager", "cargo", Confidence.HIGH, ("Cargo.toml",)))
        frameworks.append(DetectedFact("test_framework", "cargo test", Confidence.HIGH, ("Cargo.toml",)))
        commands.append(DetectedFact("test_command", "cargo test", Confidence.HIGH, ("Cargo.toml",)))
    py_marker = next((f for f in ("pyproject.toml", "setup.py", "requirements.txt", "pytest.ini", "conftest.py") if f in file_set), None)
    if py_marker:
        builds.append(DetectedFact("build_system", "python", Confidence.HIGH, (py_marker,)))
        _detect_python_details(root, file_set, pkgs, frameworks, commands, uncertainties)
    if "package.json" in file_set:
        builds.append(DetectedFact("build_system", "node", Confidence.HIGH, ("package.json",)))
        _detect_js_details(root, file_set, pkgs, frameworks, commands, uncertainties)
    return tuple(builds), tuple(pkgs), tuple(frameworks), tuple(commands)


def _detect_architecture(files: list[str]) -> tuple[DetectedFact, ...]:
    indicators: list[DetectedFact] = []
    dir_parts = {part for rel in files for part in Path(rel).parts[:-1]}
    if {"domain", "application", "adapters"}.issubset(dir_parts):
        indicators.append(
            DetectedFact("architecture", "clean", Confidence.HIGH, ("domain/", "application/", "adapters/"))
        )
    if any(f.startswith("cmd/") for f in files) and any(f.startswith("internal/") for f in files):
        indicators.append(
            DetectedFact("architecture", "standard_go_layout", Confidence.HIGH, ("cmd/", "internal/"))
        )
    if any(f.startswith("src/") for f in files) and any(f.startswith("tests/") for f in files):
        indicators.append(
            DetectedFact("architecture", "src_tests_layout", Confidence.MEDIUM, ("src/", "tests/"))
        )
    if any(f.startswith("packages/") for f in files):
        indicators.append(DetectedFact("architecture", "monorepo", Confidence.MEDIUM, ("packages/",)))
    return tuple(indicators)


class ProjectScannerAdapter:
    """Implements ProjectScannerPort deterministically and read-only."""

    def scan_directory(self, directory: str) -> ProjectScanReport:
        working = Path(directory).resolve()
        vcs, dirty_note = _detect_vcs(working)
        scan_root = Path(vcs.repo_root) if vcs.repo_root else working
        files, truncated, walk_errors = _collect_relative_files(scan_root)
        file_set = set(files)
        uncertainties: list[str] = list(walk_errors)
        if dirty_note:
            uncertainties.append(dirty_note)
        if truncated:
            uncertainties.append("Repository file scan reached 2000-file limit; results may be incomplete.")
        languages = _detect_languages(files)
        builds, pkgs, frameworks, commands = _detect_ecosystems(scan_root, file_set, uncertainties)
        arch = _detect_architecture(files)
        instructions = tuple(f for f in INSTRUCTION_FILES if f in file_set)
        configs = tuple(f for f in CONFIG_FILES if f in file_set)
        if not languages:
            uncertainties.append("No supported programming languages detected.")
        if not commands:
            uncertainties.append("No test command reliably inferred; provide an explicit command with '--check'.")
        if not arch:
            uncertainties.append("Project architecture could not be reliably inferred.")
        return ProjectScanReport(
            working_dir=str(working),
            vcs=vcs,
            languages=languages,
            build_systems=builds,
            package_managers=pkgs,
            test_frameworks=frameworks,
            test_commands=commands,
            architecture_indicators=arch,
            existing_instructions=instructions,
            existing_configs=configs,
            uncertainties=tuple(uncertainties),
            source_globs=_detect_source_globs(files),
        )
