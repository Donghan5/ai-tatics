"""Pure diagnostic evaluation rules for `orch doctor`."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ai_tactics.domain.effective_config import EffectiveConfig
from ai_tactics.domain.providers import DetectedProvider


class CheckStatus(str, Enum):
    """Outcome of a single doctor diagnostic check."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class DiagnosticItem:
    """Single diagnostic entry reported by `orch doctor`."""

    name: str
    status: CheckStatus
    summary: str
    details: tuple[str, ...] = ()


@dataclass(frozen=True)
class DoctorReport:
    """Aggregated diagnostic output for `orch doctor`."""

    items: tuple[DiagnosticItem, ...]
    in_repo: bool
    repo_root: str | None
    ok: bool


def _check_python(version_tuple: tuple[int, int, int]) -> DiagnosticItem:
    ver_str = ".".join(str(p) for p in version_tuple)
    if version_tuple >= (3, 11, 0):
        return DiagnosticItem("python", CheckStatus.OK, f"Python {ver_str} (>= 3.11 required)")
    return DiagnosticItem("python", CheckStatus.FAIL, f"Python {ver_str} is below 3.11")


def _check_git(git_version: str | None) -> DiagnosticItem:
    if git_version:
        return DiagnosticItem("git", CheckStatus.OK, git_version)
    return DiagnosticItem("git", CheckStatus.FAIL, "Git executable not found in PATH")


def _check_providers(detected: tuple[DetectedProvider, ...]) -> DiagnosticItem:
    available = [p.name for p in detected if p.available]
    if available:
        details = tuple(
            f"{p.name}: {p.version or 'available'} (capabilities unverified)"
            for p in detected
            if p.available
        )
        return DiagnosticItem(
            "providers",
            CheckStatus.OK,
            f"Detected local AI CLI(s): {', '.join(available)}",
            details,
        )
    return DiagnosticItem(
        "providers",
        CheckStatus.WARN,
        "No supported AI CLI detected in PATH (offline mode remains available).",
    )


def _check_effective_config(effective: EffectiveConfig) -> list[DiagnosticItem]:
    items: list[DiagnosticItem] = []
    if effective.errors:
        items.append(
            DiagnosticItem(
                "configuration",
                CheckStatus.FAIL,
                f"{len(effective.errors)} configuration error(s) found.",
                effective.errors,
            )
        )
    elif effective.warnings:
        items.append(
            DiagnosticItem(
                "configuration",
                CheckStatus.WARN,
                f"Configuration valid with {len(effective.warnings)} warning(s).",
                effective.warnings,
            )
        )
    else:
        items.append(DiagnosticItem("configuration", CheckStatus.OK, "Configurations valid."))
    return items


def evaluate_doctor_report(
    python_version: tuple[int, int, int],
    git_version: str | None,
    detected_providers: tuple[DetectedProvider, ...],
    effective: EffectiveConfig,
) -> DoctorReport:
    """Evaluate environment, provider, and configuration diagnostics purely."""
    items: list[DiagnosticItem] = [
        _check_python(python_version),
        _check_git(git_version),
        _check_providers(detected_providers),
    ]
    in_repo = bool(effective.scan and effective.scan.vcs.is_git_repo)
    repo_root = effective.scan.vcs.repo_root if effective.scan else None
    if in_repo and effective.scan is not None:
        langs = ", ".join(f.value for f in effective.scan.languages) or "none detected"
        items.append(
            DiagnosticItem(
                "repository",
                CheckStatus.OK,
                f"Git repository at {repo_root} (languages: {langs})",
                effective.scan.uncertainties,
            )
        )
    else:
        items.append(
            DiagnosticItem("repository", CheckStatus.OK, "Running outside a Git repository (global check).")
        )
    items.extend(_check_effective_config(effective))
    ok = all(item.status != CheckStatus.FAIL for item in items)
    return DoctorReport(items=tuple(items), in_repo=in_repo, repo_root=repo_root, ok=ok)
