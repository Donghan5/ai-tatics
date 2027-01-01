"""Pure data models for deterministic read-only project scanning."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Confidence(str, Enum):
    """Confidence level attached to every inferred project fact."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class DetectedFact:
    """Single fact discovered during read-only repository scanning."""

    category: str
    value: str
    confidence: Confidence
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class VcsInfo:
    """Git repository status captured without modifying repository state."""

    is_git_repo: bool
    repo_root: str | None
    default_branch: str | None
    is_dirty: bool | None
    current_branch: str | None = None
    git_error: str | None = None


@dataclass(frozen=True)
class ProjectScanReport:
    """Complete deterministic output of the read-only project scanner."""

    working_dir: str
    vcs: VcsInfo
    languages: tuple[DetectedFact, ...]
    build_systems: tuple[DetectedFact, ...]
    package_managers: tuple[DetectedFact, ...]
    test_frameworks: tuple[DetectedFact, ...]
    test_commands: tuple[DetectedFact, ...]
    architecture_indicators: tuple[DetectedFact, ...]
    existing_instructions: tuple[str, ...]
    existing_configs: tuple[str, ...]
    uncertainties: tuple[str, ...]
    source_globs: tuple[DetectedFact, ...] = ()


def _fact_to_dict(fact: DetectedFact) -> dict[str, object]:
    return {
        "category": fact.category,
        "value": fact.value,
        "confidence": fact.confidence.value,
        "evidence": list(fact.evidence),
    }


def scan_report_to_dict(report: ProjectScanReport) -> dict[str, object]:
    """Serialize a ProjectScanReport into a JSON-compatible dictionary."""
    return {
        "working_dir": report.working_dir,
        "vcs": {
            "is_git_repo": report.vcs.is_git_repo,
            "repo_root": report.vcs.repo_root,
            "current_branch": report.vcs.current_branch,
            "default_branch": report.vcs.default_branch,
            "is_dirty": report.vcs.is_dirty,
            "git_error": report.vcs.git_error,
        },
        "languages": [_fact_to_dict(f) for f in report.languages],
        "build_systems": [_fact_to_dict(f) for f in report.build_systems],
        "package_managers": [_fact_to_dict(f) for f in report.package_managers],
        "test_frameworks": [_fact_to_dict(f) for f in report.test_frameworks],
        "test_commands": [_fact_to_dict(f) for f in report.test_commands],
        "architecture_indicators": [_fact_to_dict(f) for f in report.architecture_indicators],
        "source_globs": [_fact_to_dict(f) for f in report.source_globs],
        "existing_instructions": list(report.existing_instructions),
        "existing_configs": list(report.existing_configs),
        "uncertainties": list(report.uncertainties),
    }
