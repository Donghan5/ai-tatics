#!/usr/bin/env python3
"""Relocatable, atomic installer and uninstaller for AI Tactics (`orch`)."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

LAUNCHER_MARKER = "# AI-TACTICS-MANAGED-LAUNCHER"
INSTALL_MARKER = ".ai-tactics-install"
INSTALL_MARKER_CONTENT = "managed-by-ai-tactics\n"
MIN_PYTHON = (3, 11)


def _launcher_source(release_src: Path) -> str:
    return (
        "#!/usr/bin/env python3\n"
        f"{LAUNCHER_MARKER}\n"
        "from __future__ import annotations\n"
        "import os, sys\n"
        "if sys.version_info < (3, 11):\n"
        "    sys.stderr.write('Error: AI Tactics requires Python 3.11+\\n')\n"
        "    raise SystemExit(2)\n"
        "bin_dir = os.path.dirname(os.path.abspath(__file__))\n"
        "sys.path[:] = [p for p in sys.path if os.path.abspath(p or '.') != bin_dir]\n"
        f"sys.path.insert(0, {str(release_src)!r})\n"
        "from ai_tactics.__main__ import main\n"
        "raise SystemExit(main())\n"
    )


def _is_owned_launcher(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return len(lines) >= 2 and lines[1] == LAUNCHER_MARKER


def _is_owned_share_dir(share_target: Path) -> bool:
    if share_target.is_symlink() or not share_target.is_dir():
        return False
    marker = share_target / INSTALL_MARKER
    if marker.is_symlink() or not marker.is_file():
        return False
    try:
        return marker.read_text(encoding="utf-8") == INSTALL_MARKER_CONTENT
    except (OSError, UnicodeDecodeError):
        return False


def _ensure_no_symlinks(paths: tuple[Path, ...]) -> None:
    for path in paths:
        if path.is_symlink():
            raise RuntimeError(f"Refusing to follow symlink at destination: {path}")


def _validate_install_targets(prefix: Path) -> tuple[Path, Path]:
    bin_dir, share_dir = prefix / "bin", prefix / "share"
    bin_target, share_target = bin_dir / "orch", share_dir / "ai-tactics"
    releases_dir = share_target / "releases"
    _ensure_no_symlinks((prefix, bin_dir, share_dir, bin_target, share_target, releases_dir))
    if bin_target.exists() and not _is_owned_launcher(bin_target):
        raise RuntimeError(f"Refusing to overwrite unrelated executable: {bin_target}")
    if share_target.exists() and not _is_owned_share_dir(share_target):
        raise RuntimeError(f"Refusing to overwrite unmanaged directory: {share_target}")
    return bin_target, share_target


def _chmod_tree_readable(root: Path) -> None:
    for dirpath, _, filenames in os.walk(root):
        os.chmod(dirpath, 0o755)
        for name in filenames:
            os.chmod(Path(dirpath) / name, 0o644)


def _stage_release(source_pkg: Path, share_target: Path) -> Path:
    releases_dir = share_target / "releases"
    if releases_dir.is_symlink():
        raise RuntimeError(f"Refusing to stage into symlinked releases dir: {releases_dir}")
    releases_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(share_target, 0o755)
    os.chmod(releases_dir, 0o755)
    marker = share_target / INSTALL_MARKER
    if not marker.exists():
        marker.write_text(INSTALL_MARKER_CONTENT, encoding="utf-8")
        os.chmod(marker, 0o644)
    release_dir = releases_dir / f"rel-{uuid.uuid4().hex[:12]}"
    shutil.copytree(
        source_pkg,
        release_dir / "src" / "ai_tactics",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    _chmod_tree_readable(release_dir)
    return release_dir


def _write_launcher_atomically(bin_target: Path, release_src: Path) -> None:
    bin_target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".orch-", dir=str(bin_target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_launcher_source(release_src))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o755)
        os.replace(tmp_path, bin_target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _prune_old_releases(share_target: Path, keep_release: Path) -> None:
    releases_dir = share_target / "releases"
    if releases_dir.is_symlink() or not releases_dir.is_dir():
        return
    for entry in releases_dir.iterdir():
        if entry == keep_release or entry.is_symlink() or not entry.name.startswith("rel-"):
            continue
        shutil.rmtree(entry, ignore_errors=True)


def install(repo_root: Path, prefix: Path) -> None:
    """Install `orch` atomically via versioned release dir + launcher switch."""
    if sys.version_info < MIN_PYTHON:
        raise RuntimeError("AI Tactics installation requires Python 3.11 or later.")
    source_pkg = repo_root / "src" / "ai_tactics"
    if not source_pkg.is_dir():
        raise RuntimeError(f"Source package not found: {source_pkg}")
    bin_target, share_target = _validate_install_targets(prefix)
    release_dir = _stage_release(source_pkg, share_target)
    try:
        _write_launcher_atomically(bin_target, release_dir / "src")
    except BaseException:
        shutil.rmtree(release_dir, ignore_errors=True)
        raise
    _prune_old_releases(share_target, release_dir)
    print(f"Installed orch to {bin_target}")
    path_entries = [os.path.normpath(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    bin_dir_str = os.path.normpath(str(bin_target.parent))
    if bin_dir_str not in path_entries:
        print(f'Add to PATH: export PATH="{bin_dir_str}:$PATH"')


def uninstall(prefix: Path) -> None:
    """Validate all targets first, then remove only AI Tactics-owned artifacts."""
    bin_dir, share_dir = prefix / "bin", prefix / "share"
    bin_target, share_target = bin_dir / "orch", share_dir / "ai-tactics"
    _ensure_no_symlinks((prefix, bin_dir, share_dir, bin_target, share_target, share_target / "releases"))
    if bin_target.exists() and not _is_owned_launcher(bin_target):
        raise RuntimeError(f"Refusing to remove unrelated executable: {bin_target}")
    if share_target.exists() and not _is_owned_share_dir(share_target):
        raise RuntimeError(f"Refusing to remove unmanaged directory: {share_target}")
    if bin_target.exists():
        bin_target.unlink()
        print(f"Removed {bin_target}")
    if share_target.exists():
        shutil.rmtree(share_target)
        print(f"Removed {share_target}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: install_orch.py <install|uninstall> [prefix]."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 2) or args[0] not in ("install", "uninstall"):
        print("Usage: install_orch.py <install|uninstall> [prefix]", file=sys.stderr)
        return 2
    raw_prefix = args[1] if len(args) == 2 else os.environ.get("ORCH_PREFIX", "")
    if not raw_prefix.strip():
        print("Error: PREFIX must be a non-empty path.", file=sys.stderr)
        return 2
    prefix = Path(os.path.abspath(os.path.expanduser(raw_prefix)))
    repo_root = Path(__file__).resolve().parent.parent
    try:
        if args[0] == "install":
            install(repo_root, prefix)
        else:
            uninstall(prefix)
    except (RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
