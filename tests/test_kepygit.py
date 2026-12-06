"""Tests for the kepy mini-git."""

from pathlib import Path

from epy_kepygit import KepyGit


def test_versions_store_only_changes(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        first = git.commit("doc", "A\n\nB\n\nC")
        assert (first.version, first.changed) == (1, 3)
        second = git.commit("doc", "A\n\nB changed\n\nC")
        assert (second.version, second.changed) == (2, 1)
        assert git.content("doc", 1) == "A\n\nB\n\nC"
        assert git.content("doc", 2) == "A\n\nB changed\n\nC"
        assert git.blob_count() == 4
        same = git.commit("doc", "A\n\nB changed\n\nC")
        assert same.version == 2
        restored = git.restore("doc", 1)
        assert restored.version == 3
        assert git.content("doc", 3) == "A\n\nB\n\nC"
        assert git.blob_count() == 4


def test_diff_is_line_level(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "one\ntwo\nthree")
        git.commit("doc", "one\nTWO\nthree")
        diff = git.diff("doc", 1, 2)
        assert "-two" in diff and "+TWO" in diff
        assert "@@" in diff


def test_each_version_keeps_its_diff(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "A\n\nB")
        git.commit("doc", "A\n\nC")
        delta = git.version_diff("doc", 2)
        assert "-B" in delta and "+C" in delta
        assert git.version_diff("doc", 1)
