"""Tables of other libraries are united, never dropped."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from epy_kepygit._design import _writer
from epy_kepygit.kepygit import (
    ForeignTableError,
    InvalidResolutionError,
    KepyGit,
    ResolutionPolicy,
    UnresolvedClashError,
    VerificationError,
    apply_plan,
    build_plan,
)

NOTES = "CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT)"


def _run(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path)
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    conn.close()


def _pair(tmp_path: Path, *common: str) -> tuple[Path, Path]:
    a, b = tmp_path / "a.kepy", tmp_path / "b.kepy"
    conn = sqlite3.connect(a)
    for statement in common:
        conn.execute(statement)
    KepyGit(conn).commit("doc", "v1", author="test")
    conn.commit()
    conn.close()
    shutil.copyfile(a, b)
    return a, b


def _apply(tmp_path: Path, plan, a: Path, b: Path) -> Path:
    out = tmp_path / "out.kepy"
    apply_plan(plan, [a, b], out, reconciled_by="test")
    return out


def _select(path: Path, query: str) -> list:
    conn = sqlite3.connect(path)
    try:
        return conn.execute(query).fetchall()
    finally:
        conn.close()


def test_a_row_only_in_the_second_copy_is_kept(tmp_path):
    a, b = _pair(tmp_path, NOTES, "INSERT INTO notes VALUES ('n1', 'in both')")
    _run(b, "INSERT INTO notes VALUES ('n2', 'only in the second')")
    plan = build_plan([a, b], mine=a)
    assert plan.clashes == []
    assert [x.unit for x in plan.auto if x.unit.startswith("row:")] == [
        "row:notes:('n2',)"
    ]
    out = _apply(tmp_path, plan, a, b)
    assert _select(out, "SELECT id FROM notes ORDER BY id") == [
        ("n1",),
        ("n2",),
    ]


def test_a_differing_row_is_a_clash_resolved_by_side(tmp_path):
    a, b = _pair(tmp_path, NOTES, "INSERT INTO notes VALUES ('n1', 'x')")
    _run(b, "UPDATE notes SET body='theirs' WHERE id='n1'")
    plan = build_plan([a, b], mine=a)
    (clash,) = plan.clashes
    assert clash.table == "notes"
    assert clash.kind == "row_differs"
    report = plan.to_report("es")
    assert report["clashes"][0]["table"] == "notes"
    with pytest.raises(UnresolvedClashError):
        _apply(tmp_path, plan, a, b)
    for choice in ("both", "base", "manual"):
        with pytest.raises(InvalidResolutionError):
            plan.resolve(clash.unit, choice, manual="m")
    assert plan.apply_policy(ResolutionPolicy("keep", choose="both")) == 0
    plan.resolve(clash.unit, "theirs")
    out = _apply(tmp_path, plan, a, b)
    assert _select(out, "SELECT body FROM notes") == [("theirs",)]


def test_tables_views_indexes_triggers_and_columns_of_a_copy_are_kept(
    tmp_path,
):
    a, b = _pair(tmp_path, NOTES, "INSERT INTO notes VALUES ('n1', 'x')")
    _run(
        a,
        "CREATE TABLE touched (id TEXT)",
        "CREATE TRIGGER touch AFTER INSERT ON notes "
        "BEGIN INSERT INTO touched VALUES (new.id); END",
    )
    _run(
        b,
        "ALTER TABLE notes ADD COLUMN uid TEXT NOT NULL DEFAULT 'u'",
        "ALTER TABLE notes ADD COLUMN tag TEXT",
        "UPDATE notes SET tag='t'",
        "INSERT INTO notes VALUES ('n2', 'y', 'v', NULL)",
        "CREATE TABLE log (host TEXT, at TEXT)",
        "INSERT INTO log VALUES ('pc', '1')",
        "INSERT INTO log VALUES ('pc', '1')",
        "CREATE VIEW kepy_meta AS SELECT host FROM log",
        "CREATE INDEX notes_body ON notes (body)",
    )
    out = _apply(tmp_path, build_plan([a, b], mine=a), a, b)
    assert _select(out, "SELECT * FROM notes ORDER BY id") == [
        ("n1", "x", "u", "t"),
        ("n2", "y", "v", None),
    ]
    assert _select(out, "SELECT * FROM log") == [("pc", "1"), ("pc", "1")]
    assert _select(out, "SELECT host FROM kepy_meta") == [("pc",), ("pc",)]
    assert _select(out, "SELECT * FROM touched") == []
    assert _select(
        out,
        "SELECT name FROM sqlite_master WHERE type IN ('index', 'trigger') "
        "AND sql IS NOT NULL ORDER BY name",
    ) == [("notes_body",), ("touch",)]


def test_foreign_meta_keys_are_united(tmp_path):
    meta = "CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    a, b = _pair(tmp_path, meta)
    _run(b, "INSERT INTO _meta VALUES ('other_library', '1')")
    out = _apply(tmp_path, build_plan([a, b], mine=a), a, b)
    assert ("other_library", "1") in _select(out, "SELECT * FROM _meta")


@pytest.mark.parametrize(
    ("common", "change", "message"),
    [
        (
            "CREATE VIRTUAL TABLE idx USING fts5(body)",
            "INSERT INTO idx VALUES ('x')",
            "virtual table 'idx'",
        ),
        (NOTES, "CREATE VIEW v AS SELECT 1", "define it differently"),
        (
            NOTES,
            "DROP TABLE notes; CREATE TABLE notes (id TEXT, body TEXT)",
            "different primary keys",
        ),
        (
            "CREATE TABLE log (a TEXT)",
            "ALTER TABLE log ADD COLUMN b TEXT",
            "no primary key",
        ),
    ],
)
def test_what_cannot_be_united_is_refused_by_name(
    tmp_path, common, change, message
):
    a, b = _pair(tmp_path, common)
    if change.startswith("CREATE VIEW"):
        _run(a, "CREATE VIEW v AS SELECT 2")
    _run(b, *change.split("; "))
    with pytest.raises(ForeignTableError, match=message):
        build_plan([a, b], mine=a)


def test_a_column_that_cannot_be_added_is_refused(tmp_path):
    a, b = _pair(tmp_path, NOTES)
    _run(
        b,
        "DROP TABLE notes",
        "CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT, n TEXT NOT NULL)",
    )
    plan = build_plan([a, b], mine=a)
    with pytest.raises(ForeignTableError, match="NOT NULL"):
        _apply(tmp_path, plan, a, b)


def test_rows_that_break_a_constraint_are_refused(tmp_path):
    a, b = _pair(
        tmp_path, "CREATE TABLE tag (id INTEGER PRIMARY KEY, name UNIQUE)"
    )
    _run(a, "INSERT INTO tag VALUES (1, 'wall')")
    _run(b, "INSERT INTO tag VALUES (2, 'wall')")
    plan = build_plan([a, b], mine=a)
    with pytest.raises(ForeignTableError, match="constraint"):
        _apply(tmp_path, plan, a, b)
    assert not (tmp_path / "out.kepy").exists()


def test_an_unchanged_virtual_table_and_rows_without_a_key_are_kept(tmp_path):
    a, b = _pair(
        tmp_path,
        NOTES,
        "CREATE VIRTUAL TABLE idx USING fts5(body)",
        "INSERT INTO idx VALUES ('x')",
        "INSERT INTO notes VALUES (NULL, 'first')",
    )
    _run(b, "INSERT INTO notes VALUES (NULL, 'second')")
    out = _apply(tmp_path, build_plan([a, b], mine=a), a, b)
    assert _select(out, "SELECT body FROM notes ORDER BY body") == [
        ("first",),
        ("second",),
    ]
    assert _select(out, "SELECT body FROM idx") == [("x",)]


def test_an_index_the_united_rows_break_is_refused(tmp_path):
    a, b = _pair(tmp_path, NOTES)
    _run(a, "INSERT INTO notes VALUES ('n1', 'same')")
    _run(
        b,
        "INSERT INTO notes VALUES ('n2', 'same')",
        "CREATE UNIQUE INDEX one_body ON notes (body)",
    )
    plan = build_plan([a, b], mine=a)
    with pytest.raises(ForeignTableError, match="one_body"):
        _apply(tmp_path, plan, a, b)


@pytest.mark.parametrize(
    "change",
    [
        "CREATE TABLE extra (id TEXT)",
        "INSERT INTO notes VALUES ('n2', 'only here')",
        "INSERT INTO log VALUES ('again')",
    ],
)
def test_a_result_that_lost_something_is_not_published(
    tmp_path, monkeypatch, change
):
    a, b = _pair(
        tmp_path,
        NOTES,
        "CREATE TABLE log (host TEXT)",
        "INSERT INTO log VALUES ('again')",
    )
    _run(b, change)
    plan = build_plan([a, b], mine=a)
    monkeypatch.setattr(_writer, "write_foreign", lambda *args: None)
    with pytest.raises(VerificationError, match="were not kept"):
        _apply(tmp_path, plan, a, b)
    assert not (tmp_path / "out.kepy").exists()
