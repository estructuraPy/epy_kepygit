"""Apply a resolved plan: write ONE new store and verify it."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from epy_kepygit._core._blocks import (
    Segment,
    join_blocks,
    merge_texts,
    splice,
)
from epy_kepygit._core._pickles import decode
from epy_kepygit._core._plain import MISSING, same
from epy_kepygit._core._public_pickle import kepy_pickle_dumps
from epy_kepygit._core._text import blocks
from epy_kepygit._design._errors import (
    InputChangedError,
    InvalidResolutionError,
    KepyReconcileError,
    OutputExistsError,
    VerificationError,
)
from epy_kepygit._design._foreign import (
    check_foreign,
    read_foreign,
    restore_triggers,
    suspend_triggers,
    write_foreign,
)
from epy_kepygit._design._integrity import file_sha256, open_readonly
from epy_kepygit._design._namespace_merge import carry_namespaces
from epy_kepygit._design._plan import Clash, ReconcilePlan
from epy_kepygit._design._reader import (
    Entry,
    Side,
    read_side,
    read_version_entries,
)
from epy_kepygit._design._settings import settings
from epy_kepygit._design._store import KepyGit, require_author
from epy_kepygit._design._structured import (
    Leaf,
    block_unit,
    load_plain,
    merge_value,
)

__all__ = ["ReconcileResult", "apply_plan", "verify_reconciled"]

_MERGED = "merged"
_DOC = "doc:"
_TABLES = (
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, "
    "value BLOB NOT NULL)",
    "CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, "
    "value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS _blobs (hash TEXT PRIMARY KEY, "
    "value BLOB NOT NULL, compressed INTEGER NOT NULL, "
    "size_bytes INTEGER NOT NULL, refcount INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS _versions (version TEXT PRIMARY KEY, "
    "major INTEGER NOT NULL, minor INTEGER NOT NULL, "
    "patch INTEGER NOT NULL, seq INTEGER NOT NULL, "
    "bump_type TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', "
    "author TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, "
    "parent TEXT)",
    "CREATE TABLE IF NOT EXISTS _version_entries (version TEXT NOT NULL, "
    "key TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (version, key))",
    "CREATE TABLE IF NOT EXISTS _version_parents (version TEXT NOT NULL, "
    "parent TEXT NOT NULL, ordinal INTEGER NOT NULL, "
    "PRIMARY KEY (version, ordinal))",
    "CREATE TABLE IF NOT EXISTS _version_origin (version TEXT PRIMARY KEY, "
    "origin_version TEXT NOT NULL, origin_sha256 TEXT NOT NULL, "
    "label TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS _reconcile_log (version TEXT PRIMARY KEY, "
    "record TEXT NOT NULL)",
)


@dataclass(frozen=True)
class ReconcileResult:
    """What :func:`apply_plan` produced."""

    output: Path
    version: str
    parents: tuple[str, ...]
    sha256: str
    clashes_resolved: int
    taken_automatically: int


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()  # noqa: UP017


def _flag(entry: Entry, compressed: bool) -> bytes:
    payload = decode(entry.stored, entry.compressed)
    return gzip.compress(payload, mtime=0) if compressed else payload


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO _meta (key, value) VALUES (?, ?)",
        (key, value),
    )


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute(
        "SELECT value FROM _meta WHERE key=?", (key,)
    ).fetchone()
    return None if row is None else str(row[0])


def _free_name(conn: sqlite3.Connection, name: str) -> str:
    taken = {r[0] for r in conn.execute("SELECT version FROM _versions")}
    if name not in taken:
        return name
    parts = name.split("_")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        patch = int(parts[2])
        while f"{parts[0]}_{parts[1]}_{patch}" in taken:
            patch += 1
        return f"{parts[0]}_{parts[1]}_{patch}"
    count = 1
    while f"{name}~{count}" in taken:
        count += 1
    return f"{name}~{count}"


def _insert_version(
    conn: sqlite3.Connection,
    name: str,
    bump: str,
    message: str,
    author: str,
    created: str,
    parents: list[str],
    entries: dict[str, str],
) -> None:
    parts = name.split("_")
    numbers = (
        [int(p) for p in parts]
        if len(parts) == 3 and all(p.isdigit() for p in parts)
        else [0, 0, 0]
    )
    seq = int(
        conn.execute("SELECT COALESCE(MAX(seq), 0) FROM _versions").fetchone()[
            0
        ]
    )
    conn.execute(
        "INSERT INTO _versions (version, major, minor, patch, seq, "
        "bump_type, message, author, created_at, parent) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            *numbers,
            seq + 1,
            bump,
            message,
            author,
            created,
            parents[0] if parents else None,
        ),
    )
    for ordinal, parent in enumerate(parents):
        conn.execute(
            "INSERT INTO _version_parents VALUES (?, ?, ?)",
            (name, parent, ordinal),
        )
    for key, digest in entries.items():
        conn.execute(
            "INSERT INTO _version_entries VALUES (?, ?, ?)",
            (name, key, digest),
        )
        conn.execute(
            "UPDATE _blobs SET refcount = refcount + 1 WHERE hash=?",
            (digest,),
        )


def _copy_blob(conn: sqlite3.Connection, side: Side, digest: str) -> None:
    src = sqlite3.connect(f"{side.path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        row = src.execute(
            "SELECT value, compressed, size_bytes FROM _blobs WHERE hash=?",
            (digest,),
        ).fetchone()
    finally:
        src.close()
    conn.execute(
        "INSERT OR IGNORE INTO _blobs "
        "(hash, value, compressed, size_bytes, refcount) "
        "VALUES (?, ?, ?, ?, 0)",
        (digest, row[0], row[1], row[2]),
    )


def _put_blob(conn: sqlite3.Connection, data: bytes, flag: bool) -> str:
    digest = hashlib.sha256(data).hexdigest()
    conn.execute(
        "INSERT OR IGNORE INTO _blobs "
        "(hash, value, compressed, size_bytes, refcount) "
        "VALUES (?, ?, ?, ?, 0)",
        (digest, data, int(flag), len(data)),
    )
    return digest


def _import_history(
    conn: sqlite3.Connection, side: Side, known: dict[str, str]
) -> str | None:
    """Copy the versions of ``side`` the output lacks; return its head."""
    for rec in sorted(side.versions.values(), key=lambda r: r.seq):
        if rec.fingerprint in known:
            continue
        name = _free_name(conn, rec.name)
        for digest in rec.entries.values():
            _copy_blob(conn, side, digest)
        parents = [known[side.versions[p].fingerprint] for p in rec.parents]
        _insert_version(
            conn,
            name,
            rec.bump_type,
            rec.message,
            rec.author,
            rec.created_at,
            parents,
            rec.entries,
        )
        conn.execute(
            "INSERT INTO _version_origin VALUES (?, ?, ?, ?)",
            (name, rec.name, side.sha256, side.label),
        )
        known[rec.fingerprint] = name
    _import_log(conn, side, known)
    head = side.versions.get(side.head or "")
    return known[head.fingerprint] if head else None


def _import_log(
    conn: sqlite3.Connection, side: Side, known: dict[str, str]
) -> None:
    """Keep the audit records of earlier reconciliations of ``side``."""
    src = open_readonly(side.path)
    try:
        has = src.execute(
            "SELECT 1 FROM sqlite_master WHERE name='_reconcile_log'"
        ).fetchone()
        rows = (
            src.execute(
                "SELECT version, record FROM _reconcile_log"
            ).fetchall()
            if has
            else []
        )
    finally:
        src.close()
    for version, record in rows:
        name = known[side.versions[version].fingerprint]
        conn.execute(
            "INSERT OR IGNORE INTO _reconcile_log VALUES (?, ?)",
            (name, record),
        )


def _snapshot(
    conn: sqlite3.Connection,
    side: Side,
    parent: str | None,
    flag: bool,
    known: dict[str, str],
    stamp: str,
) -> str | None:
    """Keep a side's unversioned working view as a version of its own."""
    head = side.versions.get(side.head or "")
    held = head.entries if head else {}
    mine = {
        key: hashlib.sha256(entry.stored).hexdigest()
        for key, entry in side.state.items()
    }
    if mine == held:
        return parent
    entries: dict[str, str] = {}
    for key, entry in side.state.items():
        entries[key] = _put_blob(conn, _flag(entry, flag), flag)
    name = _free_name(conn, f"working_{side.label}")
    _insert_version(
        conn,
        name,
        "working",
        f"working view of {side.label}",
        "(uncommitted working view)",
        stamp,
        [parent] if parent else [],
        entries,
    )
    conn.execute(
        "INSERT INTO _version_origin VALUES (?, ?, ?, ?)",
        (name, "(working view)", side.sha256, side.label),
    )
    known["working:" + side.label] = name
    return name


