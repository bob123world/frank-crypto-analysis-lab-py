"""Tests for the filesystem helpers in ``app.fs``."""

from pathlib import Path

from app.fs import copy_tree, iter_files


def _populate(root: Path) -> None:
    """Create a small tree with a visible file, a hidden file, and a nested file."""

    (root / "keep.txt").write_text("keep")
    (root / "skip.log").write_text("skip")
    (root / ".secret.txt").write_text("hidden")
    nested = root / "sub"
    nested.mkdir()
    (nested / "deep.txt").write_text("deep")


def test_iter_files_matches_pattern_and_skips_hidden(tmp_path: Path) -> None:
    _populate(tmp_path)

    matched = {p.relative_to(tmp_path).as_posix() for p in iter_files(tmp_path, "*.txt")}

    assert matched == {"keep.txt", "sub/deep.txt"}


def test_iter_files_include_hidden(tmp_path: Path) -> None:
    _populate(tmp_path)

    matched = {p.name for p in iter_files(tmp_path, "*.txt", include_hidden=True)}

    assert ".secret.txt" in matched


def test_copy_tree_dry_run_yields_without_writing(tmp_path: Path) -> None:
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    _populate(src)

    ops = list(copy_tree(src, dst, dry_run=True))

    # Operations are reported for the visible files, but nothing is written.
    assert {s.name for s, _ in ops} == {"keep.txt", "skip.log", "deep.txt"}
    assert not dst.exists()


def test_copy_tree_copies_files(tmp_path: Path) -> None:
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    _populate(src)

    list(copy_tree(src, dst))

    assert (dst / "keep.txt").read_text() == "keep"
    assert (dst / "sub" / "deep.txt").read_text() == "deep"
    # Hidden files are skipped by default.
    assert not (dst / ".secret.txt").exists()
