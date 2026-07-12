"""Cleanup utilities."""

import logging
from datetime import datetime, timedelta
from pathlib import Path

from .fs import iter_files


def cleanup(path: str, older_than_days: int, pattern: str, dry_run: bool) -> None:
    """Delete files inside ``path`` older than ``older_than_days`` that match ``pattern``.

    Args:
        path: Directory to purge.
        older_than_days: Minimum age of files to delete, expressed in days.
        pattern: File name glob pattern to match against.
        dry_run: When ``True`` the files are not deleted but the actions are logged.
    """

    root = Path(path).expanduser().resolve()
    cutoff = datetime.now().timestamp() - timedelta(days=older_than_days).total_seconds()
    logging.info(
        "Cleaning %s (>%d days, pattern=%s)%s",
        root,
        older_than_days,
        pattern,
        " [dry-run]" if dry_run else "",
    )
    for candidate in iter_files(root, pattern, include_hidden=False):
        if candidate.stat().st_mtime < cutoff:
            logging.debug("Delete %s", candidate)
            if not dry_run:
                try:
                    candidate.unlink(missing_ok=True)
                except PermissionError as exc:
                    logging.warning("Failed to delete %s: %s", candidate, exc)
    logging.info("Done.")
