"""Shared builders: stores written the way the suite's canonical writer does.

``save_case`` follows the schema-2 case database exactly (``state``,
``_meta``, ``_blobs``, ``_versions``, ``_version_entries``); values are
pickled and optionally gzipped, a version is cut when the working view
differs from HEAD, and the next version is a patch bump.
"""

from __future__ import annotations

import gzip
import hashlib
import pickle
import sqlite3
from pathlib import Path
from typing import Any

import pytest

_DDL = (
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, "
    "value BLOB NOT NULL)",
    "CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, "
    "value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS _blobs (hash TEXT PRIMARY KEY, "
    "value BLOB NOT NULL, compressed INTEGER NOT NULL, "
    "size_bytes INTEGER NOT NULL, refcount INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS _versions (version TEXT PRIMARY KEY, "
    "major INTEGER NOT NULL, minor INTEGER NOT NULL, patch INTEGER NOT "
    "NULL, seq INTEGER NOT NULL, bump_type TEXT NOT NULL, message TEXT "
    "NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '', created_at "
    "TEXT NOT NULL, parent TEXT)",
    "CREATE TABLE IF NOT EXISTS _version_entries (version TEXT NOT NULL, "
    "key TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (version, key))",
)


def save_case(
    path: Path,
    payload: dict[str, Any],
    *,
    author: str,
    at: str,
    delete: tuple[str, ...] = (),
    compress: bool = False,
    commit: bool = True,
    project_id: str | None = None,
) -> Path:
    """Write ``payload`` into a case database and cut a version."""
    conn = sqlite3.connect(path)
    for statement in _DDL:
        conn.execute(statement)
    meta = {"schema_version": "2", "compressed": "1" if compress else "0"}
    if project_id is not None:
        meta["project_id"] = project_id
    for key, value in meta.items():
        conn.execute(
            "INSERT OR REPLACE INTO _meta VALUES (?, ?)", (key, value)
        )
    for key in delete:
        conn.execute("DELETE FROM state WHERE key=?", (key,))
    for key, value in payload.items():
        data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
        data = gzip.compress(data) if compress else data
        conn.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, data))
    if commit:
        _cut(conn, author, at, compress)
    conn.commit()
    conn.close()
    return path


def _cut(conn: sqlite3.Connection, author: str, at: str, flag: bool) -> None:
    head = conn.execute(
        "SELECT value FROM _meta WHERE key='head_version'"
    ).fetchone()
    patch = (
        int(
            conn.execute(
                "SELECT COALESCE(MAX(patch), 0) FROM _versions"
            ).fetchone()[0]
        )
        + 1
    )
    seq = (
        int(
            conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM _versions"
            ).fetchone()[0]
        )
        + 1
    )
    name = f"0_0_{patch}"
    conn.execute(
        "INSERT INTO _versions VALUES (?, 0, 0, ?, ?, 'fix', '', ?, ?, ?)",
        (name, patch, seq, author, at, head[0] if head else None),
    )
    for key, value in conn.execute("SELECT key, value FROM state").fetchall():
        digest = hashlib.sha256(value).hexdigest()
        conn.execute(
            "INSERT OR IGNORE INTO _blobs VALUES (?, ?, ?, ?, 0)",
            (digest, value, int(flag), len(value)),
        )
        conn.execute(
            "UPDATE _blobs SET refcount = refcount + 1 WHERE hash=?",
            (digest,),
        )
        conn.execute(
            "INSERT INTO _version_entries VALUES (?, ?, ?)",
            (name, key, digest),
        )
    conn.execute(
        "INSERT OR REPLACE INTO _meta VALUES ('head_version', ?)", (name,)
    )


def read_case(path: Path) -> dict[str, Any]:
    """Return the working view of a case database, unpickled."""
    conn = sqlite3.connect(path)
    try:
        flag = conn.execute(
            "SELECT value FROM _meta WHERE key='compressed'"
        ).fetchone()
        rows = conn.execute("SELECT key, value FROM state").fetchall()
    finally:
        conn.close()
    packed = flag is not None and flag[0] == "1"
    return {
        key: pickle.loads(gzip.decompress(v) if packed else v)  # noqa: S301
        for key, v in rows
    }


@pytest.fixture
def case_pair(tmp_path: Path) -> tuple[Path, Path]:
    """Two copies of one project that then diverge.

    Base (alice, t1): wall=1, slab=2, notes="n", logo=b"L".
    ``a.kepy`` (bob, t3): wall=10, extra_a=1; ``b.kepy`` (carol, t4):
    slab=20, notes deleted, extra_b=2.
    """
    base = save_case(
        tmp_path / "base.kepy",
        {"wall": 1, "slab": 2, "notes": "n", "logo": b"L"},
        author="alice",
        at="2026-01-01T10:00:00+00:00",
    )
    first = tmp_path / "a.kepy"
    second = tmp_path / "b.kepy"
    first.write_bytes(base.read_bytes())
    second.write_bytes(base.read_bytes())
    save_case(
        first,
        {"wall": 10, "extra_a": 1},
        author="bob",
        at="2026-01-02T10:00:00+00:00",
    )
    save_case(
        second,
        {"slab": 20, "extra_b": 2},
        author="carol",
        at="2026-01-03T10:00:00+00:00",
        delete=("notes",),
    )
    return first, second
