"""Mini-git versioning and diffs over a kepy store.

A document is an ordered list of content-addressed blocks. Each version
stores the block manifest; only the blocks that changed are written once,
so the store never keeps two copies of the same text and the history is
fully traceable. The diff between two versions is a git-style unified
line diff.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import unified_diff
from pathlib import Path

__all__ = ["KepyGit", "Version", "diff_text"]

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
    PRIMARY KEY (path, version)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()  # noqa: UP017


def _blocks(text: str) -> list[str]:
    return text.split("\n\n")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def diff_text(old: str, new: str, *, name: str = "document") -> str:
    """Return a unified, line-by-line diff between two texts."""
    return "\n".join(
        unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile=f"{name} (before)",
            tofile=f"{name} (after)",
            lineterm="",
        )
    )


@dataclass(frozen=True)
class Version:
    """One version of a document."""

    version: int
    sha256: str
    created_at: str
    changed: int


class KepyGit:
    """Version documents in a kepy SQLite store."""

    def __init__(self, db_path: str | Path) -> None:
        """Open or create the store at ``db_path``."""
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path)
        self._conn.executescript(_SCHEMA)
        columns = {
            str(row[1])
            for row in self._conn.execute(
                "PRAGMA table_info(kepy_versions)"
            )
        }
        if "diff" not in columns:
            self._conn.execute(
                "ALTER TABLE kepy_versions ADD COLUMN "
                "diff TEXT NOT NULL DEFAULT ''"
            )

    def close(self) -> None:
        """Close the store."""
        self._conn.close()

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
        for sha in manifest:
            row = self._conn.execute(
                "SELECT text FROM kepy_blobs WHERE sha256 = ?", (sha,)
            ).fetchone()
            if row is None:
                raise KeyError(f"blob {sha} is missing")
            parts.append(row[0])
        return "\n\n".join(parts)

    def commit(self, path: str, text: str) -> Version:
        """Record ``text`` as a new version of ``path`` when it changed."""
        latest = self._latest(path)
        manifest = [_sha(block) for block in _blocks(text)]
        if latest is not None and latest[1] == manifest:
            version, _ = latest
            row = self._conn.execute(
                "SELECT sha256, created_at FROM kepy_versions "
                "WHERE path = ? AND version = ?",
                (path, version),
            ).fetchone()
            return Version(version, row[0], row[1], 0)
        parent = latest[1] if latest is not None else []
        version = (latest[0] if latest is not None else 0) + 1
        for block, sha in zip(_blocks(text), manifest):
            self._conn.execute(
                "INSERT OR IGNORE INTO kepy_blobs(sha256, text) "
                "VALUES (?, ?)",
                (sha, block),
            )
        created = _now()
        parent_text = self._text(parent) if parent else ""
        delta = diff_text(parent_text, text, name=path)
        self._conn.execute(
            "INSERT INTO kepy_versions"
            "(path, version, manifest, sha256, created_at, diff) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                path,
                version,
                json.dumps(manifest),
                _sha(text),
                created,
                delta,
            ),
        )
        self._conn.commit()
        changed = len(set(manifest) - set(parent))
        return Version(version, _sha(text), created, changed)

    def paths(self) -> list[str]:
        """Return every document that carries versions."""
        rows = self._conn.execute(
            "SELECT DISTINCT path FROM kepy_versions ORDER BY path"
        ).fetchall()
        return [str(row[0]) for row in rows]

    def versions(self, path: str) -> list[Version]:
        """Return every version of ``path``, oldest first."""
        rows = self._conn.execute(
            "SELECT version, manifest, sha256, created_at "
            "FROM kepy_versions WHERE path = ? ORDER BY version",
            (path,),
        ).fetchall()
        result: list[Version] = []
        previous: set[str] = set()
        for version, manifest_json, sha, created in rows:
            manifest = json.loads(manifest_json)
            result.append(
                Version(
                    int(version),
                    sha,
                    created,
                    len(set(manifest) - previous),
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
            "SELECT diff FROM kepy_versions "
            "WHERE path = ? AND version = ?",
            (path, version),
        ).fetchone()
        if row is None:
            raise KeyError(f"{path} has no version {version}")
        return str(row[0])

    def restore(self, path: str, version: int) -> Version:
        """Append a version whose text is an older version's text."""
        return self.commit(path, self.content(path, version))

    def blob_count(self) -> int:
        """Return how many blocks the store keeps."""
        row = self._conn.execute("SELECT COUNT(*) FROM kepy_blobs").fetchone()
        return int(row[0])
