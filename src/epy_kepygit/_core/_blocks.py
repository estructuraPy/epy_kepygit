"""Three-way merge of documents block by block (diff3 over blocks)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple

from epy_kepygit._core._text import block_separator, blocks

__all__ = [
    "Hunk",
    "Segment",
    "join_blocks",
    "merge_blocks",
    "merge_texts",
    "splice",
]


class Hunk(NamedTuple):
    """One side's edit: base blocks ``[start, end)`` become ``blocks``."""

    start: int
    end: int
    label: str
    blocks: tuple[str, ...]


class Segment(NamedTuple):
    """A stretch of the base, kept, taken from the sides, or clashing.

    ``versions`` holds, for a clash, what every side has in place of
    ``base[start:end]``; ``blocks`` is the merged text of any other
    segment.
    """

    start: int
    end: int
    blocks: tuple[str, ...]
    versions: Mapping[str, tuple[str, ...]] | None


def _hunks(base: list[str], label: str, side: list[str]) -> list[Hunk]:
    matcher = SequenceMatcher(None, base, side, autojunk=False)
    return [
        Hunk(i1, i2, label, tuple(side[j1:j2]))
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def _joins(cluster: list[Hunk], end: int, hunk: Hunk) -> bool:
    if hunk.start < end:
        return True
    if hunk.start > end:
        return False
    inserting = hunk.start == hunk.end
    return inserting or any(h.start == h.end == end for h in cluster)


def _clusters(hunks: list[Hunk]) -> list[list[Hunk]]:
    found: list[list[Hunk]] = []
    end = 0
    for hunk in sorted(hunks, key=lambda h: (h.start, h.end, h.label)):
        if found and _joins(found[-1], end, hunk):
            found[-1].append(hunk)
            end = max(end, hunk.end)
        else:
            found.append([hunk])
            end = hunk.end
    return found


def _apply(
    base: list[str], start: int, end: int, hunks: list[Hunk]
) -> tuple[str, ...]:
    out: list[str] = []
    at = start
    for hunk in sorted(hunks, key=lambda h: (h.start, h.end)):
        out.extend(base[at : hunk.start])
        out.extend(hunk.blocks)
        at = hunk.end
    out.extend(base[at:end])
    return tuple(out)


def merge_blocks(
    base: list[str], sides: Mapping[str, list[str]]
) -> list[Segment]:
    """Merge the sides' block lists against their common ancestor.

    Edits that touch different stretches of the base are merged. Edits
    that overlap (or insert at the same point) and differ become a
    clash segment carrying every side's version of the stretch.

    Returns:
        The segments in document order; concatenating their ``blocks``
        (for clashes: a chosen version) gives the merged document.
    """
    hunks = [
        hunk
        for label, side in sides.items()
        for hunk in _hunks(base, label, side)
    ]
    segments: list[Segment] = []
    at = 0
    for cluster in _clusters(hunks):
        start = min(h.start for h in cluster)
        end = max(h.end for h in cluster)
        if start > at:
            segments.append(Segment(at, start, tuple(base[at:start]), None))
        versions = {
            label: _apply(
                base, start, end, [h for h in cluster if h.label == label]
            )
            for label in sides
        }
        touched = {versions[h.label] for h in cluster}
        if len(touched) == 1:
            segments.append(Segment(start, end, next(iter(touched)), None))
        else:
            segments.append(Segment(start, end, (), versions))
        at = end
    if at < len(base):
        segments.append(Segment(at, len(base), tuple(base[at:]), None))
    return segments


def splice(
    segments: list[Segment],
    decide: Callable[[Segment], tuple[str, ...]],
) -> list[str]:
    """Return the merged blocks, asking ``decide`` for each clash."""
    out: list[str] = []
    for segment in segments:
        out.extend(decide(segment) if segment.versions else segment.blocks)
    return out


def merge_texts(base: str, sides: Mapping[str, str]) -> list[Segment]:
    """Merge whole texts: they are cut into blocks first."""
    return merge_blocks(
        blocks(base), {label: blocks(text) for label, text in sides.items()}
    )


def join_blocks(items: Sequence[str]) -> str:
    """Return the text of ``items`` laid out as one document."""
    return block_separator().join(items)
