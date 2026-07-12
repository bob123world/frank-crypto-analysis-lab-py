"""File-system helpers used by the CLI commands."""

from __future__ import annotations

import fnmatch
import shutil
from collections.abc import Iterator
from pathlib import Path


def iter_files(root: Path, pattern: str, include_hidden: bool = False) -> Iterator[Path]:
    """Yield files inside ``root`` that match ``pattern``.

    Args:
        root: Base directory to search.
        pattern: File name glob pattern used for matching.
        include_hidden: When ``True`` dotfiles are included in the search.

    Yields:
        Paths of files that match the provided ``pattern``.
    """

    for path in root.rglob("*"):
        if path.is_file():
            if not include_hidden and any(part.startswith(".") for part in path.relative_to(root).parts):
                continue
            if fnmatch.fnmatch(path.name, pattern):
                yield path


def copy_tree(
    src: Path,
    dst: Path,
    *,
    include_hidden: bool = False,
    dry_run: bool = False,
) -> Iterator[tuple[Path, Path]]:
    """Copy ``src`` recursively into ``dst`` yielding the performed operations.

    Args:
        src: Directory to copy from.
        dst: Directory to copy to.
        include_hidden: When ``False`` dotfiles are skipped.
        dry_run: When ``True`` file-system side effects are skipped.

    Yields:
        Tuples containing the source and destination paths for each copied file.
    """

    for path in src.rglob("*"):
        if not include_hidden and any(part.startswith(".") for part in path.relative_to(src).parts):
            continue

        target = dst / path.relative_to(src)
        if path.is_dir():
            if not dry_run:
                target.mkdir(parents=True, exist_ok=True)
        else:
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
            yield (path, target)
