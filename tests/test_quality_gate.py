"""Tests for scripts/check_quality.py 40-line function length enforcement."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent


def _load_checker() -> ModuleType:
    script_path = ROOT / "scripts" / "check_quality.py"
    spec = importlib.util.spec_from_file_location("check_quality", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_quality"] = module
    spec.loader.exec_module(module)
    return module


CHECKER = _load_checker()


def _make_function_source(total_lines: int, prefix: str = "") -> str:
    header = f"{prefix}def sample() -> int:\n"
    header_lines = header.count("\n")
    body_count = total_lines - header_lines
    body = "".join("    x = 1\n" for _ in range(body_count - 1))
    return f"{header}{body}    return 0\n"


class QualityGateTests(unittest.TestCase):
    """Boundary and edge-case tests for the 40-line checker."""

    def test_boundaries_39_40_and_41_lines(self) -> None:
        self.assertEqual(CHECKER.check_source(_make_function_source(39), Path("a.py")), [])
        self.assertEqual(CHECKER.check_source(_make_function_source(40), Path("b.py")), [])
        violations = CHECKER.check_source(_make_function_source(41), Path("c.py"))
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].measured, 41)
        self.assertEqual(violations[0].line, 1)
        self.assertEqual(violations[0].qualified_name, "sample")

    def test_stacked_and_multiline_decorators_are_counted(self) -> None:
        prefix = "@dec_a\n@dec_b(\n    arg=1,\n)\n"
        self.assertEqual(CHECKER.check_source(_make_function_source(40, prefix), Path("d.py")), [])
        violations = CHECKER.check_source(_make_function_source(41, prefix), Path("e.py"))
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].line, 1)
        self.assertEqual(violations[0].measured, 41)

    def test_async_method_and_internal_comments_and_blanks(self) -> None:
        lines = ["class Worker:", "    async def run(self) -> None:", "        # comment", ""]
        lines.extend(["        _ = 1"] * 38)
        source = "\n".join(lines) + "\n"
        violations = CHECKER.check_source(source, Path("async_mod.py"))
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].qualified_name, "Worker.run")
        self.assertEqual(violations[0].measured, 41)

    def test_nested_functions_counted_independently_and_in_outer(self) -> None:
        inner_body = "\n".join(["        _ = 1"] * 40)
        source = f"def outer() -> None:\n    def inner() -> None:\n{inner_body}\n    inner()\n"
        violations = CHECKER.check_source(source, Path("nested.py"))
        names = {v.qualified_name for v in violations}
        self.assertEqual(names, {"outer", "outer.<locals>.inner"})

    def test_trailing_standalone_comment_is_excluded(self) -> None:
        source = _make_function_source(40) + "# trailing standalone comment\n"
        self.assertEqual(CHECKER.check_source(source, Path("trail.py")), [])

    def test_syntax_compile_error_and_invalid_utf8_fail_check(self) -> None:
        self.assertEqual(CHECKER.check_source("def broken(:\n    pass\n", Path("bad.py"))[0].qualified_name, "<syntax>")
        self.assertEqual(CHECKER.check_source("return 1\n", Path("ret.py"))[0].qualified_name, "<syntax>")
        with tempfile.TemporaryDirectory() as tmp:
            bad_bytes = Path(tmp) / "invalid_utf8.py"
            bad_bytes.write_bytes(b"\xff\xfe\x00")
            violations = CHECKER.check_file(bad_bytes)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0].qualified_name, "<io>")

    def test_check_tree_supports_archive_without_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text(_make_function_source(10), encoding="utf-8")
            (root / "too_long.py").write_text(_make_function_source(41), encoding="utf-8")
            (root / ".venv").mkdir()
            (root / ".venv" / "ignored.py").write_text(_make_function_source(50), encoding="utf-8")
            violations = CHECKER.check_tree(root)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0].path.name, "too_long.py")


if __name__ == "__main__":
    unittest.main()
