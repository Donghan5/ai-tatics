"""Offline end-to-end acceptance tests for Milestone 4 Tactical Multi-Agent Orchestration."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_tactics.adapters.run_store import FileRunStoreAdapter
from ai_tactics.domain.errors import TacticsError

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_orch(
    args: list[str], cwd: Path, home: Path, extra_bin: Path, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "PATH": f"{extra_bin}{os.pathsep}/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        **(extra_env or {}),
    }
    return subprocess.run([sys.executable, "-m", "ai_tactics", *args], cwd=str(cwd), env=env, capture_output=True, text=True)


def _setup_repo_and_config(base: Path, fake_bin: Path) -> Path:
    repo = base / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test User"], check=True)
    (repo / "src").mkdir()
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "orchestrator.toml").write_text(
        'schema_version = 3\n'
        '[review]\ndiversity = "prefer_distinct"\n'
        '[[review.slots]]\nid = "correctness"\nfocus = "requirements"\n'
        '[[review.slots]]\nid = "reliability"\nfocus = "recovery"\n'
        '[setup]\ncommands = []\n'
        '[checks]\ncommands = [["python3", "-c", "import sys; sys.path.insert(0, \'src\'); import calc; assert calc.add(2, 3) == 5"]]\ntimeout_seconds = 30\n'
        '[paths]\nallowed = ["src/**"]\nprotected = ["orchestrator.toml"]\nexisting_tests = []\n'
        '[limits]\nmax_fix_cycles = 2\nmax_debugger_calls = 1\nrepeat_failures = 2\nagent_timeout_seconds = 60\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "initial"], check=True)

    cfg = base / ".config" / "orch"
    cfg.mkdir(parents=True)
    (cfg / "roster.toml").write_text(
        'schema_version = 3\n'
        '[profiles.deep]\ntool = "fake-agent"\nbinding = "b1"\ntier = "strong"\nquota = "main"\n'
        '[profiles.daily]\ntool = "fake-agent"\nbinding = "b2"\ntier = "standard"\nquota = "main"\n'
        '[quotas.main]\nmax_calls_per_run = 12\n'
        '[roles]\nplanner = ["deep"]\nimplementer = ["daily"]\ndebugger = ["deep"]\ncorrectness = ["deep"]\nreliability = ["deep"]\n',
        encoding="utf-8",
    )
    fake_bin.mkdir(parents=True, exist_ok=True)
    return repo


def _write_fake_agent(fake_bin: Path, log_file: Path, fail_reliability_once: bool = False) -> None:
    script = fake_bin / "fake-agent"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "req = json.loads(sys.stdin.read())\n"
        "role = req['role_id']\n"
        "sid = req['session_id']\n"
        f"log_path = Path({str(log_file)!r})\n"
        "with log_path.open('a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'role': role, 'sid': sid, 'cwd': os.getcwd(), 'payload': req['payload']}) + '\\n')\n"
        "if role == 'planner':\n"
        "    print(json.dumps({'steps': ['Fix add()'], 'criteria': [{'id': 'AC1', 'expected': 'add(2,3)==5', 'check': 'calc'}], 'questions': []}))\n"
        "elif role in ('implementer', 'debugger'):\n"
        "    Path('src/calc.py').write_text('def add(a, b):\\n    return a + b\\n', encoding='utf-8')\n"
        "    print('implemented')\n"
        "elif role == 'correctness':\n"
        "    assert 'SEED_MARKER_B' not in json.dumps(req)\n"
        "    print(json.dumps({'findings': [{'id': 'C1', 'severity': 'nit', 'criterion': 'AC1', 'file': 'src/calc.py', 'line': 1, 'evidence': 'SEED_MARKER_A', 'required_change': '', 'verification': ''}]}))\n"
        "elif role == 'reliability':\n"
        "    assert 'SEED_MARKER_A' not in json.dumps(req)\n"
        f"    flag = log_path.parent / 'fail_b_once'\n"
        f"    if {fail_reliability_once!r} and not flag.exists():\n"
        "        flag.write_text('1', encoding='utf-8')\n"
        "        sys.stderr.write('transient error\\n')\n"
        "        raise SystemExit(1)\n"
        "    print(json.dumps({'findings': [{'id': 'R1', 'severity': 'nit', 'criterion': 'AC1', 'file': 'src/calc.py', 'line': 1, 'evidence': 'SEED_MARKER_B', 'required_change': '', 'verification': ''}]}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def _git_rev(repo: Path, ref: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", ref], text=True).strip()


class OrchestrationE2ETests(unittest.TestCase):
    """End-to-end offline acceptance tests for Milestone 4."""

    def test_single_tool_4_sessions_seeded_isolation_and_human_approval_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_bin = base / "fakebin"
            repo = _setup_repo_and_config(base, fake_bin)
            log_file = base / "calls.jsonl"
            _write_fake_agent(fake_bin, log_file)
            orig_head = _git_rev(repo, "HEAD")

            res = _run_orch(["run", "--task", "Fix calc.add", "--json"], repo, base, fake_bin)
            self.assertEqual(res.returncode, 3, res.stderr)
            run_id = json.loads(res.stdout)["run_id"]
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([c["role"] for c in calls], ["planner", "implementer", "correctness", "reliability"])
            self.assertEqual(len({c["sid"] for c in calls}), 4)
            self.assertEqual(_git_rev(repo, "HEAD"), orig_head)

            # Approve --dry-run must NOT create a commit
            dry_app = _run_orch(["approve", run_id, "-m", "Dry", "--dry-run", "--json"], repo, base, fake_bin)
            self.assertEqual(dry_app.returncode, 0, dry_app.stderr)
            self.assertEqual(_git_rev(repo, f"orch/{run_id}"), orig_head)

            # Approve commits verified tree to orch/<run_id> without touching main
            app = _run_orch(["approve", run_id, "-m", "Verified fix", "--json"], repo, base, fake_bin)
            self.assertEqual(app.returncode, 0, app.stderr)
            commit_sha = json.loads(app.stdout)["data"]["commit_sha"]
            self.assertEqual(_git_rev(repo, f"orch/{run_id}"), commit_sha)
            self.assertEqual(_git_rev(repo, "HEAD"), orig_head)

            # Terminal committed run cannot be rejected; clean succeeds
            self.assertEqual(_run_orch(["reject", run_id, "-m", "late", "--json"], repo, base, fake_bin).returncode, 2)
            self.assertEqual(_run_orch(["clean", run_id, "--json"], repo, base, fake_bin).returncode, 0)

    def test_missing_review_resume_lock_and_worker_recursion_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_bin = base / "fakebin"
            repo = _setup_repo_and_config(base, fake_bin)
            log_file = base / "calls.jsonl"
            _write_fake_agent(fake_bin, log_file, fail_reliability_once=True)

            # Reviewer B fails -> run pauses (exit 5) preserving Reviewer A's valid result
            paused = _run_orch(["run", "--task", "Fix calc.add", "--json"], repo, base, fake_bin)
            self.assertEqual(paused.returncode, 5, paused.stderr)
            run_id = json.loads(paused.stdout)["run_id"]

            # `orch review <id>` re-runs ONLY missing slot B without re-running A
            reviewed = _run_orch(["review", run_id, "--json"], repo, base, fake_bin)
            self.assertEqual(reviewed.returncode, 3, reviewed.stderr)
            calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([c["role"] for c in calls], ["planner", "implementer", "correctness", "reliability", "reliability"])

            # Concurrent lock refusal
            store = FileRunStoreAdapter(state_dir=base / ".local" / "state" / "orch")
            with store.acquire_run_lock(str(repo), run_id):
                with self.assertRaises(TacticsError):
                    with store.acquire_run_lock(str(repo), run_id):
                        pass

            # Worker session recursion refusal
            rec = _run_orch(["approve", run_id, "-m", "try", "--json"], repo, base, fake_bin, {"AI_TACTICS_WORKER_SESSION": "1"})
            self.assertEqual(rec.returncode, 2)
            self.assertEqual(json.loads(rec.stdout)["error"]["code"], "RECURSIVE_INVOCATION")


if __name__ == "__main__":
    unittest.main()
