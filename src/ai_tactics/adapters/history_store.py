"""Locked, symlink-safe, secret-redacting JSONL history adapter (SPEC §19)."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from dataclasses import asdict
from pathlib import Path

from ai_tactics.adapters.paths import resolve_state_dir
from ai_tactics.domain.errors import ConfigValidationError, UnsafePathError
from ai_tactics.domain.observability import (
    HISTORY_SCHEMA_VERSION,
    VALID_JUDGEMENTS,
    VALID_TERMINAL_STATUSES,
    FindingJudgementEvent,
    FindingOutcome,
    HistoryEntry,
    HistoryLoadResult,
    deduplicate_entries,
)
from ai_tactics.domain.profile import SECRET_OR_PERSONAL_PATTERNS

_EXTRA_REDACTION_PATTERNS = (
    re.compile(r"/(?:home|Users)/[^\s\"'\\]+", re.IGNORECASE),
    re.compile(r"[A-Za-z]:\\Users\\[^\s\"'\\]+", re.IGNORECASE),
)


def _repo_id(repo_root: str) -> str:
    return hashlib.sha256(str(Path(repo_root).resolve()).encode("utf-8")).hexdigest()[:16]


def _redact_string(text: str) -> str:
    out = text
    for pat in SECRET_OR_PERSONAL_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    for pat in _EXTRA_REDACTION_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def _redact_value(val: object) -> object:
    if isinstance(val, str):
        return _redact_string(val)
    if isinstance(val, list):
        return [_redact_value(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _redact_value(v) for k, v in val.items()}
    return val


def _require_nonneg_int(val: object, name: str) -> int:
    if type(val) is not int or val < 0:
        raise ConfigValidationError(f"Expected non-negative int for '{name}'.")
    return val


def _require_int_dict(val: object, name: str) -> dict[str, int]:
    if not isinstance(val, dict):
        raise ConfigValidationError(f"Expected object for '{name}'.")
    out: dict[str, int] = {}
    for k, v in val.items():
        if not isinstance(k, str) or type(v) is not int or v < 0:
            raise ConfigValidationError(f"Invalid int map entry in '{name}'.")
        out[k] = v
    return out


def _parse_finding_outcome(raw: object) -> FindingOutcome:
    if not isinstance(raw, dict):
        raise ConfigValidationError("Finding must be an object.")
    line = raw.get("line")
    if line is not None and (type(line) is not int or line < 0):
        raise ConfigValidationError("Invalid finding line.")
    judgement = raw.get("judgement")
    if judgement is not None and judgement not in VALID_JUDGEMENTS:
        raise ConfigValidationError("Invalid finding judgement.")
    for key in ("slot_id", "finding_id", "severity", "file", "fingerprint"):
        if not isinstance(raw.get(key), str):
            raise ConfigValidationError(f"Invalid finding field '{key}'.")
    return FindingOutcome(
        str(raw["slot_id"]), str(raw["finding_id"]), str(raw["severity"]),
        str(raw["file"]), line, str(raw["fingerprint"]), judgement,
    )


def _parse_run_record(raw: dict[str, object]) -> HistoryEntry:
    status = raw.get("status")
    if not isinstance(status, str) or status not in VALID_TERMINAL_STATUSES:
        raise ConfigValidationError("Invalid terminal status.")
    fcp = raw.get("first_check_passed")
    if fcp is not None and type(fcp) is not bool:
        raise ConfigValidationError("Invalid first_check_passed.")
    provs = raw.get("providers_used")
    if not isinstance(provs, list) or not all(isinstance(p, str) for p in provs):
        raise ConfigValidationError("Invalid providers_used.")
    raw_tokens = raw.get("reported_tokens")
    tokens = _require_int_dict(raw_tokens, "reported_tokens") if raw_tokens is not None else None
    raw_findings = raw.get("findings")
    if not isinstance(raw_findings, list):
        raise ConfigValidationError("Invalid findings.")
    pause = raw.get("pause_reason")
    if pause is not None and not isinstance(pause, str):
        raise ConfigValidationError("Invalid pause_reason.")
    for key in ("run_id", "recorded_at", "formation"):
        if not isinstance(raw.get(key), str) or not str(raw[key]).strip():
            raise ConfigValidationError(f"Invalid '{key}'.")
    return HistoryEntry(
        schema_version=HISTORY_SCHEMA_VERSION,
        run_id=str(raw["run_id"]), recorded_at=str(raw["recorded_at"]), status=status,
        formation=str(raw["formation"]), providers_used=tuple(provs),
        attempts=_require_nonneg_int(raw.get("attempts"), "attempts"),
        fix_cycles_used=_require_nonneg_int(raw.get("fix_cycles_used"), "fix_cycles_used"),
        debugger_calls_used=_require_nonneg_int(raw.get("debugger_calls_used"), "debugger_calls_used"),
        first_check_passed=fcp,
        quota_usage=_require_int_dict(raw.get("quota_usage"), "quota_usage"),
        reported_tokens=tokens,
        quota_exhaustion_events=_require_nonneg_int(raw.get("quota_exhaustion_events", 0), "quota_exhaustion_events"),
        accepted_exceptions=_require_nonneg_int(raw.get("accepted_exceptions"), "accepted_exceptions"),
        pause_reason=pause,
        findings=tuple(_parse_finding_outcome(f) for f in raw_findings),
    )


def _parse_judgement_record(raw: dict[str, object]) -> FindingJudgementEvent:
    verdict = raw.get("judgement")
    if not isinstance(verdict, str) or verdict not in VALID_JUDGEMENTS:
        raise ConfigValidationError("Invalid judgement verdict.")
    for key in ("run_id", "slot_id", "finding_id", "recorded_at"):
        if not isinstance(raw.get(key), str) or not str(raw[key]).strip():
            raise ConfigValidationError(f"Invalid judgement field '{key}'.")
    return FindingJudgementEvent(
        HISTORY_SCHEMA_VERSION, str(raw["run_id"]), str(raw["slot_id"]),
        str(raw["finding_id"]), verdict, str(raw["recorded_at"]),
    )


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        n = os.write(fd, view[written:])
        if n <= 0:
            raise OSError("Short write to history.jsonl")
        written += n


def _read_all_bytes(fd: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    return b"".join(chunks)


def _open_regular_fd(path: Path, create: bool) -> int:
    flags = os.O_NOFOLLOW | os.O_CLOEXEC | (os.O_CREAT | os.O_RDWR if create else os.O_RDONLY)
    try:
        fd = os.open(str(path), flags, 0o600)
    except OSError as exc:
        raise UnsafePathError(f"Refusing to open unsafe history path: {path}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise UnsafePathError(f"History path is not a regular file: {path}")
        if create:
            os.fchmod(fd, 0o600)
        return fd
    except BaseException:
        os.close(fd)
        raise


class FileHistoryStoreAdapter:
    """Implements HistoryStorePort under ~/.local/state/orch/<repo-id>/history.jsonl (mode 0600)."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir

    def _history_path(self, repo_root: str, create_dirs: bool) -> Path:
        base = self._state_dir if self._state_dir is not None else resolve_state_dir()
        repo_dir = base / _repo_id(repo_root)
        if create_dirs:
            for d in (base, repo_dir):
                if d.is_symlink():
                    raise UnsafePathError(f"Refusing to use symlink state dir: {d}")
                d.mkdir(parents=True, exist_ok=True)
                os.chmod(d, 0o700)
        else:
            for d in (base, repo_dir):
                if d.is_symlink():
                    raise UnsafePathError(f"Refusing to read symlink state dir: {d}")
        return repo_dir / "history.jsonl"

    def _append_payload(self, repo_root: str, payload: dict[str, object], dedupe_run_id: str | None) -> bool:
        path = self._history_path(repo_root, create_dirs=True)
        line = json.dumps(_redact_value(payload), ensure_ascii=True, separators=(",", ":"))
        fd = _open_regular_fd(path, create=True)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            existing = _read_all_bytes(fd)
            if dedupe_run_id is not None and self._has_run_id(existing, dedupe_run_id):
                return False
            prefix = b"\n" if existing and not existing.endswith(b"\n") else b""
            os.lseek(fd, 0, os.SEEK_END)
            _write_all(fd, prefix + line.encode("utf-8") + b"\n")
            os.fsync(fd)
            return True
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _has_run_id(self, raw_bytes: bytes, run_id: str) -> bool:
        for raw_line in raw_bytes.split(b"\n"):
            if not raw_line.strip():
                continue
            try:
                obj = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(obj, dict) and obj.get("record_type", "run") == "run" and obj.get("run_id") == run_id:
                return True
        return False

    def save_entry(self, repo_root: str, entry: HistoryEntry) -> bool:
        payload = asdict(entry)
        payload["record_type"] = "run"
        payload["providers_used"] = list(entry.providers_used)
        payload["findings"] = [asdict(f) for f in entry.findings]
        return self._append_payload(repo_root, payload, dedupe_run_id=entry.run_id)

    def append_judgement(self, repo_root: str, event: FindingJudgementEvent) -> None:
        payload = asdict(event)
        payload["record_type"] = "judgement"
        self._append_payload(repo_root, payload, dedupe_run_id=None)

    def load_history(self, repo_root: str) -> HistoryLoadResult:
        path = self._history_path(repo_root, create_dirs=False)
        if not path.exists() and not path.is_symlink():
            return HistoryLoadResult((), (), 0)
        fd = _open_regular_fd(path, create=False)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            raw_bytes = _read_all_bytes(fd)
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        return self._parse_bytes(raw_bytes)

    def _parse_bytes(self, raw_bytes: bytes) -> HistoryLoadResult:
        entries: list[HistoryEntry] = []
        judgements: list[FindingJudgementEvent] = []
        corrupt = 0
        for raw_line in raw_bytes.split(b"\n"):
            if not raw_line.strip():
                continue
            try:
                obj = json.loads(raw_line.decode("utf-8"))
                if not isinstance(obj, dict) or obj.get("schema_version") != HISTORY_SCHEMA_VERSION:
                    raise ConfigValidationError("Unsupported record.")
                if obj.get("record_type") == "judgement":
                    judgements.append(_parse_judgement_record(obj))
                else:
                    entries.append(_parse_run_record(obj))
            except (UnicodeDecodeError, json.JSONDecodeError, ConfigValidationError, KeyError, TypeError, ValueError, OverflowError):
                corrupt += 1
        return HistoryLoadResult(deduplicate_entries(tuple(entries)), tuple(judgements), corrupt)
