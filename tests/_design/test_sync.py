"""Tests of ``epy_kepygit._design._sync`` (versions in a folder)."""

from __future__ import annotations

import shutil

import pytest

from conftest import save_case
from epy_kepygit import KepyGit
from epy_kepygit._design import _integrity, _sync

T = [f"2026-01-0{n}T10:00:00+00:00" for n in range(1, 5)]


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(_integrity.time, "sleep", lambda _s: None)


def _project(folder, copy_name):
    root = save_case(folder / "plan.kepy", {"a": 1}, author="x", at=T[0])
    copy = folder / copy_name
    shutil.copyfile(root, copy)
    save_case(copy, {"a": 2}, author="y", at=T[1])
    return root, copy


@pytest.mark.parametrize(
    ("name", "client"),
    [
        ("plan (Bob's conflicted copy 2026-01-03).kepy", "Dropbox"),
        ("plan.sync-conflict-20260103-101500-ABC1234.kepy", "Syncthing"),
        ("plan-LAPTOP.kepy", None),
    ],
)
def test_name_patterns_are_only_a_hint(name, client):
    assert _sync.name_hint(name) == client


def test_copies_are_linked_by_content_even_with_an_innocent_name(tmp_path):
    root, copy = _project(tmp_path, "renamed by the user.kepy")
    save_case(tmp_path / "other.kepy", {"z": 1}, author="q", at=T[2])
    scan = _sync.find_project_versions(tmp_path)
    assert len(scan.groups) == 1
    group = scan.groups[0]
    assert set(group.paths) == {root, copy}
    assert not group.hinted
    assert scan.refused == {}
    assert _sync.find_sync_conflicts(tmp_path).groups == ()


def test_a_conflict_named_copy_is_reported_as_hinted(tmp_path):
    root, copy = _project(
        tmp_path, "plan (Ana's conflicted copy 2026-01-02).kepy"
    )
    found = _sync.find_sync_conflicts(tmp_path).groups
    assert len(found) == 1 and found[0].hinted
    assert found[0].hints[copy] == "Dropbox"
    assert found[0].hints[root] is None


def test_a_declared_identity_groups_files_and_names_the_project(tmp_path):
    save_case(
        tmp_path / "a.kepy", {"a": 1}, author="x", at=T[0], project_id="P1"
    )
    save_case(
        tmp_path / "b.kepy", {"b": 1}, author="y", at=T[1], project_id="P1"
    )
    group = _sync.find_project_versions(tmp_path).groups[0]
    assert group.project_id == "P1"


def test_unsafe_files_are_listed_and_never_grouped(tmp_path):
    _project(tmp_path, "copy.kepy")
    broken = tmp_path / "half.kepy"
    broken.write_bytes(b"SQLite format 3\x00" + b"\x00" * 20)
    scan = _sync.find_project_versions(tmp_path)
    assert list(scan.refused) == [broken]
    assert scan.refused[broken].startswith("StoreTruncatedError")
    assert broken not in scan.groups[0].paths


def test_document_stores_join_by_the_root_of_their_history(tmp_path):
    one = tmp_path / "one.kepy"
    with KepyGit(one) as git:
        git.commit("doc", "v1", author="Tester")
    two = tmp_path / "two.kepy"
    shutil.copyfile(one, two)
    with KepyGit(two) as git:
        git.commit("doc", "v2", author="Tester")
    assert len(_sync.find_project_versions(tmp_path).groups) == 1


def test_db_copies_are_found_with_the_shipped_settings(tmp_path):
    save_case(
        tmp_path / "model.db",
        {"wall": 1},
        author="alice",
        at="2026-01-01T10:00:00+00:00",
    )
    shutil.copyfile(tmp_path / "model.db", tmp_path / "model copy.db")
    (group,) = _sync.find_project_versions(tmp_path).groups
    assert [p.name for p in group.paths] == ["model copy.db", "model.db"]


def test_recursion_and_suffixes(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    _project(sub, "copy.kepy")
    (sub / "notes.txt").write_text("x", encoding="utf-8")
    assert _sync.find_project_versions(tmp_path).groups == ()
    deep = _sync.find_project_versions(tmp_path, recursive=True)
    assert len(deep.groups) == 1