def _value(
    clash: Clash,
    plan: ReconcilePlan,
    sides: dict[str, Side],
    base: dict[str, Entry],
    key: str,
) -> list[tuple[str, Entry | None]]:
    """Return the ``(output key, entry)`` pairs a resolution yields."""
    res = clash.resolution
    assert res is not None  # noqa: S101 - checked by require_resolved
    template = str(settings()["sibling_key_template"])
    if res.choice == "side":
        return [(key, sides[res.side or ""].state.get(key))]
    if res.choice == "base":
        return [(key, base.get(key))]
    if res.choice == "manual":
        packed = kepy_pickle_dumps(res.manual)
        return [
            (key, Entry(packed, False, hashlib.sha256(packed).hexdigest()))
        ]
    pairs: list[tuple[str, Entry | None]] = []
    seen: set[str] = set()
    for label in plan.labels():
        entry = sides[label].state.get(key)
        if entry is None or entry.digest in seen:
            continue
        name = key if not seen else template.format(key=key, side=label)
        seen.add(entry.digest)
        pairs.append((name, entry))
    return pairs


def _merged_pairs(
    plan: ReconcilePlan,
    sides: dict[str, Side],
    base: dict[str, Entry],
    key: str,
) -> list[tuple[str, Entry | None]]:
    """Merge one value by path, putting every resolution in place."""
    template = str(settings()["sibling_key_template"])
    base_plain = load_plain(base[key])
    plains = {label: load_plain(sides[label].state[key]) for label in sides}
    assert base_plain is not None  # noqa: S101 - the plan was built on it
    values = {}
    for label, plain in plains.items():
        assert plain is not None  # noqa: S101 - the plan was built on it
        values[label] = plain.value
    clashes = {
        tuple(c.path): c
        for c in plan.clashes
        if c.state_key == key and c.path is not None
    }
    extra: dict[str, Entry] = {}

    def decide(leaf: Leaf) -> object:
        res = clashes[leaf.path].resolution
        assert res is not None  # noqa: S101 - checked by require_resolved
        if res.choice == "side":
            return leaf.values[res.side or ""]
        if res.choice == "base":
            return leaf.base
        if res.choice == "manual":
            return res.manual
        present = [(k, v) for k, v in leaf.values.items() if v is not MISSING]
        for label, value in present[1:]:
            if not same(value, present[0][1]):
                extra[template.format(key=key, side=label)] = sides[
                    label
                ].state[key]
        return present[0][1]

    merged = merge_value(
        base_plain.value, values, plan.record_id_fields, decide
    )
    protocol = next(
        p.protocol
        for p in plains.values()
        if p is not None and not same(p.value, base_plain.value)
    )
    packed = kepy_pickle_dumps(merged, protocol=protocol)
    entry = Entry(packed, False, hashlib.sha256(packed).hexdigest())
    pairs: list[tuple[str, Entry | None]] = [(key, entry)]
    pairs.extend(extra.items())
    return pairs


