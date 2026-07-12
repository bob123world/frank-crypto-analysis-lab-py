"""Utilities for creating project scaffolding with README files."""

from __future__ import annotations

from pathlib import Path


def create_folder_with_readme(
    name: str,
    readme_text: str,
    base_path: Path | None = None,
    overwrite: bool = False,
) -> tuple[Path, Path]:
    """Create a folder and populate a ``README.md`` file inside it.

    Args:
        name: Name of the folder to create.
        readme_text: Text to write to the ``README.md`` file.
        base_path: Base directory where the folder should be created. Defaults to
            the current working directory when ``None``.
        overwrite: When ``True``, an existing ``README.md`` file will be
            overwritten. When ``False`` and the file exists, a ``FileExistsError``
            is raised.

    Returns:
        A tuple containing the path to the created folder and the README file.

    Raises:
        FileExistsError: If the target path exists but is not a directory, or if
            a README already exists and ``overwrite`` is ``False``.
    """

    base_dir = base_path or Path.cwd()
    folder_path = base_dir / name

    if folder_path.exists() and not folder_path.is_dir():
        raise FileExistsError(f"Path '{folder_path}' exists and is not a directory.")

    folder_path.mkdir(parents=True, exist_ok=True)

    readme_path = folder_path / "README.md"
    if readme_path.exists() and not overwrite:
        raise FileExistsError(f"README already exists at '{readme_path}'. Use --overwrite to replace it.")

    readme_contents = readme_text.rstrip("\n") + "\n"
    readme_path.write_text(readme_contents, encoding="utf-8")

    return folder_path, readme_path
