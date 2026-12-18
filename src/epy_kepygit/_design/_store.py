"""Mini-git versioning and diffs over a kepy store.

A document is an ordered list of content-addressed blocks. Each version
stores the block manifest; only the blocks that changed are written once,
so the store never keeps two copies of the same text and the history is
fully traceable. The diff between two versions is a git-style unified
line diff.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from epy_kepygit._core._emit import dumps_compact, is_legacy_layout
from epy_kepygit._core._text import (
    block_separator,
    blocks,
    diff_text,
    sha,
)

__all__ = ["KepyGit", "Version", "require_author"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kepy_blobs (
    sha256 TEXT PRIMARY KEY,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kepy_versions (
    path TEXT NOT NULL,
    version INTEGER NOT NULL,
    manifest TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    diff TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (path, version)
);
"""


def require_author(author: str) -> str:
    """Return ``author`` stripped, or refuse a blank one by name.

    Every version carries who made it; an empty author is never written.

    Raises:
        ValueError: When ``author`` is not a non-blank string.
    """
    if not isinstance(author, str) or not author.strip():
        raise ValueError(
            "the KepyGit revision author is required: pass author= with "
            "the name of who makes the revision; a blank author is never "
            "written"
        )
    return author.strip()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()  # noqa: UP017


@dataclass(frozen=True)
class Version:
    """One version of a document."""

    version: int
    sha256: str
    created_at: str
    changed: int
    author: str = ""