def _resolve_state(
    plan: ReconcilePlan,
    sides: dict[str, Side],
    base: dict[str, Entry],
) -> dict[str, Entry]:
    final: dict[str, Entry] = {}
    clashes = {c.unit: c for c in plan.clashes}
    auto = {a.unit: a for a in plan.auto}
    first = sides[plan.labels()[0]]
    keys = {k for s in sides.values() for k in s.state} | set(base)
    for key in sorted(keys):
        unit = "state:" + key
        if unit in clashes:
            pairs = _value(clashes[unit], plan, sides, base, key)
        elif unit in auto and auto[unit].rule == _MERGED:
            pairs = _merged_pairs(plan, sides, base, key)
        elif unit in auto:
            pairs = [(key, sides[auto[unit].taken_from[0]].state.get(key))]
        else:
            pairs = [(key, first.state.get(key))]
        for name, entry in pairs:
            if entry is not None:
                final[name] = entry
    return final


def _doc_text(side: Side, path: str) -> str | None:
    items = side.docs.get(path)
    return items[-1].text if items else None


def _resolve_docs(
    plan: ReconcilePlan, sides: dict[str, Side]
) -> dict[str, str | None]:
    clashes = {c.unit: c for c in plan.clashes}
    auto = {a.unit: a for a in plan.auto}
    first = sides[plan.labels()[0]]
    final: dict[str, str | None] = {}
    for path in sorted({p for s in sides.values() for p in s.docs}):
        unit = "doc:" + path
        if unit in clashes:
            res = clashes[unit].resolution
            assert res is not None  # noqa: S101
            if res.choice == "side":
                final[path] = _doc_text(sides[res.side or ""], path)
            elif res.choice == "manual":
                if not isinstance(res.manual, str):
                    raise InvalidResolutionError(
                        f"{unit}: a document needs a text value"
                    )
                final[path] = res.manual
            else:
                final[path] = _doc_text(first, path)
        elif unit in auto and auto[unit].rule == _MERGED:
            final[path] = _merged_doc(plan, sides, path)
        elif unit in auto:
            final[path] = _doc_text(sides[auto[unit].taken_from[0]], path)
        else:
            final[path] = _doc_text(first, path)
    return final


