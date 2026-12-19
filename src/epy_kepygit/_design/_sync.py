"""Find the versions of one project that sit together in a folder.

Files are linked by the CONTENT of their stores (project identity, then
shared history). The file-name patterns of the sync clients, kept in
``_config/_catalogs/sync_conflict_patterns.epyson``, are only a hint reported
beside each file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from epy_kepygit._design._errors import UnsafeStoreError, UnsupportedStoreError
from epy_kepygit._design._reader import Side, read_side
from epy_kepygit._design._settings import settings, sync_patterns

__all__ = [
    "ScanResult",
    "VersionGroup",
    "find_project_versions",
    "find_sync_conflicts",
    "name_hint",
]


@dataclass(frozen=True)
class VersionGroup:
    """Files of one project and the sync client each name hints at."""

    paths: tuple[Path, ...]
    project_id: str | None
    hints: dict[Path, str | None] = field(compare=False)

    @property
    def hinted(self) -> bool:
        """Whether some file name looks like a sync-conflict copy."""
        return any(self.hints.values())


@dataclass(frozen=True)
class ScanResult:
    """Groups of versions plus the files that were refused."""

    groups: tuple[VersionGroup, ...]
    refused: dict[Path, str]


def name_hint(name: str) -> str | None:
    """Return the client whose conflict-copy pattern ``name`` matches."""
    for item in sync_patterns()["patterns"]:
        if re.search(item["regex"], name):
            return str(item["client"])
    return None


def _keys(side: Side) -> set[str]:
    found: set[str] = set()
    if side.project_id is not None:
        found.add("id:" + side.project_id)
    for rec in side.versions.values():
        if not rec.parents:
            found.add("root:" + rec.fingerprint)
    for items in side.docs.values():
        found.add("root:" + items[0].fingerprint)
    return found


def _candidates(folder: Path, recursive: bool) -> list[Path]:
    suffixes = tuple(settings()["store_suffixes"])
    pool = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(
        (p for p in pool if p.is_file() and p.suffix in suffixes),
        key=lambda p: str(p).casefold(),
    )


def find_project_versions(
    folder: str | Path, *, recursive: bool = False
) -> ScanResult:
    """Group the stores of ``folder`` that are versions of one project.

    A file joins a group by sharing its project identity or the root of
    its history with another file. Unsafe files (busy, truncated,
    corrupt, not a store) are never grouped: they are listed in
    ``refused`` with the reason. Only groups of two or more files are
    returned.
    """
    root = Path(folder)
    sides: list[Side] = []
    refused: dict[Path, str] = {}
    for path in _candidates(root, recursive):
        try:
            sides.append(read_side(path, path.name))
        except (UnsafeStoreError, UnsupportedStoreError) as error:
            refused[path] = f"{type(error).__name__}: {error}"
    parent = list(range(len(sides)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: dict[str, int] = {}
    for index, side in enumerate(sides):
        for key in _keys(side):
            if key in owner:
                parent[find(index)] = find(owner[key])
            else:
                owner[key] = index
    buckets: dict[int, list[Side]] = {}
    for index, side in enumerate(sides):
        buckets.setdefault(find(index), []).append(side)
    groups = []
    for members in buckets.values():
        if len(members) < 2:
            continue
        ids = sorted({m.project_id for m in members if m.project_id})
        groups.append(
            VersionGroup(
                tuple(m.path for m in members),
                ids[0] if ids else None,
                {m.path: name_hint(m.path.name) for m in members},
            )
        )
    return ScanResult(tuple(groups), refused)


def find_sync_conflicts(
    folder: str | Path, *, recursive: bool = False
) -> ScanResult:
    """Return only the groups where a file name also looks like a conflict.

    The link between the files is still their content; the name only
    narrows the list. Use :func:`find_project_versions` to see copies
    the user renamed.
    """
    scan = find_project_versions(folder, recursive=recursive)
    return ScanResult(tuple(g for g in scan.groups if g.hinted), scan.refused)
