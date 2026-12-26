"""Pure rules of the namespace contract: names, plain data and references.

Nothing here touches a store; the orchestration lives in
``_design/_namespace``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from functools import cache
from typing import Any

from epy_kepygit._core._loader import read_config

__all__ = [
    "NamespaceError",
    "check_library",
    "check_name",
    "check_plain",
    "contract",
    "is_namespaced",
    "iter_refs",
    "make_ref",
]


class NamespaceError(ValueError):
    """A write or a name that breaks the namespace contract."""


@cache
def contract() -> dict[str, Any]:
    """Return the ``namespace_contract`` setting."""
    return read_config("_settings", "namespace_contract")


def is_namespaced(path: str) -> bool:
    """Return whether ``path`` lies inside a library namespace."""
    head, separator, _ = path.partition(contract()["path_separator"])
    return bool(separator) and bool(
        re.fullmatch(contract()["library_pattern"], head)
    )


def check_library(library: str) -> str:
    """Return ``library`` when it is a suite library name, else refuse it."""
    pattern = contract()["library_pattern"]
    if not isinstance(library, str) or not re.fullmatch(pattern, library):
        raise NamespaceError(
            f"{library!r} is not a library namespace (expected {pattern})"
        )
    return library


def check_name(name: str, library: str) -> str:
    """Return the full path of document ``name`` in ``library``'s namespace.

    ``name`` is relative to the namespace. A name that starts with a library
    name is refused, naming the owner.
    """
    separator = contract()["path_separator"]
    parts = name.split(separator)
    segment = contract()["segment_pattern"]
    if not all(re.fullmatch(segment, part) for part in parts):
        raise NamespaceError(
            f"{name!r} is not a document name: every {separator!r} separated "
            f"segment must match {segment}"
        )
    if re.fullmatch(contract()["library_pattern"], parts[0]):
        if parts[0] != library:
            raise NamespaceError(
                f"{name!r} belongs to the namespace of {parts[0]}; "
                f"{library} may read it but never write it"
            )
        raise NamespaceError(
            f"{name!r}: a name is relative to the namespace of {library}; "
            "drop the library prefix"
        )
    return separator.join([library, *parts])


def check_plain(value: Any, path: str = "") -> None:
    """Refuse, by key path, anything that is not plain JSON data.

    Plain data is exactly ``dict`` (with ``str`` keys), ``list``, ``str``,
    ``int``, finite ``float``, ``bool`` and ``None``. A tuple, a subclass, a
    live object or ``nan`` would be stored as something else, so it is
    refused.

    Raises:
        TypeError: Naming the key path and the type.
    """
    where = path or "the value"
    kind = type(value)
    if value is None or kind in (str, int, bool):
        return
    if kind is float:
        if not math.isfinite(value):
            raise TypeError(f"{where} is {value}: JSON cannot carry it")
        return
    if kind is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError(f"{where} has a non-str key {key!r}")
            check_plain(item, f"{path}.{key}" if path else key)
        return
    if kind is list:
        for index, item in enumerate(value):
            check_plain(item, f"{path}[{index}]")
        return
    raise TypeError(
        f"{where} ({kind.__module__}.{kind.__qualname__}) is not plain data"
    )


def make_ref(path: str, digest: str) -> dict[str, str]:
    """Return the reference record of the document content ``digest``."""
    keys = contract()["ref_keys"]
    return {keys["path"]: path, keys["sha"]: digest}


def iter_refs(value: Any) -> Iterator[tuple[str, str]]:
    """Yield ``(path, sha256)`` of every reference inside plain ``value``.

    Raises:
        NamespaceError: A record carries the reference key but is not a
            reference.
    """
    keys = contract()["ref_keys"]
    if isinstance(value, dict):
        if keys["path"] in value:
            if set(value) != set(keys.values()) or not all(
                isinstance(item, str) for item in value.values()
            ):
                raise NamespaceError(
                    f"a record with {keys['path']!r} is a reference and holds "
                    f"exactly the strings {sorted(keys.values())}: {value!r}"
                )
            yield value[keys["path"]], value[keys["sha"]]
            return
        for item in value.values():
            yield from iter_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_refs(item)