class KepyGit:
    """Version documents in a kepy SQLite store."""

    def __init__(self, db_path: str | Path | sqlite3.Connection) -> None:
        """Open or create the store at ``db_path``, or join a connection.

        Given an open ``sqlite3.Connection`` the store joins the caller's
        transaction: it creates its tables if needed, writes through that
        connection and never commits or closes it, so a version and the
        state it describes become durable together, in the caller's one
        commit (and vanish together on a rollback).
        """
        self._owned = not isinstance(db_path, sqlite3.Connection)
        if isinstance(db_path, sqlite3.Connection):
            self._conn = db_path
        else:
            self._path = Path(db_path)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._path)
        for statement in _SCHEMA.split(";"):
            if statement.strip():
                self._conn.execute(statement)
        columns = {
            str(row[1])
            for row in self._conn.execute("PRAGMA table_info(kepy_versions)")
        }
        if "diff" not in columns:
            self._conn.execute(
                "ALTER TABLE kepy_versions "
                "ADD COLUMN diff TEXT NOT NULL DEFAULT ''"
            )
        if "author" not in columns:
            self._conn.execute(
                "ALTER TABLE kepy_versions "
                "ADD COLUMN author TEXT NOT NULL DEFAULT ''"
            )

    def close(self) -> None:
        """Close the store (a joined connection stays open)."""
        if self._owned:
            self._conn.close()

    def _durable(self) -> None:
        """Commit when the store owns its connection; else leave it."""
        if self._owned:
            self._conn.commit()

    def __enter__(self) -> KepyGit:  # noqa: PYI034
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _latest(self, path: str) -> tuple[int, list[str]] | None:
        row = self._conn.execute(
            "SELECT version, manifest FROM kepy_versions "
            "WHERE path = ? ORDER BY version DESC LIMIT 1",
            (path,),
        ).fetchone()
        if row is None:
            return None
        return int(row[0]), json.loads(row[1])

    def _text(self, manifest: list[str]) -> str:
        parts: list[str] = []
        for digest in manifest:
            row = self._conn.execute(
                "SELECT text FROM kepy_blobs WHERE sha256 = ?", (digest,)
            ).fetchone()
            if row is None:
                raise KeyError(f"blob {digest} is missing")
            parts.append(row[0])
        return block_separator().join(parts)

    def commit(self, path: str, text: str, *, author: str) -> Version:
        """Record ``text`` as a new version of ``path`` when it changed.

        ``author`` is required: it names who made the revision and is
        stored beside the time.

        Raises:
            ValueError: When ``author`` is blank.
        """
        author = require_author(author)
        latest = self._latest(path)
        manifest = [sha(block) for block in blocks(text)]
        if latest is not None and latest[1] == manifest:
            version, _ = latest
            row = self._conn.execute(
                "SELECT sha256, created_at, author FROM kepy_versions "
                "WHERE path = ? AND version = ?",
                (path, version),
            ).fetchone()
            return Version(version, row[0], row[1], 0, str(row[2]))
        parent = latest[1] if latest is not None else []
        version = (latest[0] if latest is not None else 0) + 1
        for block, digest in zip(blocks(text), manifest, strict=True):
            self._conn.execute(
                "INSERT OR IGNORE INTO kepy_blobs(sha256, text) "
                "VALUES (?, ?)",
                (digest, block),
            )
        created = _now()
        parent_text = self._text(parent) if parent else ""
        delta = diff_text(parent_text, text, name=path)
        self._conn.execute(
            "INSERT INTO kepy_versions"
            "(path, version, manifest, sha256, created_at, diff, author) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                path,
                version,
                json.dumps(manifest),
                sha(text),
                created,
                delta,
                author,
            ),
        )
        self._durable()
        changed = len(set(manifest) - set(parent))
        return Version(version, sha(text), created, changed, author)

    def commit_value(
        self, path: str, value: Any, *, author: str
    ) -> Version:
        """Record a plain ``value`` as the canonical text of ``path``.

        The text is the compact-leaf layout, except for a document whose
        latest version is still in the earlier two-space layout: that one
        keeps it, so the new version differs from the last only where the
        value changed.
        """
        require_author(author)
        latest = self._latest(path)
        legacy = latest is not None and is_legacy_layout(
            self._text(latest[1])
        )
        text = (
            json.dumps(value, default=str, sort_keys=True, indent=2)
            if legacy
            else dumps_compact(value)
        )
        return self.commit(path, text, author=author)

    def paths(self) -> list[str]:
        """Return every document that carries versions."""
        rows = self._conn.execute(
            "SELECT DISTINCT path FROM kepy_versions ORDER BY path"
        ).fetchall()
        return [str(row[0]) for row in rows]

    def versions(self, path: str) -> list[Version]:
        """Return every version of ``path``, oldest first."""
        rows = self._conn.execute(
            "SELECT version, manifest, sha256, created_at, author "
            "FROM kepy_versions WHERE path = ? ORDER BY version",
            (path,),
        ).fetchall()
        result: list[Version] = []
        previous: set[str] = set()
        for version, manifest_json, digest, created, who in rows:
            manifest = json.loads(manifest_json)
            result.append(
                Version(
                    int(version),
                    digest,
                    created,
                    len(set(manifest) - previous),
                    str(who),
                )
            )
            previous = set(manifest)
        return result

    def content(self, path: str, version: int) -> str:
        """Return the full text of one version."""
        row = self._conn.execute(
            "SELECT manifest FROM kepy_versions "
            "WHERE path = ? AND version = ?",
            (path, version),
        ).fetchone()
        if row is None:
            raise KeyError(f"{path} has no version {version}")
        return self._text(json.loads(row[0]))

    def diff(self, path: str, before: int, after: int) -> str:
        """Return the git-style line diff between two versions."""
        old = self.content(path, before)
        new = self.content(path, after)
        return diff_text(old, new, name=path)

    def version_diff(self, path: str, version: int) -> str:
        """Return the stored diff of one version against its parent."""
        row = self._conn.execute(
            "SELECT diff FROM kepy_versions WHERE path = ? AND version = ?",
            (path, version),
        ).fetchone()
        if row is None:
            raise KeyError(f"{path} has no version {version}")
        return str(row[0])

    def restore(self, path: str, version: int, *, author: str) -> Version:
        """Append a version whose text is an older version's text.

        ``author`` is who restores it; it is required like on a commit.
        """
        return self.commit(path, self.content(path, version), author=author)

    def blob_count(self) -> int:
        """Return how many blocks the store keeps."""
        row = self._conn.execute("SELECT COUNT(*) FROM kepy_blobs").fetchone()
        return int(row[0])
