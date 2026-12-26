"""The canonical text of a plain value, in the suite's compact-leaf layout.

A container whose items are all scalars or flat lists of scalars is a leaf
and stays on one line; only containers that hold further containers are
indented, two spaces a level. Keys are sorted, so the text is stable and
diffs line by line. It parses with ``json.loads``. A value that JSON cannot
carry is refused by its key path: the caller hands plain data.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["dumps_compact"]

_INDENT = "  "


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _flat(value: Any) -> bool:
    return isinstance(value, list) and all(_scalar(item) for item in value)


def _leaf(value: Any) -> bool:
    items = value.values() if isinstance(value, dict) else value
    return all(_scalar(item) or _flat(item) for item in items)


def _first_unserializable(value: Any, path: str) -> str | None:
    """``path (type)`` of the first item JSON cannot carry, or ``None``."""
    if _scalar(value):
        return None
    if isinstance(value, dict):
        items = (
            (f"{path}.{key}" if path else str(key), item)
            for key, item in value.items()
        )
    elif isinstance(value, (list, tuple)):
        items = (
            (f"{path}[{index}]", item) for index, item in enumerate(value)
        )
    else:
        kind = type(value)
        return f"{path or 'the value'} ({kind.__module__}.{kind.__qualname__})"
    return next(
        filter(
            None, (_first_unserializable(item, key) for key, item in items)
        ),
        None,
    )


def _dump(value: Any, level: int) -> str:
    if _scalar(value):
        return json.dumps(value, ensure_ascii=False)
    if _leaf(value):
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    pad = _INDENT * level
    inner = _INDENT * (level + 1)
    if isinstance(value, dict):
        rows = [
            f"{inner}{json.dumps(key, ensure_ascii=False)}: "
            f"{_dump(item, level + 1)}"
            for key, item in value.items()
        ]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    rows = [f"{inner}{_dump(item, level + 1)}" for item in value]
    return "[\n" + ",\n".join(rows) + f"\n{pad}]"


def dumps_compact(value: Any) -> str:
    """Return ``value`` as canonical compact-leaf JSON text.

    The top-level container is always expanded; it holds the leaves.

    Raises:
    ------
    TypeError
        When an item is not JSON data, naming its key path and type.
    """
    try:
        plain = json.loads(json.dumps(value, sort_keys=True))
    except TypeError as error:
        found = _first_unserializable(value, "")
        if found is None:
            raise
        raise TypeError(
            f"{found} is not JSON serializable; hand dumps_compact plain data"
        ) from error
    if _scalar(plain) or not plain:
        return json.dumps(plain, ensure_ascii=False)
    pad = ""
    inner = _INDENT
    if isinstance(plain, dict):
        rows = [
            f"{inner}{json.dumps(key, ensure_ascii=False)}: {_dump(item, 1)}"
            for key, item in plain.items()
        ]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    rows = [f"{inner}{_dump(item, 1)}" for item in plain]
    return "[\n" + ",\n".join(rows) + f"\n{pad}]"
