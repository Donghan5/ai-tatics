"""Clean Architecture import boundary and cycle tests."""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

PACKAGE_NAME = "ai_tactics"
SRC_PACKAGE = Path(__file__).resolve().parent.parent / "src" / PACKAGE_NAME

ALLOWED_LAYERS: dict[str, frozenset[str]] = {
    "domain": frozenset({"domain"}),
    "application": frozenset({"application", "domain"}),
    "adapters": frozenset({"adapters", "application", "domain"}),
    "cli": frozenset({"cli", "application", "domain"}),
    "bootstrap": frozenset({"domain", "application", "adapters", "cli", "bootstrap"}),
    "__main__": frozenset({"bootstrap"}),
    "__init__": frozenset({"__init__"}),
}

ALLOWED_DOMAIN_STDLIB = frozenset({
    "__future__",
    "abc",
    "collections",
    "dataclasses",
    "difflib",
    "enum",
    "fnmatch",
    "functools",
    "hashlib",
    "itertools",
    "json",
    "math",
    "re",
    "shlex",
    "string",
    "typing",
})

FORBIDDEN_APP_STDLIB = frozenset({
    "argparse",
    "subprocess",
    "tomllib",
    "json",
    "os",
    "pathlib",
    "shutil",
    "socket",
    "http",
    "urllib",
})

FORBIDDEN_DOMAIN_CALLS = frozenset({"open", "input", "__import__", "eval", "exec"})


def _module_name_for_file(pkg_root: Path, file_path: Path) -> str:
    rel = file_path.relative_to(pkg_root).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join([PACKAGE_NAME, *parts]) if parts else PACKAGE_NAME


def _layer_for_module(module_name: str) -> str:
    parts = module_name.split(".")
    return "__init__" if len(parts) == 1 else parts[1]


def _resolve_relative(current_module: str, is_pkg: bool, level: int, target: str | None) -> str:
    parts = current_module.split(".")
    base = parts if is_pkg else parts[:-1]
    drop = level - 1
    if drop >= len(base):
        return "<escape>"
    prefix = base[: len(base) - drop] if drop else base
    return ".".join([*prefix, *target.split(".")]) if target else ".".join(prefix)


def _extract_imports_and_calls(file_path: Path, module_name: str) -> tuple[list[str], list[str]]:
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    is_pkg = file_path.name == "__init__.py"
    imports: list[str] = []
    calls: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = (
                _resolve_relative(module_name, is_pkg, node.level, node.module)
                if node.level > 0
                else (node.module or "")
            )
            if base:
                imports.append(base)
                if base != "<escape>":
                    imports.extend(f"{base}.{a.name}" for a in node.names if a.name != "*")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.append(node.func.id)
    return imports, calls


def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    visited: set[str] = set()
    active: list[str] = []
    active_set: set[str] = set()
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        active.append(node)
        active_set.add(node)
        for neighbor in sorted(graph.get(node, ())):
            if neighbor not in graph:
                continue
            if neighbor in active_set:
                cycles.append([*active[active.index(neighbor) :], neighbor])
            elif neighbor not in visited:
                dfs(neighbor)
        active.pop()
        active_set.remove(node)

    for mod in sorted(graph):
        if mod not in visited:
            dfs(mod)
    return cycles


def _check_module_imports(
    mod: str, layer: str, imports: list[str], calls: list[str], graph: dict[str, set[str]]
) -> list[str]:
    errors: list[str] = []
    allowed = ALLOWED_LAYERS.get(layer, frozenset())
    if layer == "domain":
        for call_name in calls:
            if call_name in FORBIDDEN_DOMAIN_CALLS:
                errors.append(f"{mod}: forbidden call '{call_name}()' in domain")
    for imported in imports:
        if imported == "<escape>":
            errors.append(f"{mod}: relative import escapes package")
            continue
        top = imported.split(".")[0]
        if imported == PACKAGE_NAME or imported.startswith(f"{PACKAGE_NAME}."):
            graph[mod].add(imported)
            target_layer = _layer_for_module(imported)
            if target_layer not in allowed and target_layer != "__init__":
                errors.append(f"{mod}: forbidden import '{imported}' ({layer} -> {target_layer})")
        elif layer == "domain" and top not in ALLOWED_DOMAIN_STDLIB:
            errors.append(f"{mod}: forbidden stdlib/external import '{imported}' in domain")
        elif layer == "application" and top in FORBIDDEN_APP_STDLIB:
            errors.append(f"{mod}: forbidden I/O import '{imported}' in application")
    return errors


def check_architecture(pkg_root: Path) -> list[str]:
    """Return all architecture boundary, stdlib, call, and cycle violations under pkg_root."""
    errors: list[str] = []
    graph: dict[str, set[str]] = {}
    for py_file in sorted(pkg_root.rglob("*.py")):
        mod = _module_name_for_file(pkg_root, py_file)
        layer = _layer_for_module(mod)
        graph.setdefault(mod, set())
        imports, calls = _extract_imports_and_calls(py_file, mod)
        errors.extend(_check_module_imports(mod, layer, imports, calls, graph))
    for cycle in _find_cycles(graph):
        errors.append("cycle detected: " + " -> ".join(cycle))
    return errors


class ArchitectureBoundaryTests(unittest.TestCase):
    """Verify Clean Architecture boundaries on real code and invalid fixtures."""

    def test_real_package_respects_boundaries(self) -> None:
        self.assertEqual(check_architecture(SRC_PACKAGE), [])

    def test_forbidden_domain_to_adapters_and_app_subprocess_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / PACKAGE_NAME
            (pkg / "domain").mkdir(parents=True)
            (pkg / "application").mkdir(parents=True)
            (pkg / "domain" / "bad.py").write_text("from ai_tactics.adapters import x\nopen('a')\n", encoding="utf-8")
            (pkg / "application" / "bad_uc.py").write_text("import subprocess\n", encoding="utf-8")
            errors = check_architecture(pkg)
            self.assertTrue(any("domain -> adapters" in e for e in errors))
            self.assertTrue(any("forbidden call 'open()'" in e for e in errors))
            self.assertTrue(any("forbidden I/O import 'subprocess' in application" in e for e in errors))

    def test_exact_boundary_three_dot_relative_escape_and_domain_io_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / PACKAGE_NAME
            (pkg / "domain").mkdir(parents=True)
            (pkg / "domain" / "leak.py").write_text("import io\nfrom ...outside import x\n", encoding="utf-8")
            errors = check_architecture(pkg)
            self.assertTrue(any("forbidden stdlib/external import 'io'" in e for e in errors))
            self.assertTrue(any("relative import escapes" in e for e in errors))

    def test_cycle_fixture_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / PACKAGE_NAME
            (pkg / "domain").mkdir(parents=True)
            (pkg / "domain" / "a.py").write_text("from ai_tactics.domain import b\n", encoding="utf-8")
            (pkg / "domain" / "b.py").write_text("from ai_tactics.domain import a\n", encoding="utf-8")
            errors = check_architecture(pkg)
            self.assertTrue(any("cycle detected" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
