"""Join what a store holds that this library does not own.

A project store may carry tables, views, indexes and triggers of other
libraries. None of them is versioned, so there is no common ancestor:
rows are united by primary key (a table without one unites whole rows),
a key whose values differ is a clash the user resolves by side, and what
cannot be united is refused by name. A row deleted in one copy and still
present in another therefore stays.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from epy_kepygit._design._errors import ForeignTableError
from epy_kepygit._design._plan import AutoTake, Clash, ReconcilePlan
from epy_kepygit._design._settings import settings

if TYPE_CHECKING:
    from epy_kepygit._design._reader import Side

__all__ = [
    "Column",
    "Foreign",
    "Table",
    "check_foreign",
    "foreign_units",
    "read_foreign",
    "restore_triggers",
    "suspend_triggers",
    "write_foreign",
]

_OWNED = frozenset(
    {
        "state",
        "_blobs",
        "_versions",
        "_version_entries",
        "_version_parents",
        "_version_origin",
        "_reconcile_log",
        "kepy_blobs",
        "kepy_versions",
        "kepy_assets",
    }
)
_META = "_meta"
_VIRTUAL = "CREATE VIRTUAL TABLE"

Row = dict[str, object]
Key = tuple[object, ...]


@dataclass(frozen=True)
class Column:
    """One stored column of a table."""

    name: str
    declared: str
    not_null: bool
    default: str | None
    pk: int


@dataclass
class Table:
    """A table of another library with its rows."""

    sql: str
    columns: list[Column]
    rows: list[Row]

    def key_columns(self) -> list[str]:
        """Return the primary key columns in key order."""
        keyed = sorted((c.pk, c.name) for c in self.columns if c.pk)
        return [name for _, name in keyed]


@dataclass
class Foreign:
    """Everything of one file that belongs to no kepygit table."""

    tables: dict[str, Table] = field(default_factory=dict)
    objects: dict[str, tuple[str, str]] = field(default_factory=dict)
    virtual: dict[str, str] = field(default_factory=dict)


@dataclass
class _Joined:
    """One table united from every side."""

    sql: str
    columns: list[Column]
    keys: list[str]
    rows: dict[str, dict[str, Row]] = field(default_factory=dict)
    copies: Counter[Key] = field(default_factory=Counter)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _rows(
    conn: sqlite3.Connection, table: str, names: Sequence[str]
) -> list[Row]:
    listed = ", ".join(_quote(n) for n in names)
    cursor = conn.execute(f"SELECT {listed} FROM {_quote(table)}")
    return [dict(zip(names, values, strict=True)) for values in cursor]


def read_foreign(conn: sqlite3.Connection) -> Foreign:
    """Read the foreign content of an open store."""
    master = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite!_%' ESCAPE '!' "
        "ORDER BY name"
    ).fetchall()
    virtual = [
        name
        for kind, name, sql in master
        if kind == "table" and sql.upper().startswith(_VIRTUAL)
    ]
    found = Foreign()
    for name in virtual:
        shadows = [
            (item, sql)
            for kind, item, sql in master
            if kind == "table" and item.startswith(name + "_")
        ]
        digest = hashlib.sha256()
        for item, sql in shadows:
            content = conn.execute(f"SELECT * FROM {_quote(item)}")
            digest.update(repr((sql, sorted(map(repr, content)))).encode())
        found.virtual[name] = digest.hexdigest()
    for kind, name, sql in master:
        if kind != "table":
            found.objects[name] = (kind, sql)
            continue
        if name in _OWNED or name in virtual:
            continue
        if any(name.startswith(v + "_") for v in virtual):
            continue
        columns = [
            Column(str(c[1]), str(c[2]), bool(c[3]), c[4], int(c[5]))
            for c in conn.execute(f"PRAGMA table_info({_quote(name)})")
        ]
        rows = _rows(conn, name, [c.name for c in columns])
        if name == _META:
            own = set(settings()["meta_keys"].values())
            rows = [r for r in rows if r["key"] not in own]
        found.tables[name] = Table(sql, columns, rows)
    return found


def _check_objects(sides: Sequence[Side]) -> None:
    held: dict[str, tuple[str, str]] = {}
    for side in sides:
        items = dict(side.foreign.objects)
        items.update((name, ("table", "")) for name in side.foreign.tables)
        for name, (kind, sql) in items.items():
            seen = held.setdefault(name, (kind, " ".join(sql.split())))
            if seen != (kind, " ".join(sql.split())):
                raise ForeignTableError(
                    f"{name!r}: the copies define it differently"
                )
    names = {n for s in sides for n in s.foreign.virtual}
    for name in sorted(names):
        if len({s.foreign.virtual.get(name) for s in sides}) > 1:
            raise ForeignTableError(
                f"virtual table {name!r}: its content differs between the "
                "copies and cannot be united row by row"
            )


def _join_schema(name: str, held: Sequence[Table]) -> _Joined:
    keys = held[0].key_columns()
    columns = {c.name: c for c in held[0].columns}
    for table in held[1:]:
        if table.key_columns() != keys:
            raise ForeignTableError(
                f"table {name!r}: the copies have different primary keys"
            )
        if not keys and {c.name for c in table.columns} != set(columns):
            raise ForeignTableError(
                f"table {name!r}: it has no primary key and the copies "
                "have different columns"
            )
        for column in table.columns:
            columns.setdefault(column.name, column)
    return _Joined(held[0].sql, list(columns.values()), keys)


def _join(sides: Sequence[Side]) -> dict[str, _Joined]:
    _check_objects(sides)
    joined: dict[str, _Joined] = {}
    for name in sorted({n for s in sides for n in s.foreign.tables}):
        held = [
            s.foreign.tables[name] for s in sides if name in s.foreign.tables
        ]
        target = _join_schema(name, held)
        names = [c.name for c in target.columns]
        for side in sides:
            table = side.foreign.tables.get(name)
            if table is None:
                continue
            copies: Counter[Key] = Counter()
            for row in table.rows:
                key = tuple(row[k] for k in target.keys)
                if not target.keys or None in key:
                    copies[tuple(row.get(n) for n in names)] += 1
                else:
                    target.rows.setdefault(repr(key), {})[side.label] = row
            target.copies |= copies
        joined[name] = target
    return joined


def _differing(variants: dict[str, Row]) -> list[str]:
    seen: dict[str, set[str]] = {}
    for row in variants.values():
        for column, value in row.items():
            seen.setdefault(column, set()).add(repr(value))
    return [column for column, values in seen.items() if len(values) > 1]


def _unit(table: str, key: str) -> str:
    return f"row:{table}:{key}"


def foreign_units(sides: Sequence[Side], plan: ReconcilePlan) -> None:
    """List the rows taken from some side and the rows that clash.

    Raises:
        ForeignTableError: Some object cannot be united.
    """
    chars = int(settings()["summary_chars"])
    for name, table in _join(sides).items():
        for key, variants in sorted(table.rows.items()):
            differing = _differing(variants)
            unit = _unit(name, key)
            if not differing:
                if len(variants) < len(sides):
                    rule = "one_side" if len(variants) == 1 else "identical"
                    plan.auto.append(AutoTake(unit, rule, list(variants)))
                elif len({len(row) for row in variants.values()}) > 1:
                    plan.auto.append(AutoTake(unit, "merged", list(variants)))
                continue
            shown = {
                label: repr({c: row[c] for c in differing if c in row})
                for label, row in variants.items()
            }
            plan.clashes.append(
                Clash(
                    unit,
                    "row_differs",
                    {k: v[:chars] for k, v in shown.items()},
                    {
                        k: hashlib.sha256(v.encode()).hexdigest()
                        for k, v in shown.items()
                    },
                    None,
                    None,
                    {},
                    False,
                    table=name,
                )
            )


def _resolved(
    plan: ReconcilePlan, name: str, table: _Joined
) -> dict[str, Row]:
    clashes = {c.unit: c for c in plan.clashes if c.table == name}
    final: dict[str, Row] = {}
    for key, variants in table.rows.items():
        row: Row = {}
        for variant in variants.values():
            row.update(variant)
        clash = clashes.get(_unit(name, key))
        if clash is not None:
            resolution = clash.resolution
            assert resolution is not None  # noqa: S101 - all resolved
            row.update(variants[resolution.side or ""])
        final[key] = row
    return final


def suspend_triggers(conn: sqlite3.Connection) -> None:
    """Drop the triggers so uniting rows runs no code of the store."""
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'"
    ).fetchall():
        conn.execute(f"DROP TRIGGER {_quote(name)}")


def restore_triggers(conn: sqlite3.Connection, sides: Sequence[Side]) -> None:
    """Create the triggers of every side."""
    triggers = {
        name: sql
        for side in sides
        for name, (kind, sql) in side.foreign.objects.items()
        if kind == "trigger"
    }
    for name in sorted(triggers):
        conn.execute(triggers[name])


def _add_columns(conn: sqlite3.Connection, name: str, table: _Joined) -> None:
    held = {
        str(c[1]) for c in conn.execute(f"PRAGMA table_info({_quote(name)})")
    }
    for column in table.columns:
        if column.name in held:
            continue
        if column.not_null and column.default is None:
            raise ForeignTableError(
                f"table {name!r}: column {column.name!r} is NOT NULL with no "
                "default and cannot be added to the other copy"
            )
        clause = f"{_quote(column.name)} {column.declared}"
        if column.not_null:
            clause += " NOT NULL"
        if column.default is not None:
            clause += f" DEFAULT ({column.default})"
        conn.execute(f"ALTER TABLE {_quote(name)} ADD COLUMN {clause}")


def _insert(conn: sqlite3.Connection, name: str, row: Row) -> None:
    listed = ", ".join(_quote(c) for c in row)
    marks = ", ".join("?" for _ in row)
    conn.execute(
        f"INSERT OR ABORT INTO {_quote(name)} ({listed}) VALUES ({marks})",
        tuple(row.values()),
    )


def _write_table(
    conn: sqlite3.Connection,
    name: str,
    table: _Joined,
    final: dict[str, Row],
) -> None:
    names = [c.name for c in table.columns]
    present = _rows(conn, name, names)
    held: dict[str, Row] = {}
    loose: Counter[Key] = Counter()
    for row in present:
        key = tuple(row[k] for k in table.keys)
        if not table.keys or None in key:
            loose[tuple(row[n] for n in names)] += 1
        else:
            held[repr(key)] = row
    where = " AND ".join(f"{_quote(k)} IS ?" for k in table.keys)
    for key, row in final.items():
        old = held.get(key)
        if old is None:
            _insert(conn, name, row)
            continue
        changed = [c for c, v in row.items() if repr(old[c]) != repr(v)]
        if changed:
            listed = ", ".join(f"{_quote(c)} = ?" for c in changed)
            conn.execute(
                f"UPDATE OR ABORT {_quote(name)} SET {listed} WHERE {where}",
                (*(row[c] for c in changed), *(row[k] for k in table.keys)),
            )
    for values, count in (table.copies - loose).items():
        for _ in range(count):
            _insert(conn, name, dict(zip(names, values, strict=True)))


def write_foreign(
    conn: sqlite3.Connection, plan: ReconcilePlan, sides: Sequence[Side]
) -> None:
    """Write the united tables, views and indexes into ``conn``.

    Raises:
        ForeignTableError: Some object cannot be united.
    """
    joined = _join(sides)
    existing = {
        str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master")
    }
    for name, table in joined.items():
        if name not in existing:
            conn.execute(table.sql)
        _add_columns(conn, name, table)
        try:
            _write_table(conn, name, table, _resolved(plan, name, table))
        except sqlite3.IntegrityError as error:
            raise ForeignTableError(
                f"table {name!r}: the united rows break a constraint ({error})"
            ) from error
    objects = {
        name: item
        for side in sides
        for name, item in side.foreign.objects.items()
        if item[0] != "trigger" and name not in existing
    }
    for name, (_, sql) in sorted(objects.items(), key=lambda i: i[1][0]):
        try:
            conn.execute(sql)
        except sqlite3.DatabaseError as error:
            raise ForeignTableError(f"{name!r}: {error}") from error


def check_foreign(
    found: Foreign, plan: ReconcilePlan, sides: Sequence[Side]
) -> bool:
    """Tell whether ``found`` holds every united row and object."""
    for name, table in _join(sides).items():
        held = found.tables.get(name)
        if held is None:
            return False
        names = [c.name for c in table.columns]
        got = Counter(repr(tuple(r.get(n) for n in names)) for r in held.rows)
        want = Counter(
            repr(tuple(r.get(n) for n in names))
            for r in _resolved(plan, name, table).values()
        )
        if want - got:
            return False
        if any(
            got[repr(values)] < count for values, count in table.copies.items()
        ):
            return False
    return all(
        name in found.objects for s in sides for name in s.foreign.objects
    )
