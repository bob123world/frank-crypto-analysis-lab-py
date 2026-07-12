from pathlib import Path

import pytest

from app.scaffold import create_folder_with_readme


def test_create_folder_with_readme_creates_expected_files(tmp_path: Path):
    folder, readme = create_folder_with_readme("demo", "Hello", base_path=tmp_path)

    assert folder == tmp_path / "demo"
    assert folder.is_dir()
    assert readme == folder / "README.md"
    assert readme.read_text(encoding="utf-8") == "Hello\n"


def test_create_folder_with_readme_overwrite_behaviour(tmp_path: Path):
    _, readme = create_folder_with_readme("demo", "Old text", base_path=tmp_path)

    with pytest.raises(FileExistsError):
        create_folder_with_readme("demo", "New text", base_path=tmp_path)

    create_folder_with_readme("demo", "New text", base_path=tmp_path, overwrite=True)

    assert readme.read_text(encoding="utf-8") == "New text\n"
