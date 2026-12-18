"""The canonical text of a plain value, in the suite's compact-leaf layout.

A container whose items are all scalars or flat lists of scalars is a leaf
and stays on one line; only containers that hold further containers are
indented, two spaces a level. Keys are sorted and values that JSON cannot
carry (dates, arrays, dataclasses) are written as their ``str``, so the
text is stable and diffs line by line. It parses with ``json.loads``.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["dumps_compact", "is_legacy_layout"]

_INDENT = "  "


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _flat(value: Any) -> bool:
    return isinstance(value, list) and all(_scalar(item) for item in value)


def _leaf(value: Any) -> bool:
    items = value.values() if isinstance(value, dict) else value
    return all(_scalar(item) or _flat(item) for item in items)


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
    """
    plain = json.loads(json.dumps(value, default=str, sort_keys=True))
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


def is_legacy_layout(text: str) -> bool:
    """Say whether ``text`` is the earlier two-space ``json.dumps`` layout.

    Stores written before the compact layout hold that text; a writer keeps
    it for such a document so one commit never rewrites every line.
    """
    try:
        value = json.loads(text)
    except ValueError:
        return False
    legacy = json.dumps(value, sort_keys=True, indent=2)
    return text == legacy and text != dumps_compact(value)
