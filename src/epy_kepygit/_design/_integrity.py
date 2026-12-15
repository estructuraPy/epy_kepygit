"""Integrity check before a store is read: refuse unsafe files by name."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

from epy_kepygit._design._errors import (
    StoreBusyError,
    StoreCorruptError,
    StoreTruncatedError,
    UnsupportedStoreError,
)
from epy_kepygit._design._settings import settings

__all__ = ["check_store", "file_sha256", "open_readonly"]

_HEADER = 100
_PAGE_SIZE = slice(16, 18)
_CHANGE_COUNTER = slice(24, 28)
_PAGE_COUNT = slice(28, 32)
_VALID_FOR = slice(92, 96)
_BIG_PAGE = 65536


def file_sha256(path: Path) -> str:
    """Return the SHA-256 of the file's bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open the store read-only; it can never be modified through it."""
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _stat(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def check_store(path: Path) -> str:
    """Refuse an unsafe store and return the SHA-256 of a safe one.

    Raises:
        UnsupportedStoreError: Missing, not a file, or not SQLite.
        StoreBusyError: A journal or WAL is pending, or the file changed
            while it was observed.
        StoreTruncatedError: Shorter than its own header declares.
        StoreCorruptError: SQLite's quick check fails.
    """
    cfg = settings()
    if not path.is_file():
        raise UnsupportedStoreError(f"{path.name}: not a file")
    for suffix in cfg["sidecar_suffixes"]:
        side = path.with_name(path.name + suffix)
        if side.is_file() and side.stat().st_size > 0:
            raise StoreBusyError(
                f"{path.name}: {side.name} is pending; another process "
                "is writing the store"
            )
    first = _stat(path)
    with path.open("rb") as handle:
        head = handle.read(_HEADER)
    magic = str(cfg["sqlite_magic"]).encode("ascii")
    if first[0] == 0 or (0 < len(head) < _HEADER):
        raise StoreTruncatedError(f"{path.name}: shorter than a header")
    if not head.startswith(magic):
        raise UnsupportedStoreError(f"{path.name}: not a SQLite store")
    page = int.from_bytes(head[_PAGE_SIZE], "big")
    page = _BIG_PAGE if page == 1 else page
    pages = int.from_bytes(head[_PAGE_COUNT], "big")
    trusted = head[_CHANGE_COUNTER] == head[_VALID_FOR] and pages > 0
    if first[0] % page or (trusted and first[0] < page * pages):
        raise StoreTruncatedError(
            f"{path.name}: {first[0]} bytes, header declares "
            f"{page * pages}; the file is partially synced"
        )
    time.sleep(float(cfg["stable_check_seconds"]))
    if _stat(path) != first:
        raise StoreBusyError(f"{path.name}: changed while observed")
    try:
        conn = open_readonly(path)
        try:
            verdict = conn.execute("PRAGMA quick_check").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as error:
        raise StoreCorruptError(f"{path.name}: {error}") from error
    if verdict is None or verdict[0] != "ok":
        raise StoreCorruptError(f"{path.name}: integrity check failed")
    return file_sha256(path)