def _merged_doc(plan: ReconcilePlan, sides: dict[str, Side], path: str) -> str:
    """Merge one document block by block, resolutions in place."""
    base = _doc_base_text(plan, sides, path)
    assert base is not None  # noqa: S101 - the plan was built on it
    base_blocks = blocks(base)
    by_unit = {c.unit: c for c in plan.clashes}
    texts = {}
    for label in sides:
        text = _doc_text(sides[label], path)
        assert text is not None  # noqa: S101 - the plan was built on it
        texts[label] = text

    def decide(segment: Segment) -> tuple[str, ...]:
        clash = by_unit[block_unit(path, segment.start, segment.end)]
        res = clash.resolution
        assert res is not None  # noqa: S101 - checked by require_resolved
        versions = segment.versions or {}
        if res.choice == "side":
            return tuple(versions[res.side or ""])
        if res.choice == "base":
            return tuple(base_blocks[segment.start : segment.end])
        if res.choice == "manual":
            return tuple(blocks(res.manual)) if res.manual else ()
        return tuple(dict.fromkeys(b for v in versions.values() for b in v))

    return join_blocks(splice(merge_texts(base, texts), decide))


def _doc_base_text(
    plan: ReconcilePlan, sides: dict[str, Side], path: str
) -> str | None:
    sets = [
        {d.fingerprint for d in s.docs.get(path, [])} for s in sides.values()
    ]
    common = set.intersection(*sets)
    first = sides[plan.labels()[0]]
    matches = [d for d in first.docs.get(path, []) if d.fingerprint in common]
    return matches[-1].text if matches else None


def _write_docs(
    path: Path,
    plan: ReconcilePlan,
    sides: dict[str, Side],
    final: dict[str, str | None],
    author: str,
) -> None:
    template = str(settings()["sibling_doc_template"])
    first = plan.labels()[0]
    clashed = {
        c.doc_path or c.unit[len(_DOC) :]
        for c in plan.clashes
        if c.unit.startswith(_DOC)
    }
    with KepyGit(path) as git:
        for doc, text in final.items():
            if text is not None and text != _doc_text(sides[first], doc):
                git.append(doc, text, author=author)
            if doc not in clashed:
                continue
            for label in plan.labels()[1:]:
                other = sides[label].docs.get(doc)
                if not other or other[-1].text == text:
                    continue
                if other[-1].text == _doc_text(sides[first], doc):
                    continue
                for item in other:
                    git.append(
                        template.format(path=doc, side=label),
                        item.text,
                        author=item.author or author,
                    )


