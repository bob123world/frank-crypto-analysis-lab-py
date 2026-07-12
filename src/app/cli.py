"""Command-line interface for the template project."""

import logging
from pathlib import Path

import typer  # type: ignore[import-not-found]  # Third-party package lacks type hints.

from .backup import backup
from .cleanup import cleanup
from .config import settings
from .log import setup_logging
from .scaffold import create_folder_with_readme

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable DEBUG logging"),
) -> None:
    """Configure logging before executing subcommands."""

    setup_logging("DEBUG" if verbose else settings.log_level)
    logging.getLogger(__name__).debug("Starting app with settings: %s", settings.model_dump())


@app.command(help="Backup files from source to destination.")
def run_backup(
    source: str | None = typer.Option(None, "--source", help="Source directory"),
    dest: str | None = typer.Option(None, "--dest", help="Destination directory"),
    include_hidden: bool | None = typer.Option(None, "--include-hidden", help="Include dotfiles"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show actions without executing"),
) -> None:
    """Invoke :func:`app.backup.backup` using CLI-provided arguments."""

    backup(
        source=source or settings.backup_source,
        dest=dest or settings.backup_dest,
        include_hidden=(include_hidden if include_hidden is not None else settings.backup_include_hidden),
        dry_run=dry_run,
    )


@app.command(help="Clean up temporary files from a directory by patterns/age.")
def run_cleanup(
    path: str,
    days: int = typer.Option(7, help="Delete files older than N days"),
    glob: str = typer.Option("*.tmp", help="Glob to match"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Invoke :func:`app.cleanup.cleanup` using CLI-provided arguments."""

    cleanup(path, older_than_days=days, pattern=glob, dry_run=dry_run)


@app.command(name="init-folder", help="Create a folder with a README.md file.")
def init_folder(
    name: str = typer.Argument(..., help="Name of the folder to create."),
    readme: str = typer.Option(..., "--readme", "-r", help="Text to place in README.md."),
    base_path: Path | None = typer.Option(
        None,
        "--base-path",
        "-b",
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
        help="Base directory where the folder should be created.",
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite an existing README.md."),
) -> None:
    """Create a folder and surface a success message."""

    try:
        folder_path, readme_path = create_folder_with_readme(
            name=name,
            readme_text=readme,
            base_path=base_path,
            overwrite=overwrite,
        )
    except FileExistsError as exc:  # pragma: no cover - exercised via CLI tests
        typer.secho(str(exc), err=True, fg=typer.colors.RED)
        raise typer.Exit(1) from exc

    typer.secho(
        f"Created folder at {folder_path} with README at {readme_path}",
        fg=typer.colors.GREEN,
    )


if __name__ == "__main__":
    app()
