#!/usr/bin/env python3
"""Standard-library quality checker enforcing the 40-line Python function limit."""

from __future__ import annotations

import ast
import io
import os
import subprocess
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path

MAX_FUNCTION_LINES = 40
EXCLUDED_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    ".tox",
    ".nox",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
})
ROOT_ONLY_EXCLUDED_DIRS = frozenset({"build", "dist"})


@dataclass(frozen=True)
class QualityViolation:
    """Single quality check failure for a file or function."""

    path: Path
    line: int
    qualified_name: str
    measured: int
    limit: int
    message: str = ""

    def format_line(self, root: Path) -> str:
        rel = _relative_path(self.path, root)
        if self.message:
            return f"{rel}:{self.line}: {self.qualified_name}: {self.message}"
        return (
            f"{rel}:{self.line}: {self.qualified_name}: "
            f"{self.measured} lines (limit {self.limit})"
        )


def _relative_path(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def _is_excluded_dir(name: str, is_root_child: bool) -> bool:
    if name in EXCLUDED_DIRS or name.endswith(".egg-info"):
        return True
    return is_root_child and name in ROOT_ONLY_EXCLUDED_DIRS


def _discover_git_python_files(root: Path) -> tuple[list[Path] | None, list[QualityViolation]]:
    if not (root / ".git").exists():
        return None, []
    cmd = ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        err = QualityViolation(root, 1, "<discovery>", 0, MAX_FUNCTION_LINES, f"git ls-files failed: {exc}")
        return [], [err]
    entries = [p for p in proc.stdout.decode("utf-8", errors="surrogateescape").split("\0") if p]
    files: list[Path] = []
    for entry in entries:
        if not entry.endswith(".py"):
            continue
        parts = Path(entry).parts[:-1]
        if any(_is_excluded_dir(part, idx == 0) for idx, part in enumerate(parts)):
            continue
        candidate = root / entry
        if candidate.is_file():
            files.append(candidate)
    return sorted(files), []


def discover_python_files(root: Path) -> tuple[list[Path], list[QualityViolation]]:
    """Return all tracked and new non-ignored Python files and any discovery errors."""
    git_files, git_errors = _discover_git_python_files(root)
    if git_files is not None:
        return git_files, git_errors
    discovered: list[Path] = []
    walk_errors: list[QualityViolation] = []

    def on_walk_error(exc: OSError) -> None:
        target = Path(exc.filename) if exc.filename else root
        walk_errors.append(QualityViolation(target, 1, "<discovery>", 0, MAX_FUNCTION_LINES, str(exc)))

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_walk_error):
        is_root = Path(dirpath).resolve() == root.resolve()
        dirnames[:] = sorted(d for d in dirnames if not _is_excluded_dir(d, is_root))
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                discovered.append(Path(dirpath) / filename)
    return discovered, walk_errors


def _collect_at_tokens(source: str) -> list[tuple[int, int]]:
    tokens: list[tuple[int, int]] = []
    reader = io.StringIO(source).readline
    for tok in tokenize.generate_tokens(reader):
        if tok.type == tokenize.OP and tok.string == "@":
            tokens.append((tok.start[0], tok.start[1]))
    return tokens


def _find_function_start_line(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    at_tokens: list[tuple[int, int]],
) -> int:
    if not node.decorator_list:
        return node.lineno
    first_dec = node.decorator_list[0]
    candidates = [
        line
        for line, col in at_tokens
        if col == node.col_offset
        and (line < first_dec.lineno or (line == first_dec.lineno and col <= first_dec.col_offset))
    ]
    return max(candidates) if candidates else first_dec.lineno


def _walk_functions(
    node: ast.AST,
    prefix: tuple[str, ...],
    path: Path,
    at_tokens: list[tuple[int, int]],
    violations: list[QualityViolation],
) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            _walk_functions(child, (*prefix, child.name), path, at_tokens, violations)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = ".".join((*prefix, child.name))
            start_line = _find_function_start_line(child, at_tokens)
            end_line = child.end_lineno or child.lineno
            measured = end_line - start_line + 1
            if measured > MAX_FUNCTION_LINES:
                violations.append(
                    QualityViolation(path, start_line, qualname, measured, MAX_FUNCTION_LINES)
                )
            _walk_functions(child, (*prefix, child.name, "<locals>"), path, at_tokens, violations)
        else:
            _walk_functions(child, prefix, path, at_tokens, violations)


def check_source(source: str, path: Path) -> list[QualityViolation]:
    """Validate Python source text and return all quality violations."""
    try:
        tree = ast.parse(source, filename=str(path))
        compile(tree, str(path), "exec")
        at_tokens = _collect_at_tokens(source)
    except SyntaxError as exc:
        return [QualityViolation(path, exc.lineno or 1, "<syntax>", 0, MAX_FUNCTION_LINES, str(exc))]
    except tokenize.TokenError as exc:
        line = exc.args[1][0] if len(exc.args) > 1 and isinstance(exc.args[1], tuple) else 1
        return [QualityViolation(path, line, "<tokenize>", 0, MAX_FUNCTION_LINES, str(exc))]
    violations: list[QualityViolation] = []
    _walk_functions(tree, (), path, at_tokens, violations)
    return violations


def check_file(path: Path) -> list[QualityViolation]:
    """Read and check a single Python file."""
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [QualityViolation(path, 1, "<io>", 0, MAX_FUNCTION_LINES, str(exc))]
    return check_source(source, path)


def check_tree(root: Path) -> list[QualityViolation]:
    """Scan all project Python files under root and return every violation."""
    files, violations = discover_python_files(root)
    for path in files:
        violations.extend(check_file(path))
    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for the quality checker."""
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]).resolve() if args else Path.cwd().resolve()
    files, violations = discover_python_files(root)
    for path in files:
        violations.extend(check_file(path))
    if violations:
        for violation in violations:
            print(violation.format_line(root), file=sys.stderr)
        print(f"Quality check failed: {len(violations)} violation(s).", file=sys.stderr)
        return 1
    print(f"Quality check passed: {len(files)} Python file(s) checked (limit {MAX_FUNCTION_LINES} lines).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