def _log(
    plan: ReconcilePlan,
    version: str,
    reconciled_by: str,
    imported: dict[str, str | None],
) -> str:
    return json.dumps(
        {
            "version": version,
            "reconciled_by": reconciled_by,
            "base_version": plan.base_version,
            "identity_basis": plan.identity_basis,
            "sides": [
                {
                    "label": s.label,
                    "file_name": s.file_name,
                    "sha256": s.sha256,
                    "head": s.head,
                    "author": s.head_author,
                    "at": s.head_at,
                    "head_in_output": imported[s.label],
                }
                for s in plan.sides
            ],
            "auto": [
                {"unit": a.unit, "rule": a.rule, "from": a.taken_from}
                for a in plan.auto
            ],
            "clashes": [
                {
                    "unit": c.unit,
                    "kind": c.kind,
                    "path": c.path,
                    "record": c.record,
                    "blocks": c.blocks,
                    "values": c.values,
                    "changed_by": c.changed_by,
                    "resolution": None
                    if c.resolution is None
                    else {
                        "choice": c.resolution.choice,
                        "side": c.resolution.side,
                        "policy": c.resolution.policy,
                        "manual": c.resolution.manual is not None,
                    },
                }
                for c in plan.clashes
            ],
        },
        sort_keys=True,
    )


def _load_sides(
    plan: ReconcilePlan, paths: Sequence[str | Path]
) -> dict[str, Side]:
    by_label = {s.sha256: s.label for s in plan.sides}
    sides: dict[str, Side] = {}
    for path in paths:
        side = read_side(path, "?")
        if side.sha256 not in by_label:
            raise InputChangedError(
                f"{Path(path).name}: not an input of this plan, or changed "
                "since the plan was built"
            )
        side.label = by_label[side.sha256]
        sides[side.label] = side
    missing = set(plan.labels()) - set(sides)
    if missing:
        raise InputChangedError(
            "inputs missing for sides: " + ", ".join(sorted(missing))
        )
    return sides


def apply_plan(
    plan: ReconcilePlan,
    paths: Sequence[str | Path],
    output: str | Path,
    *,
    reconciled_by: str,
    overwrite: bool = False,
) -> ReconcileResult:
    """Write ONE new store from a fully resolved plan.

    Tables of other libraries are united (see :func:`build_plan`): no
    row of any input is dropped except by the side chosen on a clash.

    The inputs are never modified. The result is built beside
    ``output`` and moved into place only after it passes verification.

    Raises:
        UnresolvedClashError: Some clash has no resolution.
        ValueError: ``reconciled_by`` is blank.
        InputChangedError: An input differs from what was planned.
        ForeignTableError: A table of another library cannot be united.
        OutputExistsError: ``output`` exists (unless ``overwrite``) or
            is one of the inputs.
        VerificationError: The written store failed its checks.
    """
    plan.require_resolved()
    reconciled_by = require_author(reconciled_by)
    target = Path(output)
    inputs = {Path(p).resolve() for p in paths}
    if target.resolve() in inputs or (target.exists() and not overwrite):
        raise OutputExistsError(f"{target.name}: refusing to write here")
    sides = _load_sides(plan, paths)
    first = sides[plan.labels()[0]]
    base: dict[str, Entry] = (
        read_version_entries(first, plan.base_version)
        if plan.base_version
        else {}
    )
    final = _resolve_state(plan, sides, base)
    docs = _resolve_docs(plan, sides)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.reconcile-tmp")
    try:
        shutil.copyfile(first.path, temp)
        result = _build(plan, sides, final, docs, temp, reconciled_by)
        verify_reconciled(temp, plan, final, result[0])
        _verify_foreign(temp, plan, list(sides.values()))
        digest = file_sha256(temp)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return ReconcileResult(
        target,
        result[0],
        result[1],
        digest,
        len(plan.clashes),
        len(plan.auto),
    )


