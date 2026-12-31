"""Read a kepy store into a :class:`Side`, never touching its bytes.

Two physical layouts live in the same SQLite file and are both read:
the suite's case database (``state`` / ``_versions`` /
``_version_entries`` / ``_blobs`` / ``_meta``) and this library's
document store (``kepy_versions`` / ``kepy_blobs``).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from epy_kepygit._core._pickles import logical_digest
from epy_kepygit._core._text import block_separator
from epy_kepygit._design._errors import (
    InputChangedError,
    UnsupportedStoreError,
)
from epy_kepygit._design._foreign import Foreign, read_foreign
from epy_kepygit._design._integrity import (
    check_store,
    file_sha256,
    open_readonly,
)
from epy_kepygit._design._settings import settings

__all__ = [
    "DocVersion",
    "Entry",
    "Side",
    "VersionRec",
    "read_side",
    "read_version_entries",
]


@dataclass(frozen=True)
class Entry:
    """One stored value of the working view."""

    stored: bytes
    compressed: bool
    digest: str


@dataclass(frozen=True)
class VersionRec:
    """One row of ``_versions`` with its identity and entries."""

    name: str
    seq: int
    bump_type: str
    message: str
    author: str
    created_at: str
    parents: tuple[str, ...]
    fingerprint: str
    entries: dict[str, str] = field(compare=False)


@dataclass(frozen=True)
class DocVersion:
    """One version of a document of the document store."""

    version: int
    sha256: str
    created_at: str
    fingerprint: str
    text: str
    author: str = ""


@dataclass
class Side:
    """Everything reconciliation needs to know about one file."""

    label: str
    path: Path
    sha256: str
    project_id: str | None
    compressed: bool
    versions: dict[str, VersionRec]
    head: str | None
    state: dict[str, Entry]
    docs: dict[str, list[DocVersion]]
    foreign: Foreign

    def history(self) -> set[str]:
        """Return the fingerprints of every version and doc version."""
        found = {rec.fingerprint for rec in self.versions.values()}
        for items in self.docs.values():
            found.update(item.fingerprint for item in items)
        return found


def _has(conn: sqlite3.Connection, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
        is not None
    )


def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    if not _has(conn, "_meta"):
        return None
    row = conn.execute(
        "SELECT value FROM _meta WHERE key=?", (key,)
    ).fetchone()
    return None if row is None else str(row[0])


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _versions(conn: sqlite3.Connection) -> dict[str, VersionRec]:
    if not _has(conn, "_versions"):
        return {}
    entries: dict[str, dict[str, str]] = {}
    if _has(conn, "_version_entries"):
        for version, key, digest in conn.execute(
            "SELECT version, key, hash FROM _version_entries"
        ):
            entries.setdefault(version, {})[key] = digest
    rows = conn.execute(
        "SELECT version, seq, bump_type, message, author, created_at, "
        "parent FROM _versions ORDER BY seq"
    ).fetchall()
    extra: dict[str, list[str]] = {}
    if _has(conn, "_version_parents"):
        for version, parent in conn.execute(
            "SELECT version, parent FROM _version_parents "
            "ORDER BY version, ordinal"
        ):
            extra.setdefault(version, []).append(parent)
    found: dict[str, VersionRec] = {}
    prints: dict[str, str] = {}
    for name, seq, bump, message, author, created, parent in rows:
        parents = tuple(extra.get(name, [parent] if parent else []))
        held = entries.get(name, {})
        body = _digest(*(f"{key}={held[key]}" for key in sorted(held)))
        prints[name] = _digest(
            created,
            author,
            body,
            *(prints.get(item, "?" + item) for item in parents),
        )
        found[name] = VersionRec(
            name,
            int(seq),
            bump,
            message,
            author,
            created,
            parents,
            prints[name],
            held,
        )
    return found


def _state(conn: sqlite3.Connection, compressed: bool) -> dict[str, Entry]:
    if not _has(conn, "state"):
        return {}
    return {
        key: Entry(bytes(value), compressed, logical_digest(value, compressed))
        for key, value in conn.execute("SELECT key, value FROM state")
    }


def _docs(conn: sqlite3.Connection) -> dict[str, list[DocVersion]]:
    if not _has(conn, "kepy_versions"):
        return {}
    result: dict[str, list[DocVersion]] = {}
    chains: dict[str, str] = {}
    has_author = any(
        row[1] == "author"
        for row in conn.execute("PRAGMA table_info(kepy_versions)")
    )
    who = "author" if has_author else "'' AS author"
    rows = conn.execute(
        f"SELECT path, version, manifest, sha256, created_at, {who} "
        "FROM kepy_versions ORDER BY path, version"
    ).fetchall()
    for path, version, manifest, digest, created, author in rows:
        parts = []
        for block in json.loads(manifest):
            row = conn.execute(
                "SELECT text FROM kepy_blobs WHERE sha256=?", (block,)
            ).fetchone()
            if row is None:
                raise UnsupportedStoreError(
                    f"document {path!r} v{version}: block {block} missing"
                )
            parts.append(row[0])
        chain = _digest(chains.get(path, ""), created, digest)
        chains[path] = chain
        result.setdefault(path, []).append(
            DocVersion(
                int(version),
                digest,
                created,
                chain,
                block_separator().join(parts),
                str(author),
            )
        )
    return result


def read_side(path: str | Path, label: str) -> Side:
    """Check a store and read it completely.

    Raises:
        UnsafeStoreError: The file is busy, truncated, corrupt or not a
            store (see the subclasses).
        UnsupportedStoreError: The store has an unknown schema or
            neither layout.
        InputChangedError: The bytes changed while they were read.
    """
    cfg = settings()
    keys = cfg["meta_keys"]
    target = Path(path)
    before = check_store(target)
    conn = open_readonly(target)
    try:
        schema = _meta(conn, keys["schema"])
        if schema is not None and schema != cfg["canonical_schema_version"]:
            raise UnsupportedStoreError(
                f"{target.name}: schema {schema!r} is not read here"
            )
        if not (_has(conn, "state") or _has(conn, "kepy_versions")):
            raise UnsupportedStoreError(
                f"{target.name}: neither a case nor a document store"
            )
        compressed = _meta(conn, keys["compressed"]) == "1"
        side = Side(
            label,
            target,
            before,
            _meta(conn, keys["project_id"]),
            compressed,
            _versions(conn),
            _meta(conn, keys["head"]),
            _state(conn, compressed),
            _docs(conn),
            read_foreign(conn),
        )
    finally:
        conn.close()
    if file_sha256(target) != before:
        raise InputChangedError(f"{target.name}: changed while read")
    return side


def read_version_entries(side: Side, version: str) -> dict[str, Entry]:
    """Read the entries one version of ``side`` held, from its file."""
    held = side.versions[version].entries
    conn = open_readonly(side.path)
    try:
        found: dict[str, Entry] = {}
        for key, digest in held.items():
            row = conn.execute(
                "SELECT value, compressed FROM _blobs WHERE hash=?",
                (digest,),
            ).fetchone()
            if row is None:
                raise UnsupportedStoreError(
                    f"{side.path.name}: blob {digest} of {version} missing"
                )
            stored, flag = bytes(row[0]), bool(row[1])
            found[key] = Entry(stored, flag, logical_digest(stored, flag))
        return found
    finally:
        conn.close()
