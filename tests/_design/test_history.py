"""One-call history of a document kept in a kepy store."""

from __future__ import annotations

from pathlib import Path

from epy_kepygit.epy_suite_connect import (
    KepyGit,
    kepy_content,
    kepy_diff,
    kepy_restore,
    kepy_version_diff,
    kepy_versions,
)


def test_history_is_read_and_restored_in_one_call(tmp_path: Path) -> None:
    store = tmp_path / "a.kepy"
    with KepyGit(store) as git:
        git.commit("doc", "one\n", author="Ana")
        git.commit("doc", "two\n", author="Ana")

    history = kepy_versions(store, "doc")
    assert [item["version"] for item in history] == [1, 2]
    assert history[0]["author"] == "Ana"
    assert set(history[0]) == {
        "version",
        "sha256",
        "created_at",
        "changed",
        "author",
    }
    assert kepy_content(store, "doc", 1) == "one\n"
    assert "+two" in kepy_diff(store, "doc", 1, 2)
    assert "+two" in kepy_version_diff(store, "doc", 2)
    assert kepy_restore(store, "doc", 1, author="Ben") == 3
    assert kepy_content(store, "doc", 3) == "one\n"
