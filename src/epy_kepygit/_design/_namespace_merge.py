"""Keep assets and referenced content whole in a reconciled store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from epy_kepygit._core._namespace_rules import (
    contract,
    is_namespaced,
    iter_refs,
)
from epy_kepygit._design._integrity import open_readonly
from epy_kepygit._design._reader import Side
from epy_kepygit._design._store import ASSET_SCHEMA, KepyGit

__all__ = ["carry_namespaces"]


def _copy_assets(conn: sqlite3.Connection, side: Side) -> None:
    source = open_readonly(side.path)
    try:
        held = source.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'kepy_assets'"
        ).fetchone()
        rows = (
            source.execute("SELECT sha256, value FROM kepy_assets")
            if held
            else []
        )
        for digest, value in rows:
            conn.execute(ASSET_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO kepy_assets(sha256, value) "
                "VALUES (?, ?)",
                (digest, value),
            )
    finally:
        source.close()


def _missing(git: KepyGit) -> list[str]:
    """Return the hashes the latest documents reference and none holds."""
    held: set[str] = set()
    wanted: list[str] = []
    for path in git.paths():
        history = git.versions(path)
        held.update(v.sha256 for v in history)
        if is_namespaced(path):
            latest = json.loads(git.content(path, history[-1].version))
            wanted += [digest for _, digest in iter_refs(latest)]
    return [digest for digest in wanted if digest not in held]


def carry_namespaces(path: Path, sides: Sequence[Side], author: str) -> None:
    """Union the assets of ``sides`` and keep every referenced content.

    A reference names content by hash. When the merge dropped the version
    that held it, its text is appended as ``<path>.ref-<hash>``.
    """
    with KepyGit(path) as git:
        conn = sqlite3.connect(path)
        try:
            for side in sides:
                _copy_assets(conn, side)
            conn.commit()
        finally:
            conn.close()
        pending = _missing(git)
        while pending:
            digest = pending.pop()
            for side in sides:
                for doc, history in side.docs.items():
                    found = [v for v in history if v.sha256 == digest]
                    if found:
                        stem = digest[: contract()["ref_suffix_chars"]]
                        git.append(
                            f"{doc}.ref-{stem}", found[0].text, author=author
                        )
                        pending = _missing(git)
                        break
                else:
                    continue
                break
