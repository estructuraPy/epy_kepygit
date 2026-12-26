"""The scanner lists every absolute path a store holds."""

from __future__ import annotations

import gzip
import pickle
import sqlite3
from pathlib import PureWindowsPath

import pytest

from epy_kepygit import (
    AbsolutePathError,
    KepyGit,
    ProjectStore,
    find_absolute_paths,
)

LEAK = "C:\\Users\\someone\\model.ifc"


def test_state_history_documents_and_keys_are_scanned(tmp_path):
    db = tmp_path / "p.kepy"
    with KepyGit(db) as git:
        git.commit("notes", "kept at /home/someone/notes", author="a")
        git.commit_value("case", {"ifc": LEAK}, author="a")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value BLOB)")
    rows = {
        "plain": pickle.dumps({"f": LEAK}),
        "packed": gzip.compress(pickle.dumps(PureWindowsPath(LEAK))),
        "number": 3,
        "binary": b"\xff\xfe",
        "clean": pickle.dumps("a/b"),
    }
    conn.executemany("INSERT INTO state VALUES (?, ?)", rows.items())
    conn.commit()
    conn.close()
    found = find_absolute_paths(db)
    held = {(f.table, f.row) for f in found}
    assert ("state", "plain") in held
    assert ("state", "packed") in held
    assert not {("state", k) for k in ("number", "binary", "clean")} & held
    assert any(f.table == "kepy_blobs" and f.path == LEAK for f in found)
    assert any(f.path == "/home/someone/notes" for f in found)


def test_a_missing_store_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError):
        find_absolute_paths(tmp_path / "none.kepy")


def test_the_project_store_refuses_to_write_one(tmp_path):
    with ProjectStore(
        tmp_path / "p.kepy", library="epy_towers", author="a"
    ) as store:
        with pytest.raises(AbsolutePathError, match="ifc_path"):
            store.write("case", {"ifc_path": LEAK})
        with pytest.raises(AbsolutePathError):
            store.put_asset("drawing", LEAK.encode(), "image/svg+xml")
        store.put_asset("figure", b"\xff\xfe", "image/png")
    assert find_absolute_paths(tmp_path / "p.kepy") == []
