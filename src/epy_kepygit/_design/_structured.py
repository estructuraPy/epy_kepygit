"""Three-way merge INSIDE one plain-data value, addressed by path.

A path is a tuple of segments: a dict key, or ``[<id>]`` for a record of
a list whose records carry a declared id field. Everything that is not
a dict with text keys or such a list of records (tuples, other lists,
scalars, bytes) is a leaf and clashes as a whole.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from epy_kepygit._core._pickles import decode
from epy_kepygit._core._plain import (
    MISSING,
    PlainValue,
    canonical,
    decode_plain,
    same,
)
from epy_kepygit._design._reader import Entry
from epy_kepygit._design._settings import settings

__all__ = [
    "Leaf",
    "block_unit",
    "escape",
    "load_plain",
    "merge_value",
    "path_unit",
]

Record = dict[str, str | None]


@dataclass(frozen=True)
class Leaf:
    """A path on which two or more sides changed the value differently."""

    path: tuple[str, ...]
    kind: str
    values: Mapping[str, Any]
    base: Any
    record: Record | None


Resolver = Callable[[Leaf], Any]


def escape(segment: str) -> str:
    """Make one path segment safe to join with ``/``."""
    return segment.replace("%", "%25").replace("/", "%2F")


def path_unit(key: str, path: Sequence[str]) -> str:
    """Return the unit id of ``path`` inside the value of ``key``."""
    return "/".join(["state:" + escape(key), *map(escape, path)])


def block_unit(path: str, start: int, end: int) -> str:
    """Return the unit id of the blocks ``[start, end)`` of a document."""
    template = str(settings()["block_unit_template"])
    return template.format(path=path, start=start, end=end)


def load_plain(entry: Entry) -> PlainValue | None:
    """Decode a stored value as plain data, or ``None`` when opaque."""
    return decode_plain(decode(entry.stored, entry.compressed))


def _text_keys(value: dict[Any, Any]) -> bool:
    return all(type(k) is str for k in value)


def _keyed(items: list[Any], field: str) -> bool:
    ids = []
    for item in items:
        if type(item) is not dict or field not in item:
            return False
        ident = item[field]
        if type(ident) not in (str, int):
            return False
        ids.append(str(ident))
    return len(set(ids)) == len(ids)


def _first_present(values: Sequence[Any]) -> Any:
    return next((v for v in values if v is not MISSING), MISSING)


class _Merger:
    def __init__(
        self,
        labels: Sequence[str],
        id_fields: Sequence[str],
        resolve: Resolver,
    ) -> None:
        self.labels = list(labels)
        self.id_fields = list(id_fields)
        self.resolve = resolve
        cfg = settings()
        self.class_fields = list(cfg["record_class_fields"])
        self.name_fields = list(cfg["record_name_fields"])

    def node(
        self,
        base: Any,
        vals: dict[str, Any],
        path: tuple[str, ...],
        record: Record | None,
    ) -> Any:
        changed = {k: v for k, v in vals.items() if not same(v, base)}
        if not changed:
            return base
        distinct: dict[str, Any] = {}
        for value in changed.values():
            distinct.setdefault(canonical(value), value)
        if len(distinct) == 1:
            return next(iter(distinct.values()))
        dict_like = (
            type(base) is dict
            and _text_keys(base)
            and all(
                type(v) is dict and _text_keys(v) for v in changed.values()
            )
        )
        if dict_like:
            return self.dicts(base, vals, path, record)
        if isinstance(base, list):
            field = self.id_field(base, vals)
            if field is not None:
                return self.records(field, base, vals, path)
        return self.leaf(base, vals, changed, path, record)

    def leaf(
        self,
        base: Any,
        vals: dict[str, Any],
        changed: dict[str, Any],
        path: tuple[str, ...],
        record: Record | None,
    ) -> Any:
        if any(v is MISSING for v in changed.values()):
            kind = "deleted_vs_modified"
        elif base is MISSING:
            kind = "added_both"
        else:
            kind = "modified_both"
        return self.resolve(Leaf(path, kind, dict(vals), base, record))

    def dicts(
        self,
        base: dict[str, Any],
        vals: dict[str, Any],
        path: tuple[str, ...],
        record: Record | None,
    ) -> dict[str, Any]:
        keys = dict.fromkeys(k for v in vals.values() for k in v)
        out: dict[str, Any] = {}
        for key in keys:
            sub = {
                label: vals[label].get(key, MISSING) for label in self.labels
            }
            merged = self.node(
                base.get(key, MISSING), sub, (*path, key), record
            )
            if merged is not MISSING:
                out[key] = merged
        return out

    def id_field(self, base: list[Any], vals: dict[str, Any]) -> str | None:
        lists = [base, *vals.values()]
        if not all(type(items) is list for items in lists):
            return None
        for field in self.id_fields:
            if all(_keyed(items, field) for items in lists):
                return field
        return None

    def records(
        self,
        field: str,
        base: list[Any],
        vals: dict[str, Any],
        path: tuple[str, ...],
    ) -> list[Any]:
        def index(items: list[Any]) -> dict[str, Any]:
            return {str(item[field]): item for item in items}

        held = {label: index(vals[label]) for label in self.labels}
        before = index(base)
        order = dict.fromkeys(
            [*before, *(i for label in self.labels for i in held[label])]
        )
        out: list[Any] = []
        for ident in order:
            sub = {
                label: held[label].get(ident, MISSING) for label in self.labels
            }
            old = before.get(ident, MISSING)
            merged = self.node(
                old,
                sub,
                (*path, f"[{ident}]"),
                self.describe(field, ident, [old, *sub.values()]),
            )
            if merged is not MISSING:
                out.append(merged)
        return out

    def describe(self, field: str, ident: str, items: list[Any]) -> Record:
        item = _first_present(items)
        found: Record = {"id_field": field, "id": ident}
        for name, fields in (
            ("class", self.class_fields),
            ("name", self.name_fields),
        ):
            hit = next((item[f] for f in fields if f in item), None)
            found[name] = None if hit is None else str(hit)
        return found


def merge_value(
    base: Any,
    sides: Mapping[str, Any],
    id_fields: Sequence[str],
    resolve: Resolver,
) -> Any:
    """Merge the sides' values against ``base``, path by path.

    A change on one side is taken, an identical change on several sides
    is taken once, and any other overlap reaches ``resolve`` as a
    :class:`Leaf`; what ``resolve`` returns (``MISSING`` deletes) is put
    at that path. Records of lists are matched by the first of
    ``id_fields`` that every list in play carries uniquely; the merged
    list keeps the base order, then new records in side order.
    """
    merger = _Merger(list(sides), id_fields, resolve)
    return merger.node(base, dict(sides), (), None)
