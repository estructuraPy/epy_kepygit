"""One-call version history of a document kept in a kepy store.

Each function opens the store, reads or restores, and closes it, so every
application that shows the history of a document shares one contract.
"""

from __future__ import annotations

from pathlib import Path

from epy_kepygit._design._store import KepyGit

__all__ = [
    "kepy_content",
    "kepy_diff",
    "kepy_restore",
    "kepy_version_diff",
    "kepy_versions",
]


def kepy_versions(db_path: str | Path, path: str) -> list[dict[str, object]]:
    """Return the version history of one document."""
    with KepyGit(db_path) as git:
        return [
            {
                "version": item.version,
                "sha256": item.sha256,
                "created_at": item.created_at,
                "changed": item.changed,
                "author": item.author,
            }
            for item in git.versions(path)
        ]


def kepy_content(db_path: str | Path, path: str, version: int) -> str:
    """Return the full text of one version."""
    with KepyGit(db_path) as git:
        return git.content(path, version)


def kepy_diff(db_path: str | Path, path: str, before: int, after: int) -> str:
    """Return the git-style line diff between two versions."""
    with KepyGit(db_path) as git:
        return git.diff(path, before, after)


def kepy_restore(
    db_path: str | Path, path: str, version: int, *, author: str
) -> int:
    """Append a version with an older version's text; return its number.

    ``author`` is who restores it and is required, as on every commit.
    """
    with KepyGit(db_path) as git:
        return git.restore(path, version, author=author).version


def kepy_version_diff(db_path: str | Path, path: str, version: int) -> str:
    """Return the stored diff of one version against its parent."""
    with KepyGit(db_path) as git:
        return git.version_diff(path, version)
