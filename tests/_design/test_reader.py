"""Tests of ``epy_kepygit._design._reader`` (read a store, untouched)."""

from __future__ import annotations

import sqlite3

import pytest

from conftest import save_case
from epy_kepygit import KepyGit
from epy_kepygit._design import _reader
from epy_kepygit._design._errors import (
    InputChangedError,
    UnsupportedStoreError,
)

T1 = "2026-01-01T00:00:00+00:00"
T2 = "2026-01-02T00:00:00+00:00"


def test_a_case_store_is_read_with_versions_and_state(tmp_path):
    path = save_case(tmp_path / "p.kepy", {"a": 1}, author="x", at=T1)
    save_case(path, {"a": 2, "b": b"B"}, author="y", at=T2)
    side = _reader.read_side(path, "mine")
    assert side.head == "0_0_2"
    assert sorted(side.versions) == ["0_0_1", "0_0_2"]
    assert side.versions["0_0_2"].parents == ("0_0_1",)
    assert side.versions["0_0_2"].author == "y"
    assert sorted(side.state) == ["a", "b"]
    assert side.project_id is None
    assert len(side.history()) == 2


def test_compression_does_not_change_the_logical_digest(tmp_path):
    plain = save_case(tmp_path / "a.kepy", {"a": 1}, author="x", at=T1)
    packed = save_case(
        tmp_path / "b.kepy", {"a": 1}, author="x", at=T1, compress=True
    )
    one = _reader.read_side(plain, "a")
    two = _reader.read_side(packed, "b")
    assert two.compressed and not one.compressed
    assert one.state["a"].digest == two.state["a"].digest
    assert one.state["a"].stored != two.state["a"].stored


def test_a_version_identity_ignores_its_name_but_not_its_content(tmp_path):
    one = save_case(tmp_path / "a.kepy", {"a": 1}, author="x", at=T1)
    two = save_case(tmp_path / "b.kepy", {"a": 2}, author="x", at=T1)
    f1 = _reader.read_side(one, "a").versions["0_0_1"].fingerprint
    f2 = _reader.read_side(two, "b").versions["0_0_1"].fingerprint
    assert f1 != f2


def test_a_document_store_is_read_with_its_chain(tmp_path):
    path = tmp_path / "d.kepy"
    with KepyGit(path) as git:
        git.commit("doc", "A\n\nB", author="Tester")
        git.commit("doc", "A\n\nC", author="Tester")
    side = _reader.read_side(path, "d")
    assert [v.text for v in side.docs["doc"]] == ["A\n\nB", "A\n\nC"]
    assert side.versions == {}
    assert side.state == {}
    assert len({v.fingerprint for v in side.docs["doc"]}) == 2


def test_a_document_with_a_missing_block_is_refused(tmp_path):
    path = tmp_path / "d.kepy"
    with KepyGit(path) as git:
        git.commit("doc", "A\n\nB", author="Tester")
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM kepy_blobs")
    conn.commit()
    conn.close()
    with pytest.raises(UnsupportedStoreError):
        _reader.read_side(path, "d")


def test_an_unknown_schema_is_refused_by_name(tmp_path):
    path = save_case(tmp_path / "p.kepy", {"a": 1}, author="x", at=T1)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE _meta SET value='9' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    with pytest.raises(UnsupportedStoreError, match="schema '9'"):
        _reader.read_side(path, "p")


def test_a_sqlite_file_of_another_kind_is_refused(tmp_path):
    path = tmp_path / "o.kepy"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE other (a)")
    conn.commit()
    conn.close()
    with pytest.raises(UnsupportedStoreError, match="neither"):
        _reader.read_side(path, "o")


def test_bytes_that_change_while_read_are_refused(tmp_path, monkeypatch):
    path = save_case(tmp_path / "p.kepy", {"a": 1}, author="x", at=T1)
    monkeypatch.setattr(_reader, "file_sha256", lambda _p: "different")
    with pytest.raises(InputChangedError):
        _reader.read_side(path, "p")


def test_a_version_is_read_back_with_its_blobs(tmp_path):
    path = save_case(tmp_path / "p.kepy", {"a": 1}, author="x", at=T1)
    save_case(path, {"a": 2}, author="x", at=T2)
    side = _reader.read_side(path, "p")
    old = _reader.read_version_entries(side, "0_0_1")
    assert old["a"].digest != side.state["a"].digest
    conn = sqlite3.connect(path)
    conn.execute("DELETE FROM _blobs")
    conn.commit()
    conn.close()
    with pytest.raises(UnsupportedStoreError, match="missing"):
        _reader.read_version_entries(side, "0_0_1")


def test_versions_without_an_entries_table_still_read(tmp_path):
    path = tmp_path / "v.kepy"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE state (key TEXT PRIMARY KEY, value BLOB);"
        "CREATE TABLE _versions (version TEXT, major INT, minor INT, "
        "patch INT, seq INT, bump_type TEXT, message TEXT, author TEXT, "
        "created_at TEXT, parent TEXT);"
        "INSERT INTO _versions VALUES ('0_0_1',0,0,1,1,'fix','','a','t',NULL);"
    )
    conn.commit()
    conn.close()
    side = _reader.read_side(path, "v")
    assert side.versions["0_0_1"].entries == {}
