"""Build a reconciliation plan: identity, common ancestor, clashes."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

from epy_kepygit._core._blocks import join_blocks, merge_texts
from epy_kepygit._core._pickles import classify, decode, summarize
from epy_kepygit._core._plain import MISSING, digest_of, same, summary_of
from epy_kepygit._core._text import blocks, sha
from epy_kepygit._design._errors import (
    DifferentProjectError,
    NoSharedIdentityError,
    NotEnoughVersionsError,
)
from epy_kepygit._design._foreign import foreign_units
from epy_kepygit._design._plan import (
    AutoTake,
    Clash,
    ReconcilePlan,
    SideInfo,
)
from epy_kepygit._design._reader import (
    DocVersion,
    Entry,
    Side,
    VersionRec,
    read_side,
    read_version_entries,
)
from epy_kepygit._design._roles import ProjectSettings
from epy_kepygit._design._settings import field_declarations_key, settings
from epy_kepygit._design._structured import (
    Leaf,
    block_unit,
    load_plain,
    merge_value,
    path_unit,
)

__all__ = ["build_plan", "order_sides", "side_labels"]

_UNCOMMITTED = "(uncommitted working view)"
_STATE = "state:"
_DOC = "doc:"


def side_labels(count: int) -> list[str]:
    """Return the labels of ``count`` sides (``mine``/``theirs`` for 2)."""
    cfg = settings()
    if count == 2:
        return list(cfg["side_labels_pair"])
    return [
        str(cfg["side_label_template"]).format(n=n + 1) for n in range(count)
    ]


def _head_stamp(side: Side) -> str:
    rec = side.versions.get(side.head or "")
    return rec.created_at if rec else ""


def order_sides(sides: list[Side], mine: Path | None) -> list[Side]:
    """Order sides deterministically; ``mine`` (if given) goes first.

    The rest are sorted by the creation time of their head version
    (oldest first, files without versions first), ties by file name.
    """
    ordered = sorted(
        sides, key=lambda s: (_head_stamp(s), s.path.name.casefold())
    )
    if mine is not None:
        first = [s for s in ordered if s.path.resolve() == mine.resolve()]
        ordered = first + [s for s in ordered if s not in first]
    return ordered


def _identity(sides: list[Side], confirm: bool) -> tuple[str | None, str]:
    ids = {s.project_id for s in sides if s.project_id is not None}
    if len(ids) > 1:
        raise DifferentProjectError(
            "the files record different project identities: "
            + ", ".join(sorted(ids))
        )
    shared = set.intersection(*(s.history() for s in sides))
    known = next(iter(ids), None)
    if known is not None and all(s.project_id == known for s in sides):
        return known, "project_id"
    if shared:
        return known, "shared_history"
    if confirm:
        return known, "user_confirmed"
    raise NoSharedIdentityError(
        "no project identity and no shared history link these files; "
        "pass confirm_same_project=True only if you know they are one "
        "project"
    )


def _base_version(sides: list[Side]) -> str | None:
    common = set.intersection(
        *({r.fingerprint for r in s.versions.values()} for s in sides)
    )
    best = [
        r
        for r in sorted(sides[0].versions.values(), key=lambda r: -r.seq)
        if r.fingerprint in common
    ]
    return best[0].name if best else None


class _Limits(NamedTuple):
    binary: list[str]
    framing: list[str]
    code: list[str]
    chars: int


def _info(
    entry: Entry | None, limits: _Limits
) -> tuple[str | None, str | None, str | None]:
    if entry is None:
        return None, None, None
    payload = decode(entry.stored, entry.compressed)
    kind = classify(payload, limits.binary, limits.framing, limits.code)
    return entry.digest, summarize(payload, kind, limits.chars), kind


def _blame(side: Side, key: str, stop: str | None) -> dict[str, str | None]:
    head = side.versions.get(side.head or "")
    live = side.state.get(key)
    held = head.entries.get(key) if head else None
    if (live is None) != (held is None) or (
        live is not None
        and held is not None
        and hashlib.sha256(live.stored).hexdigest() != held
    ):
        return {"author": _UNCOMMITTED, "at": None, "version": None}
    rec = head
    while rec is not None and rec.fingerprint != stop:
        prev = side.versions.get(rec.parents[0]) if rec.parents else None
        if rec.entries.get(key) != (prev.entries.get(key) if prev else None):
            return {
                "author": rec.author,
                "at": rec.created_at,
                "version": rec.name,
            }
        rec = prev
    return {"author": None, "at": None, "version": None}


def _limits() -> _Limits:
    cfg = settings()
    return _Limits(
        cfg["binary_opcodes"],
        cfg["framing_opcodes"],
        cfg["code_opcodes"],
        int(cfg["summary_chars"]),
    )


def _classify(
    digests: dict[str, str | None],
    base: str | None,
    has_base: bool,
) -> tuple[str, list[str] | None]:
    """Return ``(rule, labels)`` for an auto take or ``("clash", None)``."""
    if has_base:
        changed = {k: v for k, v in digests.items() if v != base}
        if not changed:
            return "unchanged", []
        if len(set(changed.values())) == 1:
            rule = "one_side" if len(changed) == 1 else "identical"
            return rule, list(changed)
        return "clash", None
    if len(set(digests.values())) == 1:
        return "identical", list(digests)
    return "clash", None


def _kind(
    digests: dict[str, str | None],
    kinds: Mapping[str, str | None],
    base: str | None,
    has_base: bool,
) -> str:
    moved = {k: v for k, v in digests.items() if not has_base or v != base}
    if any(v is None for v in moved.values()):
        return "deleted_vs_modified"
    present = [k for k, v in digests.items() if v is not None]
    if all(kinds[k] == "binary" for k in present):
        return "binary"
    return "added_both" if base is None else "modified_both"


def _state_units(
    sides: list[Side], base_name: str | None, plan: ReconcilePlan
) -> None:
    limits = _limits()
    base_rec = sides[0].versions[base_name] if base_name else None
    base_entries = (
        read_version_entries(sides[0], base_name) if base_name else {}
    )
    keys = sorted({k for s in sides for k in s.state} | set(base_entries))
    for key in keys:
        digests: dict[str, str | None] = {}
        texts: dict[str, str | None] = {}
        kinds: dict[str, str | None] = {}
        for side in sides:
            digests[side.label], texts[side.label], kinds[side.label] = _info(
                side.state.get(key), limits
            )
        b_digest, b_text, _ = _info(base_entries.get(key), limits)
        has_base = base_rec is not None
        rule, taken = _classify(digests, b_digest, has_base)
        unit = _STATE + key
        if taken is not None:
            if rule != "unchanged":
                plan.auto.append(AutoTake(unit, rule, taken))
            continue
        if _structured_state(
            sides, key, base_entries.get(key), base_rec, plan
        ):
            continue
        renamed = None
        kind = _kind(digests, kinds, b_digest, has_base)
        if kind == "deleted_vs_modified" and b_digest is not None:
            renamed = _rename_target(
                sides, key, b_digest, digests, set(base_entries)
            )
            kind = "renamed" if renamed else kind
        changed_by = {
            s.label: _blame(s, key, base_rec.fingerprint if base_rec else None)
            for s in sides
            if digests[s.label] != b_digest or not has_base
        }
        plan.clashes.append(
            Clash(
                unit,
                kind,
                texts,
                digests,
                b_text,
                b_digest,
                changed_by,
                has_base,
                renamed,
            )
        )


def _structured_state(
    sides: list[Side],
    key: str,
    base_entry: Entry | None,
    base_rec: VersionRec | None,
    plan: ReconcilePlan,
) -> bool:
    """Merge inside one value by path; ``False`` leaves it a whole clash."""
    held = [side.state.get(key) for side in sides]
    base_plain = None if base_entry is None else load_plain(base_entry)
    plains = [None if e is None else load_plain(e) for e in held]
    if base_plain is None or base_rec is None or None in plains:
        return False
    by_label = {
        s.label: p.value for s, p in zip(sides, plains, strict=True) if p
    }
    found: list[Leaf] = []

    def collect(leaf: Leaf) -> object:
        found.append(leaf)
        return MISSING

    merge_value(base_plain.value, by_label, plan.record_id_fields, collect)
    if any(not leaf.path for leaf in found):
        return False
    changed = [
        label
        for label, value in by_label.items()
        if not same(value, base_plain.value)
    ]
    plan.auto.append(AutoTake("state:" + key, "merged", changed))
    chars = int(settings()["summary_chars"])
    declared = _declarations(sides)
    for leaf in found:
        field = declared.get(leaf.path[-1], {})
        moved = [k for k, v in leaf.values.items() if not same(v, leaf.base)]
        plan.clashes.append(
            Clash(
                path_unit(key, leaf.path),
                leaf.kind,
                {k: summary_of(v, chars) for k, v in leaf.values.items()},
                {k: digest_of(v) for k, v in leaf.values.items()},
                summary_of(leaf.base, chars),
                digest_of(leaf.base),
                {
                    s.label: _blame(s, key, base_rec.fingerprint)
                    for s in sides
                    if s.label in moved
                },
                True,
                state_key=key,
                path=list(leaf.path),
                record=leaf.record,
                field_unit=_text_of(field.get("unit")),
                field_decimals=_count_of(field.get("decimals")),
                field_label=_text_of(field.get("label")),
            )
        )
    return True


def _declarations(sides: list[Side]) -> dict[str, dict[str, Any]]:
    """Return the field declarations the project keeps in its own state.

    They live in the plain-data state entry named by
    ``field_declarations_key`` as ``{field: {"unit", "decimals",
    "label"}}``; the first side that carries one answers. A project
    without declarations yields nothing: no unit or precision is guessed.
    """
    key = field_declarations_key()
    for side in sides:
        entry = side.state.get(key)
        plain = None if entry is None else load_plain(entry)
        if plain is not None and isinstance(plain.value, dict):
            return {
                str(name): dict(item)
                for name, item in plain.value.items()
                if isinstance(item, dict)
            }
    return {}


def _text_of(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _count_of(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _rename_target(
    sides: list[Side],
    key: str,
    base_digest: str,
    digests: dict[str, str | None],
    known: set[str],
) -> str | None:
    for side in sides:
        if digests[side.label] is None:
            for other, entry in sorted(side.state.items()):
                if other not in known and entry.digest == base_digest:
                    return other
    return None


def _doc_base(sides: list[Side], path: str) -> DocVersion | None:
    sets = []
    for side in sides:
        sets.append({d.fingerprint for d in side.docs.get(path, [])})
    common = set.intersection(*sets)
    matches = [
        d for d in sides[0].docs.get(path, []) if d.fingerprint in common
    ]
    return matches[-1] if matches else None


def _doc_units(sides: list[Side], plan: ReconcilePlan) -> None:
    chars = int(settings()["summary_chars"])
    paths = sorted({p for s in sides for p in s.docs})
    for path in paths:
        base = _doc_base(sides, path)
        has_base = base is not None
        b_digest = base.sha256 if base else None
        digests: dict[str, str | None] = {}
        texts: dict[str, str | None] = {}
        for side in sides:
            latest = side.docs.get(path, [None])[-1]
            digests[side.label] = latest.sha256 if latest else None
            texts[side.label] = latest.text[:chars] if latest else None
        rule, taken = _classify(digests, b_digest, has_base)
        present = {k: v for k, v in digests.items() if v is not None}
        if not has_base and len(set(present.values())) == 1:
            # A document is never deleted, so a side without it lacks an
            # addition of the others.
            rule = "one_side" if len(present) == 1 else "identical"
            taken = list(present)
        unit = _DOC + path
        if taken is not None:
            if rule != "unchanged":
                plan.auto.append(AutoTake(unit, rule, taken))
            continue
        if (
            has_base
            and base is not None
            and all(path in s.docs for s in sides)
        ):
            _block_units(sides, path, base, plan)
            continue
        kinds = {label: "data" for label in digests}
        changed_by = {
            s.label: {
                "author": s.docs[path][-1].author or None,
                "at": s.docs[path][-1].created_at,
                "version": str(s.docs[path][-1].version),
            }
            for s in sides
            if path in s.docs and digests[s.label] != b_digest
        }
        plan.clashes.append(
            Clash(
                unit,
                _kind(digests, kinds, b_digest, has_base),
                texts,
                digests,
                base.text[:chars] if base else None,
                b_digest,
                changed_by,
                has_base,
            )
        )


def _heading(items: list[str], start: int) -> str | None:
    """Return the heading of the section that holds block ``start``.

    The nearest heading block at or before ``start`` (a block opening with
    the marker declared in ``reconcile_settings``), stripped of the marker;
    ``None`` when the text has no heading above the block.
    """
    marker = str(settings()["heading_marker"])
    for block in reversed(items[: start + 1]):
        if block.startswith(marker):
            return block.splitlines()[0].lstrip(marker).strip()
    return None


def _block_units(
    sides: list[Side], path: str, base: DocVersion, plan: ReconcilePlan
) -> None:
    """Merge one document block by block; overlaps become clashes."""
    latest = {s.label: s.docs[path][-1] for s in sides}
    segments = merge_texts(base.text, {k: v.text for k, v in latest.items()})
    plan.auto.append(
        AutoTake(
            "doc:" + path,
            "merged",
            [k for k, v in latest.items() if v.sha256 != base.sha256],
        )
    )
    base_blocks = blocks(base.text)
    for seg in segments:
        if not seg.versions:
            continue
        texts: dict[str, str | None] = {
            k: join_blocks(v) for k, v in seg.versions.items()
        }
        old = base_blocks[seg.start : seg.end]
        old_text = join_blocks(old)
        if not old:
            kind = "added_both"
        elif any(not v for v in seg.versions.values()):
            kind = "deleted_vs_modified"
        else:
            kind = "modified_both"
        plan.clashes.append(
            Clash(
                block_unit(path, seg.start, seg.end),
                kind,
                texts,
                {k: sha(t or "") for k, t in texts.items()},
                old_text,
                sha(old_text),
                {
                    k: {
                        "author": latest[k].author or None,
                        "at": latest[k].created_at,
                        "version": str(latest[k].version),
                    }
                    for k, t in texts.items()
                    if t != old_text
                },
                True,
                doc_path=path,
                blocks=[seg.start, seg.end],
                heading=_heading(base_blocks, seg.start),
            )
        )


def build_plan(
    paths: Sequence[str | Path],
    *,
    mine: str | Path | None = None,
    confirm_same_project: bool = False,
    project_settings: ProjectSettings | None = None,
) -> ReconcilePlan:
    """Compare N versions of one project and list what clashes.

    Sides are ordered by :func:`order_sides`; the base is the newest
    version (by the first side's sequence) present, with identical
    content and ancestry, in every side. Without one, every difference
    is a clash.

    Raises:
        NotEnoughVersionsError: Fewer than two distinct files.
        UnsafeStoreError: An input is busy, truncated or corrupt.
        DifferentProjectError: The files record different identities.
        NoSharedIdentityError: Nothing links the files and the caller
            did not confirm they are one project.

    Tables of other libraries are united row by row by primary key; a
    key with different values is a ``row:`` clash, and what cannot be
    united raises :class:`ForeignTableError`.

    Values that hold plain data are merged INSIDE: only the paths both
    sides changed differently clash, and lists of records are matched by
    the id fields ``project_settings`` declares (without them such a
    list clashes as a whole). Documents are merged block by block when a
    common ancestor exists.
    """
    unique = {Path(p).resolve(): Path(p) for p in paths}
    if len(unique) < 2:
        raise NotEnoughVersionsError("at least two distinct files needed")
    read = [read_side(path, "?") for path in unique.values()]
    sides = list({s.sha256: s for s in read}.values())
    if len(sides) < 2:
        raise NotEnoughVersionsError("the files are byte-identical")
    sides = order_sides(sides, Path(mine) if mine is not None else None)
    for side, label in zip(sides, side_labels(len(sides)), strict=True):
        side.label = label
    project_id, basis = _identity(sides, confirm_same_project)
    base_name = _base_version(sides)
    base_rec = sides[0].versions[base_name] if base_name else None
    plan = ReconcilePlan(
        sides=[_side_info(s) for s in sides],
        base_version=base_name,
        base_fingerprint=base_rec.fingerprint if base_rec else None,
        project_id=project_id,
        identity_basis=basis,
        record_id_fields=list(
            project_settings.record_id_fields if project_settings else []
        ),
        merged_at=datetime.now(timezone.utc).isoformat(),  # noqa: UP017
    )
    _state_units(sides, base_name, plan)
    _doc_units(sides, plan)
    foreign_units(sides, plan)
    return plan


def _side_info(side: Side) -> SideInfo:
    head = side.versions.get(side.head or "")
    return SideInfo(
        side.label,
        side.path.name,
        side.sha256,
        side.project_id,
        side.head,
        head.author if head else None,
        head.created_at if head else None,
    )
