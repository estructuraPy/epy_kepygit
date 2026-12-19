"""The one ``.epyson`` text format: compact-leaf emitter, reader and writer.

A dict whose values are all scalars or flat lists of scalars stays on ONE line;
only containers holding further containers are indented
(``json.dump(indent=2)``
expands every level and is never used for data a human reads). Key order is
kept. The body of :func:`dumps_epyson` is the suite's single emitter.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

__all__ = ["SUFFIXES", "dumps_epyson", "read_epyson", "write_epyson"]

#: The two suffixes of the one text family (library data, project files).
SUFFIXES = (".epyson", ".epyx")


def _checked(path: Path | str) -> Path:
    """Return ``path`` when its suffix is one of :data:`SUFFIXES`, else refuse by name."""
    path = Path(path)
    if path.suffix not in SUFFIXES:
        raise ValueError(
            f"{path}: an epyson file must end in one of {list(SUFFIXES)}, "
            f"not {path.suffix!r}"
        )
    return path


_SCALARS = (str, int, float, bool)


# --------------------------------------------------------------------------- #
# Compact epyson I/O (leaf dicts on one line)
# --------------------------------------------------------------------------- #
def _is_scalar(value: Any) -> bool:
    """Report whether ``value`` is a scalar that may sit on a leaf line."""
    return value is None or isinstance(value, _SCALARS)


def _is_flat_list(value: Any) -> bool:
    """Report whether ``value`` is a list that holds only scalars."""
    if not isinstance(value, (list, tuple)):
        return False
    return all(_is_scalar(item) for item in cast("list[Any]", value))


def _is_leaf(value: Any) -> bool:
    """Report whether a container is written on one line.

    A dict is a leaf when every value is a scalar or a flat list of
    scalars; a list is a leaf when every item is. A container holding a
    further dict, or a list nested two deep, is expanded.
    """
    if isinstance(value, dict):
        mapping = cast("dict[str, Any]", value)
        return all(
            _is_scalar(item) or _is_flat_list(item)
            for item in mapping.values()
        )
    if isinstance(value, (list, tuple)):
        sequence = cast("list[Any]", value)
        return all(
            _is_scalar(item) or _is_flat_list(item) for item in sequence
        )
    return False


def _dump(value: Any, level: int) -> str:
    """Render one node of the compact leaf layout at nesting ``level``."""
    pad = "  " * level
    inner_pad = "  " * (level + 1)
    if _is_scalar(value):
        return json.dumps(value, ensure_ascii=False)
    if _is_leaf(value):
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    if isinstance(value, dict):
        mapping = cast("dict[str, Any]", value)
        items = [
            f"{inner_pad}{json.dumps(str(key), ensure_ascii=False)}: "
            f"{_dump(item, level + 1)}"
            for key, item in mapping.items()
        ]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(value, (list, tuple)):
        sequence = cast("list[Any]", value)
        items = [f"{inner_pad}{_dump(item, level + 1)}" for item in sequence]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    raise TypeError(
        f"{type(value).__name__} is not epyson-serializable; convert it "
        f"to a scalar, dict or list before writing."
    )


def dumps_epyson(data: dict[str, Any]) -> str:
    """Serialize ``data`` in the suite's compact leaf layout.

    A nested dict whose values are all scalars or flat lists of scalars,
    and a nested list whose items are, is emitted on one line; only
    containers holding further containers are indented two spaces. The
    top-level object is always expanded -- it is the outer container
    that holds the leaves, never a leaf itself. ``null`` is a scalar,
    non-ASCII text is written as is, and the text ends with exactly one
    newline. This body is kept identical in epy_analysis, epy_draft and
    epy_quoting; each repository pins it with the same inlined fixtures.

    Args:
        data: The mapping to serialize.

    Returns:
        The epyson text, newline-terminated.
    """
    if not data:
        return "{}\n"
    items = [
        f"  {json.dumps(str(key), ensure_ascii=False)}: {_dump(value, 1)}"
        for key, value in data.items()
    ]
    return "{\n" + ",\n".join(items) + "\n}\n"


def read_epyson(path: Path) -> dict[str, Any]:
    """Parse one ``.epyson`` or ``.epyx`` file, or raise naming the path.

    This is the plain reader: no user overlay is applied (a library's
    :class:`ConfigStore` reads its own ``_config`` with the overlay).
    """
    path = _checked(path)
    if not path.is_file():
        raise FileNotFoundError(f"epyson file not found: {path}")
    with open(path, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(
            f"epyson {path} must contain a JSON object at the top level"
        )
    return data


def write_epyson(path: Path, data: dict[str, Any]) -> Path:
    """Write ``data`` in the compact leaf layout (directory created)."""
    path = _checked(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps_epyson(data), encoding="utf-8")
    return path
