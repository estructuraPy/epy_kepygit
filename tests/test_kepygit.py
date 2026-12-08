"""Tests for the kepy mini-git."""

import sqlite3
from pathlib import Path

import pytest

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


def test_store_queries_and_missing_lookups(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        assert git.paths() == []
        assert git.versions("doc") == []
        assert git.blob_count() == 0
        git.commit("a", "A\n\nB")
        git.commit("a", "A\n\nC")
        git.commit("b", "X")
        assert git.paths() == ["a", "b"]
        versions = git.versions("a")
        assert [item.version for item in versions] == [1, 2]
        assert [item.changed for item in versions] == [2, 1]
        assert git.version_diff("a", 1)
        with pytest.raises(KeyError):
            git.content("a", 99)
        with pytest.raises(KeyError):
            git.version_diff("a", 99)


def test_missing_blob_is_reported(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "A\n\nB")
        git._conn.execute("DELETE FROM kepy_blobs")
        with pytest.raises(KeyError):
            git.content("doc", 1)


def test_old_store_gains_diff_column(tmp_path: Path) -> None:
    path = tmp_path / "old.kepy"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE kepy_versions ("
        "path TEXT NOT NULL, version INTEGER NOT NULL, "
        "manifest TEXT NOT NULL, sha256 TEXT NOT NULL, "
        "created_at TEXT NOT NULL, PRIMARY KEY (path, version));"
        "INSERT INTO kepy_versions VALUES ('doc', 1, '[]', 'sha', 'now');"
    )
    conn.close()
    with KepyGit(path) as git:
        columns = {
            str(row[1]) for row in git._conn.execute("PRAGMA table_info(kepy_versions)")
        }
        assert "diff" in columns
        assert git.version_diff("doc", 1) == ""
