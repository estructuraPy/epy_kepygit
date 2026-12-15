"""Project identity of a kepy store: declared once, kept forever."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from epy_kepygit._design._errors import DifferentProjectError
from epy_kepygit._design._integrity import check_store
from epy_kepygit._design._settings import settings

__all__ = ["declare_project", "project_identity"]


def project_identity(path: str | Path) -> str | None:
    """Return the project id recorded in the store, if any."""
    target = Path(path)
    check_store(target)
    key = settings()["meta_keys"]["project_id"]
    conn = sqlite3.connect(f"{target.resolve().as_uri()}?mode=ro", uri=True)
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='_meta'"
        ).fetchone()
        if has is None:
            return None
        row = conn.execute(
            "SELECT value FROM _meta WHERE key=?", (key,)
        ).fetchone()
    finally:
        conn.close()
    return None if row is None else str(row[0])


def declare_project(path: str | Path, project_id: str | None = None) -> str:
    """Record the project identity in a store; never change it later.

    Call it once when a project is created. For an old store without an
    identity, call it only after the user confirmed which project the
    file belongs to; pass that project's id to join it.

    Raises:
        DifferentProjectError: The store already records another id.
    """
    current = project_identity(path)
    wanted = project_id or current or uuid.uuid4().hex
    if current is not None and current != wanted:
        raise DifferentProjectError(
            f"{Path(path).name} already records another project identity"
        )
    key = settings()["meta_keys"]["project_id"]
    conn = sqlite3.connect(Path(path))
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _meta "
            "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO _meta (key, value) VALUES (?, ?)",
            (key, wanted),
        )
        conn.commit()
    finally:
        conn.close()
    return wanted
