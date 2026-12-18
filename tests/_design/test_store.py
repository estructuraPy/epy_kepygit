"""Tests of ``epy_kepygit._design._store`` (the versioned store)."""

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from epy_kepygit import KepyGit


def test_versions_store_only_changes(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        first = git.commit("doc", "A\n\nB\n\nC", author="Tester")
        assert (first.version, first.changed) == (1, 3)
        second = git.commit("doc", "A\n\nB changed\n\nC", author="Tester")
        assert (second.version, second.changed) == (2, 1)
        assert git.content("doc", 1) == "A\n\nB\n\nC"
        assert git.content("doc", 2) == "A\n\nB changed\n\nC"
        assert git.blob_count() == 4
        same = git.commit("doc", "A\n\nB changed\n\nC", author="Tester")
        assert same.version == 2
        restored = git.restore("doc", 1, author="Tester")
        assert restored.version == 3
        assert git.content("doc", 3) == "A\n\nB\n\nC"
        assert git.blob_count() == 4


def test_diff_is_line_level(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "one\ntwo\nthree", author="Tester")
        git.commit("doc", "one\nTWO\nthree", author="Tester")
        diff = git.diff("doc", 1, 2)
        assert "-two" in diff and "+TWO" in diff
        assert "@@" in diff


def test_each_version_keeps_its_diff(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "A\n\nB", author="Tester")
        git.commit("doc", "A\n\nC", author="Tester")
        delta = git.version_diff("doc", 2)
        assert "-B" in delta and "+C" in delta
        assert git.version_diff("doc", 1)


def test_store_queries_and_missing_lookups(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        assert git.paths() == []
        assert git.versions("doc") == []
        assert git.blob_count() == 0
        git.commit("a", "A\n\nB", author="Tester")
        git.commit("a", "A\n\nC", author="Tester")
        git.commit("b", "X", author="Tester")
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
        git.commit("doc", "A\n\nB", author="Tester")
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
            str(row[1])
            for row in git._conn.execute("PRAGMA table_info(kepy_versions)")
        }
        assert "diff" in columns
        assert git.version_diff("doc", 1) == ""


@pytest.mark.parametrize(
    ("first", "second", "version", "changed"),
    [
        ("A\n\nB", "A\n\nB", 1, 0),
        ("A\n\nB", "A\n\nB\n\nC", 2, 1),
        ("A\n\nB", "A\n\nX", 2, 1),
        ("A\n\nB", "X\n\nY", 2, 2),
        ("A\n\nB", "B\n\nA", 2, 0),
        ("A", "", 2, 1),
    ],
)
def test_commit_reports_the_version_and_the_blocks_it_wrote(
    tmp_path: Path, first: str, second: str, version: int, changed: int
) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", first, author="Tester")
        result = git.commit("doc", second, author="Tester")
        assert (result.version, result.changed) == (version, changed)
        assert git.content("doc", result.version) == second


@pytest.mark.parametrize("target", [1, 2, 3])
def test_restore_returns_each_older_text_as_a_new_version(
    tmp_path: Path, target: int
) -> None:
    texts = {1: "one", 2: "one\n\ntwo", 3: "three"}
    with KepyGit(tmp_path / "p.kepy") as git:
        for text in texts.values():
            git.commit("doc", text, author="Tester")
        restored = git.restore("doc", target, author="Tester")
        latest_same = target == 3
        assert restored.version == (3 if latest_same else 4)
        assert git.content("doc", restored.version) == texts[target]


@pytest.mark.parametrize(
    ("before", "after", "expected_lines"),
    [
        (1, 2, ["-two", "+TWO"]),
        (2, 1, ["-TWO", "+two"]),
        (1, 1, []),
    ],
)
def test_diff_between_two_versions_names_the_changed_lines(
    tmp_path: Path, before: int, after: int, expected_lines: list[str]
) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("doc", "one\ntwo\nthree", author="Tester")
        git.commit("doc", "one\nTWO\nthree", author="Tester")
        diff = git.diff("doc", before, after)
        for line in expected_lines:
            assert line in diff.splitlines()
        assert (diff == "") is (not expected_lines)


def test_two_documents_share_identical_blocks(tmp_path: Path) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        git.commit("a", "same\n\nonly a", author="Tester")
        git.commit("b", "same\n\nonly b", author="Tester")
        assert git.blob_count() == 3
        assert git.paths() == ["a", "b"]


def test_a_store_reopens_with_its_history(tmp_path: Path) -> None:
    location = tmp_path / "nested" / "p.kepy"
    with KepyGit(location) as git:
        git.commit("doc", "A\n\nB", author="Tester")
    with KepyGit(location) as again:
        assert again.content("doc", 1) == "A\n\nB"
        assert [v.version for v in again.versions("doc")] == [1]


def test_each_revision_keeps_its_author(tmp_path: Path) -> None:
    path = tmp_path / "p.kepy"
    with KepyGit(path) as git:
        first = git.commit("doc", "A", author="Ana")
        second = git.commit("doc", "B", author=" Luis ")
        again = git.commit("doc", "B", author="Eva")
        restored = git.restore("doc", 1, author="Rosa")
        assert first.author == "Ana"
        assert second.author == "Luis"
        assert again.author == "Luis"
        assert restored.author == "Rosa"
        assert [v.author for v in git.versions("doc")] == [
            "Ana",
            "Luis",
            "Rosa",
        ]


@pytest.mark.parametrize("author", ["", "  ", None])
def test_a_blank_author_is_refused_by_name(
    tmp_path: Path, author: Any
) -> None:
    with KepyGit(tmp_path / "p.kepy") as git:
        with pytest.raises(ValueError, match="author is required"):
            git.commit("doc", "A", author=author)
        with pytest.raises(ValueError, match="author is required"):
            git.commit_value("doc", {"a": 1}, author=author)
        git.commit("doc", "A", author="Ana")
        with pytest.raises(ValueError, match="author is required"):
            git.restore("doc", 1, author=author)
        assert [v.version for v in git.versions("doc")] == [1]


def test_a_store_without_the_author_column_is_upgraded(
    tmp_path: Path,
) -> None:
    path = tmp_path / "old.kepy"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE kepy_blobs (sha256 TEXT PRIMARY KEY, "
        "text TEXT NOT NULL);"
        "CREATE TABLE kepy_versions (path TEXT NOT NULL, version INTEGER "
        "NOT NULL, manifest TEXT NOT NULL, sha256 TEXT NOT NULL, "
        "created_at TEXT NOT NULL, diff TEXT NOT NULL DEFAULT '', "
        "PRIMARY KEY (path, version));"
    )
    connection.close()
    with KepyGit(path) as git:
        assert git.commit("doc", "A", author="Ana").author == "Ana"


def test_a_joined_connection_shares_the_callers_transaction(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(tmp_path / "shared.kepy")
    try:
        connection.execute("CREATE TABLE state (key TEXT, value BLOB)")
        connection.execute("INSERT INTO state VALUES ('k', x'01')")
        with KepyGit(connection) as git:
            git.commit("doc", "A\n\nB", author="Ana")
        assert connection.in_transaction
        connection.rollback()
        with KepyGit(connection) as git:
            assert git.versions("doc") == []
            git.commit("doc", "A\n\nB", author="Ana")
        connection.execute("INSERT INTO state VALUES ('k2', x'02')")
        connection.commit()
    finally:
        connection.close()
    with KepyGit(tmp_path / "shared.kepy") as git:
        assert [v.author for v in git.versions("doc")] == ["Ana"]
    check = sqlite3.connect(tmp_path / "shared.kepy")
    try:
        keys = [r[0] for r in check.execute("SELECT key FROM state")]
        assert keys == ["k2"]
    finally:
        check.close()


def test_commit_value_is_compact_and_keeps_an_earlier_layout(
    tmp_path: Path,
) -> None:
    import json

    value = {"a": {"b": 1, "c": 2}, "z": [1, 2]}
    with KepyGit(tmp_path / "new.kepy") as git:
        git.commit_value("doc", value, author="Tester")
        assert git.content("doc", 1) == (
            '{\n  "a": {"b": 1, "c": 2},\n  "z": [1, 2]\n}'
        )
        git.commit_value("doc", {**value, "z": [1, 3]}, author="Tester")
        delta = git.version_diff("doc", 2)
        assert delta.count("\n-") <= 2 and delta.count("\n+") <= 2
    with KepyGit(tmp_path / "old.kepy") as git:
        old = json.dumps(value, sort_keys=True, indent=2)
        git.commit("doc", old, author="Tester")
        git.commit_value("doc", {**value, "z": [1, 3]}, author="Tester")
        text = git.content("doc", 2)
        assert text == json.dumps(
            {**value, "z": [1, 3]}, sort_keys=True, indent=2
        )
        assert json.loads(text) == {**value, "z": [1, 3]}
        delta = git.version_diff("doc", 2)
        assert delta.count("\n-") <= 3 and delta.count("\n+") <= 3
