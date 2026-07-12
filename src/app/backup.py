"""Backup utilities."""

import logging
from pathlib import Path

from .fs import copy_tree


def backup(source: str | None, dest: str | None, include_hidden: bool, dry_run: bool) -> None:
    """Copy the contents of ``source`` to ``dest``.

    Args:
        source: The directory to copy files from. When ``None`` a :class:`SystemExit`
            is raised to prompt the user for configuration.
        dest: Destination directory for the backup. When ``None`` a
            :class:`SystemExit` is raised to prompt the user for configuration.
        include_hidden: Whether dotfiles should be copied. The value is forwarded
            to :func:`app.fs.copy_tree`.
        dry_run: When ``True`` no file operations are performed; the actions are
            only logged.

    Raises:
        SystemExit: If ``source`` or ``dest`` are missing.
    """

    if not source or not dest:
        raise SystemExit("Provide --source/--dest or set APP_BACKUP_SOURCE/APP_BACKUP_DEST in .env")

    src = Path(source).expanduser().resolve()
    dst = Path(dest).expanduser().resolve()
    logging.info("Backing up %s -> %s%s", src, dst, " [dry-run]" if dry_run else "")
    for src_file, dst_file in copy_tree(src, dst, include_hidden=include_hidden, dry_run=dry_run):
        logging.debug("Copy %s -> %s", src_file, dst_file)
    logging.info("Done.")
