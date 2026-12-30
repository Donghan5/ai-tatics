"""Offline unit, adapter, and CLI tests for Milestone 5 observability."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_tactics.adapters.history_store import FileHistoryStoreAdapter
from ai_tactics.bootstrap import build_use_cases
from ai_tactics.cli.handler import execute_cli
from ai_tactics.domain.errors import ExitCode, UnsafePathError
from ai_tactics.domain.observability import (
    FindingJudgementEvent,
    FindingOutcome,
    HistoryEntry,
    compute_finding_fingerprint,
    compute_tactical_report,
)
from ai_tactics.domain.orchestration import ReviewFinding


def _make_entry(
    run_id: str,
    status: str = "committed",
    formation: str = "double_center_back",
    providers: tuple[str, ...] = ("fake_a", "fake_b"),
    fix_cycles: int = 0,
    first_pass: bool | None = True,
    tokens: dict[str, int] | None = None,
    findings: tuple[FindingOutcome, ...] = (),
    quota_exhaustions: int = 0,
    exceptions: int = 0,
) -> HistoryEntry:
    return HistoryEntry(
        schema_version=1,
        run_id=run_id,
        recorded_at="2026-12-30T12:00:00Z",
        status=status,
        formation=formation,
        providers_used=providers,
        attempts=1 + fix_cycles,
        fix_cycles_used=fix_cycles,
        debugger_calls_used=0,
        first_check_passed=first_pass,
        quota_usage={"default": 4},
        reported_tokens=tokens,
        quota_exhaustion_events=quota_exhaustions,
        accepted_exceptions=exceptions,
        pause_reason=None,
        findings=findings,
    )


class TestObservabilityDomain(unittest.TestCase):
    def test_unique_duplicate_same_reviewer_dedupe_and_unjudged_fp_rate(self) -> None:
        e1 = _make_entry(
            "run-1",
            findings=(
                FindingOutcome("cb_a", "F1", "high", "a.py", 10, "fp-shared", None),
                FindingOutcome("cb_b", "F2", "high", "a.py", 10, "fp-shared", None),
                FindingOutcome("cb_a", "F3", "med", "b.py", 20, "fp-same-slot", None),
                FindingOutcome("cb_a", "F3b", "med", "b.py", 20, "fp-same-slot", None),
                FindingOutcome("cb_b", "F4", "nit", "c.py", 5, "fp-only-b", None),
            ),
        )
        e2 = _make_entry("run-2", status="rejected", first_pass=None, fix_cycles=2, quota_exhaustions=2)
        judgements = (
            FindingJudgementEvent(1, "run-1", "cb_a", "F1", "valid", "2026-12-30T12:05:00Z"),
            FindingJudgementEvent(1, "run-1", "cb_b", "F2", "false_positive", "2026-12-30T12:05:00Z"),
            FindingJudgementEvent(1, "run-1", "cb_b", "F4", "valid", "2026-12-30T12:05:00Z"),
        )
        report = compute_tactical_report((e1, e1, e2), judgements)
        self.assertEqual(report.total_runs, 2)
        self.assertEqual(report.first_check_eligible_runs, 1)
        self.assertEqual(report.first_check_pass_rate, 1.0)
        self.assertEqual(report.quota_exhaustions, 2)
        self.assertIsNone(report.reported_tokens_total)
        by_slot = {m.slot_id: m for m in report.reviewer_metrics}
        self.assertEqual(by_slot["cb_a"].total_findings, 2)
        self.assertEqual(by_slot["cb_a"].unique_findings, 1)
        self.assertEqual(by_slot["cb_a"].duplicate_findings, 1)
        self.assertEqual(by_slot["cb_a"].false_positive_rate, 0.0)
        self.assertEqual(by_slot["cb_b"].judged_count, 2)
        self.assertEqual(by_slot["cb_b"].false_positive_rate, 0.5)

    def test_empty_report_and_fingerprint_hashing(self) -> None:
        empty = compute_tactical_report(())
        self.assertIsNone(empty.commit_rate)
        self.assertIsNone(empty.first_check_pass_rate)
        self.assertIsNone(empty.avg_fix_cycles)
        f_secret = ReviewFinding("cb_a", "F1", "high", "AC1", "a.py", 1, "ev", "AKIAIOSFODNN7EXAMPLE", "v")
        fp = compute_finding_fingerprint(f_secret)
        self.assertEqual(len(fp), 64)
        self.assertNotIn("AKIA", fp)
        f_empty1 = ReviewFinding("cb_a", "N1", "nit", "AC1", "", None, "", "", "")
        f_empty2 = ReviewFinding("cb_a", "N2", "nit", "AC1", "", None, "", "", "")
        self.assertNotEqual(compute_finding_fingerprint(f_empty1), compute_finding_fingerprint(f_empty2))


class TestFileHistoryStoreAdapter(unittest.TestCase):
    def test_permissions_redaction_idempotency_corrupt_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FileHistoryStoreAdapter(state_dir=Path(tmp))
            entry = _make_entry("run-sec", tokens={"input": 0, "output": 10})
            entry_with_secret = HistoryEntry(
                **{**entry.__dict__, "pause_reason": 'bad "/home/alice" C:\\Users\\bob sk-ant-secret1234567890'}
            )
            self.assertTrue(store.save_entry("/repo/a", entry_with_secret))
            self.assertFalse(store.save_entry("/repo/a", entry_with_secret))
            hist_file = next(Path(tmp).rglob("history.jsonl"))
            self.assertEqual(stat.S_IMODE(hist_file.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(hist_file.parent.stat().st_mode), 0o700)
            raw_text = hist_file.read_text(encoding="utf-8")
            self.assertNotIn("sk-ant-secret", raw_text)
            self.assertNotIn("alice", raw_text)
            self.assertNotIn("bob", raw_text)
            with hist_file.open("a", encoding="utf-8") as fh:
                fh.write('{"schema_version":1,"quota_usage":null}\n')
                fh.write('{"schema_version":1,"status":"unknown","run_id":"x"}\n')
            loaded = store.load_history("/repo/a")
            self.assertEqual(len(loaded.entries), 1)
            self.assertEqual(loaded.corrupt_lines, 2)
            self.assertEqual(loaded.entries[0].reported_tokens, {"input": 0, "output": 10})
            target = Path(tmp) / "evil.txt"
            target.write_text("x", encoding="utf-8")
            hist_file.unlink()
            hist_file.symlink_to(target)
            with self.assertRaises(UnsafePathError):
                store.save_entry("/repo/a", _make_entry("run-2"))


def _write_fake_agent(fake_bin: Path) -> None:
    fake_bin.mkdir(parents=True, exist_ok=True)
    script = fake_bin / "fake-agent"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        "req = json.loads(sys.stdin.read())\n"
        "role = req['role_id']\n"
        "if role == 'planner':\n"
        "    print(json.dumps({'steps': ['update a'], 'criteria': [{'id': 'AC1', 'expected': 'ok', 'check': 'ok'}], 'questions': []}))\n"
        "elif role in ('implementer', 'debugger'):\n"
        "    Path('a.py').write_text('X = 2\\n', encoding='utf-8')\n"
        "    print('ok')\n"
        "elif role == 'correctness':\n"
        "    print(json.dumps({'findings': [{'id': 'C1', 'severity': 'nit', 'criterion': 'AC1', 'file': 'a.py', 'line': 1, 'evidence': 'e', 'required_change': 'rename', 'verification': 'v'}]}))\n"
        "else:\n"
        "    print(json.dumps({'findings': [{'id': 'R1', 'severity': 'nit', 'criterion': 'AC1', 'file': 'a.py', 'line': 1, 'evidence': 'e', 'required_change': 'rename', 'verification': 'v'}]}))\n",
        encoding="utf-8",
    )
    script.chmod(0o755)


def _setup_repo_env(tmp: Path) -> tuple[Path, dict[str, str]]:
    repo = tmp / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "a.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "orchestrator.toml").write_text(
        'schema_version = 3\n[review]\ndiversity = "prefer_distinct"\n'
        '[[review.slots]]\nid = "correctness"\nfocus = "requirements"\n'
        '[[review.slots]]\nid = "reliability"\nfocus = "recovery"\n'
        '[setup]\ncommands = []\n[checks]\ncommands = [["python3", "-c", "print(1)"]]\ntimeout_seconds = 30\n'
        '[paths]\nallowed = ["a.py"]\nprotected = ["orchestrator.toml"]\nexisting_tests = []\n'
        '[limits]\nmax_fix_cycles = 2\nmax_debugger_calls = 1\nrepeat_failures = 2\nagent_timeout_seconds = 60\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    fake_bin = tmp / "fakebin"
    _write_fake_agent(fake_bin)
    cfg = tmp / "cfg" / "orch"
    cfg.mkdir(parents=True)
    (cfg / "roster.toml").write_text(
        'schema_version = 3\n[profiles.p]\ntool = "fake-agent"\nbinding = "b1"\ntier = "strong"\nquota = "main"\n'
        '[quotas.main]\nmax_calls_per_run = 10\n'
        '[roles]\nplanner = ["p"]\nimplementer = ["p"]\ndebugger = ["p"]\ncorrectness = ["p"]\nreliability = ["p"]\n',
        encoding="utf-8",
    )
    env = {"HOME": str(tmp), "XDG_CONFIG_HOME": str(tmp / "cfg"), "XDG_STATE_HOME": str(tmp / "state"), "PATH": f"{fake_bin}{os.pathsep}/usr/local/bin:/usr/bin:/bin"}
    return repo, env


def _run_orch(argv: list[str], cwd: str, is_worker: bool = False) -> tuple[int, str, str]:
    f, h, i, o, obs = build_use_cases()
    out, err = io.StringIO(), io.StringIO()
    code = execute_cli(argv, f, cwd, out=out, err_out=err, harness=h, integration=i, orchestration=o, observability=obs, is_worker_session=is_worker)
    return code, out.getvalue(), err.getvalue()


class TestObservabilityEndToEnd(unittest.TestCase):
    def _assert_judgement_and_report(self, repo: Path, run1: str) -> None:
        cw, _, _ = _run_orch(["history", "judge", run1, "correctness:C1", "--verdict", "false_positive", "--json"], str(repo), is_worker=True)
        self.assertEqual(cw, int(ExitCode.INPUT_ERROR))
        cj, _, _ = _run_orch(["history", "judge", run1, "correctness:C1", "--verdict", "false_positive", "--json"], str(repo))
        self.assertEqual(cj, 0)
        cr, r_out, _ = _run_orch(["report", "--json"], str(repo))
        self.assertEqual(cr, 0)
        r_data = json.loads(r_out)["data"]
        by_slot = {m["slot_id"]: m for m in r_data["reviewer_metrics"]}
        self.assertEqual(by_slot["correctness"]["false_positive_rate"], 1.0)
        self.assertIsNone(by_slot["reliability"]["false_positive_rate"])
        self.assertEqual(by_slot["correctness"]["duplicate_findings"], 1)
        ct, t_out, _ = _run_orch(["report", "--compare"], str(repo))
        self.assertEqual(ct, 0)
        self.assertIn("Workflow Comparison:", t_out)
        self.assertIn("Reported tokens: not reported", t_out)

    def test_e2e_approve_judge_reject_corrupt_and_limit_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            repo, env = _setup_repo_env(tmp)
            saved = {k: os.environ.get(k) for k in env}
            os.environ.update(env)
            try:
                c1, out1, _ = _run_orch(["run", "--task", "t1", "--json"], str(repo))
                self.assertEqual(c1, int(ExitCode.APPROVAL_REQUIRED))
                run1 = json.loads(out1)["data"]["run_id"]
                self.assertEqual(_run_orch(["approve", run1, "-m", "ok", "--json"], str(repo))[0], 0)
                self._assert_judgement_and_report(repo, run1)
                self.assertEqual(_run_orch(["history", "--limit", "0", "--json"], str(repo))[0], int(ExitCode.INPUT_ERROR))
                self.assertEqual(_run_orch(["history", "--limit", "-5", "--json"], str(repo))[0], int(ExitCode.INPUT_ERROR))
                self.assertEqual(_run_orch(["history", "--json"], str(tmp))[0], int(ExitCode.INPUT_ERROR))
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
