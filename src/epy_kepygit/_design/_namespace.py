"""The project store under the namespace contract.

One project keeps one ``.kepy``. Each library writes only documents of its
own namespace and reads every namespace. A record another library owns is
referenced, not copied. Every write is a version with its author, and a
document holds only plain data. Binary content (figures, IFC, PDF) is
stored once by its hash and described by an asset document.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any

from epy_kepygit._core._emit import dumps_compact
from epy_kepygit._core._namespace_rules import (
    NamespaceError,
    check_library,
    check_name,
    check_plain,
    contract,
    is_namespaced,
    iter_refs,
    make_ref,
)
from epy_kepygit._core._paths import refuse_absolute
from epy_kepygit._core._text import sha
from epy_kepygit._design._store import (
    ASSET_SCHEMA,
    KepyGit,
    Version,
    require_author,
)

__all__ = ["ProjectStore"]


def _as_text(data: bytes) -> str:
    """Return a text asset (SVG, IFC, HTML) as text; a binary one as empty."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return ""


class ProjectStore:
    """One library's door into the project ``.kepy``."""

    def __init__(
        self,
        db_path: str | Path | sqlite3.Connection,
        *,
        library: str,
        author: str | None = None,
    ) -> None:
        """Open the store for ``library``; ``author`` signs every write.

        Reading needs no author; a write without one is refused.

        Given an open ``sqlite3.Connection`` the writes join the caller's
        transaction and are never committed here.

        Raises:
            NamespaceError: ``library`` is not a suite library name.
        """
        self.library = check_library(library)
        self.author = "" if author is None else author
        self._owned = not isinstance(db_path, sqlite3.Connection)
        if isinstance(db_path, sqlite3.Connection):
            self._conn = db_path
        else:
            path = Path(db_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                path, timeout=contract()["busy_timeout_seconds"]
            )
        self._git = KepyGit(self._conn)
        self._conn.execute(ASSET_SCHEMA)

    def close(self) -> None:
        """Close the store (a joined connection stays open)."""
        if self._owned:
            self._conn.close()

    def __enter__(self) -> ProjectStore:  # noqa: PYI034
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        """Make the enclosed writes all happen or none."""
        if not self._conn.in_transaction:
            self._conn.execute("BEGIN IMMEDIATE")
        self._conn.execute("SAVEPOINT project_store")
        try:
            yield
        except BaseException:
            self._conn.execute("ROLLBACK TO project_store")
            self._conn.execute("RELEASE project_store")
            if self._owned:
                self._conn.rollback()
            raise
        self._conn.execute("RELEASE project_store")
        if self._owned:
            self._conn.commit()

    # -- reading ----------------------------------------------------------

    def paths(self, library: str | None = None) -> list[str]:
        """Return the namespaced documents, of one library or of all."""
        separator = contract()["path_separator"]
        prefix = "" if library is None else check_library(library) + separator
        return [
            path
            for path in self._git.paths()
            if is_namespaced(path) and path.startswith(prefix)
        ]

    def versions(self, path: str) -> list[Version]:
        """Return every version of ``path``, oldest first."""
        return self._git.versions(path)

    def read(self, path: str, version: int | None = None) -> Any:
        """Return the stored value of ``path`` (the latest by default).

        References stay references; :meth:`resolve` expands them.

        Raises:
            KeyError: The document or the version does not exist.
        """
        if version is None:
            history = self._git.versions(path)
            if not history:
                raise KeyError(f"{path} is not stored")
            version = history[-1].version
        return json.loads(self._git.content(path, version))

    def reference(self, path: str, version: int | None = None) -> dict:
        """Return the record that points at one version of ``path``.

        The record names the content by its SHA-256, so it stays valid when
        two copies of a project are reconciled.
        """
        history = self._git.versions(path)
        found = [v for v in history if version in (None, v.version)]
        if not found:
            raise KeyError(f"{path} has no such version")
        return make_ref(path, found[-1].sha256)

    def _referenced(self, path: str, digest: str) -> str:
        """Return the text a reference points at, or refuse it as dangling."""
        row = self._conn.execute(
            "SELECT path, version FROM kepy_versions WHERE sha256 = ? "
            "ORDER BY path = ? DESC LIMIT 1",
            (digest, path),
        ).fetchone()
        if row is None:
            raise NamespaceError(
                f"dangling reference to {path}: no stored version has "
                f"the content {digest}"
            )
        return self._git.content(str(row[0]), int(row[1]))

    def resolve(self, value: Any) -> Any:
        """Return ``value`` with every reference replaced by its target."""
        keys = contract()["ref_keys"]
        if isinstance(value, dict):
            if keys["path"] in value:
                target = self._referenced(
                    value[keys["path"]], value[keys["sha"]]
                )
                return self.resolve(json.loads(target))
            return {key: self.resolve(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.resolve(item) for item in value]
        return value

    def diff(self, path: str, before: int, after: int) -> str:
        """Return the git-style line diff between two versions."""
        return self._git.diff(path, before, after)

    # -- writing ----------------------------------------------------------

    def _copies(self) -> dict[str, str]:
        """Map the latest content hash of each foreign document to it."""
        own = self.library + contract()["path_separator"]
        rows = self._conn.execute(
            "SELECT path, sha256 FROM kepy_versions AS v WHERE version = "
            "(SELECT MAX(version) FROM kepy_versions WHERE path = v.path)"
        ).fetchall()
        return {
            str(digest): str(path)
            for path, digest in rows
            if is_namespaced(path) and not str(path).startswith(own)
        }

    def _refuse_copies(self, value: Any, name: str) -> None:
        """Refuse a value, or a field, that another namespace already holds."""
        foreign = self._copies()
        parts = [(name, value)]
        if isinstance(value, dict):
            parts += [(f"{name}.{key}", item) for key, item in value.items()]
        for label, item in parts:
            if not isinstance(item, (dict, list)):
                continue
            text = dumps_compact(item)
            owner = foreign.get(sha(text))
            if owner and len(text) >= contract()["min_duplicate_chars"]:
                raise NamespaceError(
                    f"{label} is a copy of {owner}: store it once and use "
                    f"reference({owner!r})"
                )

    def write(self, name: str, value: Any) -> Version:
        """Record ``value`` as a new version of ``name`` when it changed.

        Raises:
            NamespaceError: The name is not this library's, a reference
                dangles, or the value copies another library's record.
            TypeError: The value is not plain data.
        """
        return self.write_many({name: value})[name]

    def write_many(self, values: Mapping[str, Any]) -> dict[str, Version]:
        """Record several documents in one transaction: all of them or none."""
        author = require_author(self.author)
        checked = []
        for name, value in values.items():
            path = check_name(name, self.library)
            check_plain(value)
            refuse_absolute(path, value)
            checked.append((name, path, value))
        made: dict[str, Version] = {}
        with self._transaction():
            for name, path, value in checked:
                for target, digest in iter_refs(value):
                    self._referenced(target, digest)
                self._refuse_copies(value, path)
                made[name] = self._git.append(
                    path, dumps_compact(value), author=author
                )
        return made

    def restore(self, name: str, version: int) -> Version:
        """Append the content of an older version of ``name`` as a new one."""
        path = check_name(name, self.library)
        with self._transaction():
            return self._git.append(
                path, self._git.content(path, version), author=self.author
            )

    # -- binary assets ----------------------------------------------------

    def put_asset(self, name: str, data: bytes, media_type: str) -> Version:
        """Store ``data`` once by its hash and describe it as ``name``.

        Raises:
            TypeError: ``data`` is not ``bytes``.
            NamespaceError: The name is not this library's, or another
                namespace already describes the same content.
        """
        if type(data) is not bytes:
            raise TypeError(f"{name}: an asset is bytes, not {type(data)}")
        keys = contract()["asset_keys"]
        digest = sha256(data).hexdigest()
        record = {
            keys["sha"]: digest,
            keys["bytes"]: len(data),
            keys["media_type"]: media_type,
        }
        path = check_name(name, self.library)
        check_plain(record)
        refuse_absolute(path, record)
        refuse_absolute(path, _as_text(data))
        own = self.library + contract()["path_separator"]
        for other in self.paths():
            if not other.startswith(own) and self._asset_of(other) == digest:
                raise NamespaceError(
                    f"{path} is a copy of {other}: store it once and use "
                    f"reference({other!r})"
                )
        with self._transaction():
            self._git.put_blob(data)
            return self._git.append(
                path, dumps_compact(record), author=self.author
            )

    def _asset_of(self, path: str) -> str | None:
        value = self.read(path)
        key = contract()["asset_keys"]["sha"]
        return value.get(key) if isinstance(value, dict) else None

    def read_asset(self, path: str, version: int | None = None) -> bytes:
        """Return the bytes of the asset document ``path``.

        ``path`` may also be a document holding a reference to an asset
        document; it is resolved first.

        Raises:
            KeyError: The document is not an asset or its bytes are missing.
        """
        record = self.resolve(self.read(path, version))
        key = contract()["asset_keys"]["sha"]
        if not isinstance(record, dict) or key not in record:
            raise KeyError(f"{path} is not an asset")
        row = self._conn.execute(
            "SELECT value FROM kepy_assets WHERE sha256 = ?", (record[key],)
        ).fetchone()
        if row is None:
            raise KeyError(f"{path}: the bytes of {record[key]} are missing")
        return bytes(row[0])
