"""List the absolute local paths held anywhere inside a ``.kepy``."""

from __future__ import annotations

import gzip
import json
import pickletools
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from epy_kepygit._core._paths import absolute_paths, iter_strings
from epy_kepygit._design._integrity import open_readonly

__all__ = ["PathFinding", "find_absolute_paths"]

_GZIP = b"\x1f\x8b"
_PICKLE = b"\x80"


@dataclass(frozen=True, order=True)
class PathFinding:
    """One absolute path: the table and row that hold it."""

    table: str
    row: str
    column: str
    path: str


def _strings(value: object) -> Iterator[str]:
    """Yield the strings a stored cell carries, without unpickling it."""
    if isinstance(value, bytes):
        data = gzip.decompress(value) if value.startswith(_GZIP) else value
        if data.startswith(_PICKLE):
            for _, argument, _ in pickletools.genops(data):
                if isinstance(argument, str):
                    yield argument
            return
        try:
            value = data.decode("utf-8")
        except UnicodeDecodeError:
            return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except ValueError:
        yield value
        return
    for _, text in iter_strings(parsed):
        yield text


def find_absolute_paths(kepy_path: str | Path) -> list[PathFinding]:
    """Return every absolute local path inside ``kepy_path``, read only.

    Every table is read, the version history included. A writer regenerates a
    committed ``.kepy`` until this list is empty; deleting the key is not
    enough because the history keeps the old value.

    Raises:
        FileNotFoundError: There is no file at ``kepy_path``.
    """
    path = Path(kepy_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    found: set[PathFinding] = set()
    conn = open_readonly(path)
    try:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        ]
        for table in tables:
            cursor = conn.execute(f'SELECT * FROM "{table}"')
            columns = [item[0] for item in cursor.description]
            for cells in cursor:
                for column, cell in zip(columns, cells, strict=True):
                    for text in _strings(cell):
                        for hit in absolute_paths(text):
                            found.add(
                                PathFinding(table, str(cells[0]), column, hit)
                            )
    finally:
        conn.close()
    return sorted(found)