def _verify_foreign(
    path: Path, plan: ReconcilePlan, sides: list[Side]
) -> None:
    conn = open_readonly(path)
    try:
        found = read_foreign(conn)
    finally:
        conn.close()
    if not check_foreign(found, plan, sides):
        raise VerificationError("rows of another library were not kept")


def _build(
    plan: ReconcilePlan,
    sides: dict[str, Side],
    final: dict[str, Entry],
    docs: dict[str, str | None],
    temp: Path,
    reconciled_by: str,
) -> tuple[str, tuple[str, ...]]:
    cfg = settings()
    keys = cfg["meta_keys"]
    first = sides[plan.labels()[0]]
    stamp = plan.merged_at or _now()
    conn = sqlite3.connect(temp)
    try:
        for statement in _TABLES:
            conn.execute(statement)
        suspend_triggers(conn)
        flag = first.compressed
        known = {r.fingerprint: r.name for r in first.versions.values()}
        heads: dict[str, str | None] = {}
        for label in plan.labels():
            side = sides[label]
            head = _import_history(conn, side, known)
            heads[label] = _snapshot(conn, side, head, flag, known, stamp)
        parents = list(dict.fromkeys(h for h in heads.values() if h))
        conn.execute("DELETE FROM state")
        entries: dict[str, str] = {}
        for key, entry in final.items():
            data = _flag(entry, flag)
            conn.execute(
                "INSERT INTO state (key, value) VALUES (?, ?)", (key, data)
            )
            entries[key] = _put_blob(conn, data, flag)
        name = _free_name(conn, first.head or "0_0_1")
        _insert_version(
            conn,
            name,
            str(cfg["merge_bump_type"]),
            "reconciliation of " + ", ".join(plan.labels()),
            reconciled_by,
            stamp,
            parents,
            entries,
        )
        conn.execute(
            "INSERT INTO _reconcile_log VALUES (?, ?)",
            (name, _log(plan, name, reconciled_by, heads)),
        )
        _meta_set(conn, keys["schema"], str(cfg["canonical_schema_version"]))
        _meta_set(conn, keys["compressed"], "1" if flag else "0")
        _meta_set(conn, keys["head"], name)
        if plan.project_id is None:
            plan.project_id = (
                _meta_get(conn, keys["project_id"])
                or (
                    hashlib.sha256(
                        "".join(sorted(s.sha256 for s in plan.sides)).encode()
                    ).hexdigest()[:32]
                )
            )
        _meta_set(conn, keys["project_id"], plan.project_id)
        write_foreign(conn, plan, list(sides.values()))
        restore_triggers(conn, list(sides.values()))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    if docs:
        _write_docs(temp, plan, sides, docs, reconciled_by)
    carry_namespaces(temp, list(sides.values()), reconciled_by)
    return name, tuple(parents)


def verify_reconciled(
    path: str | Path,
    plan: ReconcilePlan,
    expected: dict[str, Entry] | None = None,
    version: str | None = None,
) -> None:
    """Reopen a reconciled store and check it against its plan.

    Raises:
        VerificationError: The store is unreadable, lacks the merge
            version, its identity or its recorded parents, or its
            working view differs from what the plan resolved.
    """
    try:
        side = read_side(path, "result")
    except (KepyReconcileError, OSError, sqlite3.Error) as error:
        raise VerificationError(f"result does not reopen: {error}") from error
    merge = side.versions.get(side.head or "")
    if merge is None or merge.bump_type != settings()["merge_bump_type"]:
        raise VerificationError("head is not a merge version")
    if version is not None and merge.name != version:
        raise VerificationError("head differs from the merge written")
    if side.project_id != plan.project_id:
        raise VerificationError("project identity was not kept")
    if expected is not None:
        got = {k: e.digest for k, e in side.state.items()}
        want = {k: e.digest for k, e in expected.items()}
        if got != want:
            raise VerificationError("working view differs from the plan")
    conn = sqlite3.connect(
        f"{Path(path).resolve().as_uri()}?mode=ro", uri=True
    )
    try:
        row = conn.execute(
            "SELECT 1 FROM _reconcile_log WHERE version=?", (merge.name,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise VerificationError("the merge has no audit record")
