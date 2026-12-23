"""The one ``complement_with`` resolver of the suite.

A standard is the union of the slices the libraries keep under its cite key (``_standards``, and ``_methods`` for
books). :class:`StandardChain` answers "what does standard X print at this path?" for ONE asking library: it looks in
the library's own slices and in the slices of the peer libraries it already depends on, reached only through their
``epy_suite_connect`` doors (``list_config`` / ``read_config``), never through a file. Where X leaves a gap the asking
library's ordered ``complement_with`` list names the next standards, walked breadth first. Cycles, a complement that
goes back to an edition the asking standard supersedes, two libraries holding one block, and a cite key no reachable
library holds are all refused by name.
"""

from __future__ import annotations

import copy
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._standard_envelope import (
    StandardRecordError,
    child_governor,
    load_standard_record,
    schema,
    validate_standard,
)

__all__ = [
    "Resolved",
    "ResolvedBlock",
    "StandardChain",
    "StandardChainError",
    "StandardCycleError",
    "StandardDoor",
    "StandardGapError",
    "StandardOwnershipError",
    "StandardSupersedesError",
    "StandardUnreachableError",
]


class StandardChainError(ConfigEntryError):
    """A question the complement chain cannot answer; the subclasses name why."""


class StandardGapError(StandardChainError):
    """Every standard on the chain leaves the path unprinted."""


class StandardCycleError(StandardChainError):
    """The ``complement_with`` lists lead back to a standard already on their own route."""


class StandardOwnershipError(StandardChainError):
    """Two slices hold the same block of one cite key (a block has one owner in the suite)."""


class StandardUnreachableError(StandardChainError):
    """No library reachable from the asking one holds a slice of the cite key."""


class StandardSupersedesError(StandardChainError):
    """A standard complements itself with an edition it supersedes."""


class _Reader(Protocol):
    def list_config(self, category: str) -> list[str]: ...

    def read_config(self, category: str, config_id: str) -> dict[str, Any]: ...


class StandardDoor(_Reader, Protocol):
    """The ``epy_suite_connect`` door of a peer library: a module that publishes ``list_config`` and ``read_config``."""

    __name__: str


@dataclass(frozen=True)
class Resolved:
    """One resolved value with where it came from.

    Attributes:
        value: The printed value.
        source: The inline ``source`` that governs it in the supplying slice.
        supplied_by: The cite key of the standard that printed it.
        library: The library whose slice holds it.
        category: ``_standards`` or ``_methods``.
        hop: ``complement_with`` jumps from the asked standard (0 is the standard itself, whichever library holds it).
        path: The cite keys walked, from the asked standard to the supplier.
    """

    value: Any
    source: dict[str, Any]
    supplied_by: str
    library: str
    category: str
    hop: int
    path: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedBlock:
    """A merged object and the provenance of each of its leaves.

    Attributes:
        data: The merged object; a key no standard prints is absent.
        leaves: ``{path from the block root: Resolved}`` for every leaf of ``data``.
    """

    data: dict[str, Any]
    leaves: dict[tuple[str, ...], Resolved]


@dataclass(frozen=True)
class _Slice:
    library: str
    category: str
    document: dict[str, Any]


@dataclass(frozen=True)
class _Node:
    cite_key: str
    hop: int
    route: tuple[str, ...]
    slices: tuple[_Slice, ...]


@dataclass(frozen=True)
class _Found:
    """A path located in one slice: the node there (None when unprinted), its governor and any needs_source reason."""

    node: Any
    governor: Any
    reason: str | None


_Memo = dict[tuple[str, str, str], dict[str, Any]]
_RESERVED_NEEDS: Final[str] = "needs_source"


def _library_of(door: Any) -> str:
    return str(door.__name__).partition(".")[0]


def _locate(document: Mapping[str, Any], path: Sequence[str]) -> _Found:
    """Walk ``path`` in a slice: the node, its governing source, and the reason the norm leaves it unprinted."""
    node: Any = document
    governor: Any = None
    for index, key in enumerate(path):
        if not isinstance(node, Mapping):
            return _Found(None, None, None)
        needs = node.get(_RESERVED_NEEDS, {})
        reason = needs.get(key)
        if key not in node or node[key] is None:
            return _Found(None, None, reason)
        governor = None if index == 0 else child_governor(node, key, governor)
        node = node[key]
    return _Found(node, governor, None)


def _leaves(
    node: Mapping[str, Any],
    inherited: Any,
    reserved: frozenset[str],
) -> Iterator[tuple[tuple[str, ...], Any, Any]]:
    """Yield ``(path, value, governing source)`` for every non-null leaf under an object, sources inherited."""
    for key, value in node.items():
        if key in reserved or value is None:
            continue
        governor = child_governor(node, key, inherited)
        if isinstance(value, Mapping):
            for sub, leaf, source in _leaves(value, governor, reserved):
                yield (key, *sub), leaf, source
        else:
            yield (key,), value, governor


class StandardChain:
    """Resolve what a standard prints, following ``complement_with`` into peer libraries through their doors.

    Args:
        library: The asking library (equal to ``store.library``); only its slices carry the complement lists.
        store: The asking library's :class:`ConfigStore`.
        peers: The ``epy_suite_connect`` doors (modules) of the libraries the asking one already depends on. A door
            needs only ``list_config`` and ``read_config``.

    Raises:
        ValueError: When ``library`` is not the library of ``store``.
    """

    def __init__(
        self,
        library: str,
        store: ConfigStore,
        peers: Sequence[StandardDoor] = (),
    ) -> None:
        if library != store.library:
            raise ValueError(
                f"StandardChain({library!r}) was given the store of {store.library!r}."
            )
        self.library = library
        self._store = store
        self._readers: list[tuple[str, _Reader]] = [
            (library, store),
            *[(_library_of(door), door) for door in peers],
        ]
        data = schema()
        self._reserved = frozenset(data["reserved_body_keys"])
        self._categories: dict[str, Any] = data["categories"]

    # -- public questions ----------------------------------------------------------------------------------

    def record(self, standard_id: str) -> dict[str, Any]:
        """Return this library's own slice of ``standard_id`` whole, its envelope checked."""
        return load_standard_record(self._store, standard_id)

    def chain(self, standard_id: str, *path: str) -> tuple[str, ...]:
        """Return the cite keys walked for ``path``, breadth first, the asked standard first."""
        block = self._block(path)
        return tuple(
            node.cite_key for node in self._walk(standard_id, block, {})
        )

    def value(self, standard_id: str, *path: str) -> Resolved:
        """Return the first printed leaf at ``path`` along the chain.

        Raises:
            StandardGapError: When no standard on the chain prints it; the message carries the recorded reasons.
            StandardChainError: When the path names an object (use :meth:`block`) or a chain rule is broken.
        """
        reasons: list[str] = []
        walked: list[str] = []
        for node, holder, found in self._hits(
            standard_id, path, reasons, walked
        ):
            if isinstance(found.node, Mapping):
                raise StandardChainError(
                    f"{self.library}: {standard_id!r} path {'.'.join(path)!r} is an object; read it with block()."
                )
            return self._resolved(found.node, found.governor, node, holder)
        raise self._gap(standard_id, path, walked, reasons)

    def block(self, standard_id: str, *path: str) -> ResolvedBlock:
        """Return the object at ``path`` merged key by key along the chain.

        The first standard that prints a key wins; keys it leaves absent or null are filled from the next ones,
        recursively inside objects. Lists and scalars are taken whole and are never merged. The keys of ``leaves``
        are paths relative to the returned object.

        Raises:
            StandardGapError: When no standard prints anything at ``path``.
            StandardChainError: When standards disagree on whether ``path`` is an object, or a chain rule is broken.
        """
        reasons: list[str] = []
        walked: list[str] = []
        data: dict[str, Any] = {}
        leaves: dict[tuple[str, ...], Resolved] = {}
        for node, holder, found in self._hits(
            standard_id, path, reasons, walked
        ):
            if not isinstance(found.node, Mapping):
                raise StandardChainError(
                    f"{self.library}: {node.cite_key!r} prints {'.'.join(path)!r} as a value, not an object."
                )
            for sub, leaf, source in _leaves(
                found.node, found.governor, self._reserved
            ):
                self._place(data, sub, leaf)
                leaves.setdefault(
                    sub, self._resolved(leaf, source, node, holder)
                )
        if not leaves:
            raise self._gap(standard_id, path, walked, reasons)
        return ResolvedBlock(data, leaves)

    def _hits(
        self,
        standard_id: str,
        path: Sequence[str],
        reasons: list[str],
        walked: list[str],
    ) -> Iterator[tuple[_Node, _Slice, _Found]]:
        """Yield every standard on the chain that prints something at ``path``; note why the others do not."""
        block = self._block(path)
        for node, holder in self._holders(standard_id, block, {}, reasons):
            walked.append(node.cite_key)
            if holder is None:
                continue
            found = _locate(holder.document, path)
            if found.node is None:
                if found.reason:
                    reasons.append(f"{node.cite_key}: {found.reason}")
                continue
            yield node, holder, found

    # -- internals -----------------------------------------------------------------------------------------

    @staticmethod
    def _block(path: Sequence[str]) -> str:
        if not path or not all(isinstance(key, str) and key for key in path):
            raise ValueError(
                "a standard path needs at least one non-empty key."
            )
        return path[0]

    @staticmethod
    def _place(data: dict[str, Any], sub: tuple[str, ...], leaf: Any) -> None:
        """Put ``leaf`` at ``sub`` in ``data`` unless an earlier standard already printed that key."""
        cursor = data
        for key in sub[:-1]:
            nxt = cursor.setdefault(key, {})
            if not isinstance(nxt, dict):
                raise StandardChainError(
                    f"standards disagree on whether {key!r} is an object or a value."
                )
            cursor = nxt
        if sub[-1] not in cursor:
            cursor[sub[-1]] = copy.deepcopy(leaf)
        elif isinstance(cursor[sub[-1]], dict):
            raise StandardChainError(
                f"standards disagree on whether {sub[-1]!r} is an object or a value."
            )

    def _resolved(
        self, value: Any, source: Any, node: _Node, holder: _Slice
    ) -> Resolved:
        return Resolved(
            copy.deepcopy(value),
            dict(source),
            node.cite_key,
            holder.library,
            holder.category,
            node.hop,
            node.route,
        )

    def _gap(
        self,
        standard_id: str,
        path: Sequence[str],
        walked: list[str],
        reasons: list[str],
    ) -> StandardGapError:
        why = "; ".join(reasons) if reasons else "no reason was recorded"
        return StandardGapError(
            f"{self.library}: {standard_id!r} path {'.'.join(path)!r} is not printed by any standard on its "
            f"complement_with chain {walked}. Recorded reasons: {why}."
        )

    def _slices(self, cite_key: str, memo: _Memo) -> tuple[_Slice, ...]:
        """Every slice of ``cite_key`` the asking library and its peers hold, each envelope-checked."""
        found: list[_Slice] = []
        for library, reader in self._readers:
            for category in self._categories:
                if cite_key in reader.list_config(category):
                    found.append(
                        _Slice(
                            library,
                            category,
                            self._read(
                                library, reader, category, cite_key, memo
                            ),
                        )
                    )
        return tuple(found)

    @staticmethod
    def _read(
        library: str,
        reader: _Reader,
        category: str,
        cite_key: str,
        memo: _Memo,
    ) -> dict[str, Any]:
        key = (library, category, cite_key)
        if key not in memo:
            document = reader.read_config(category, cite_key)
            findings = validate_standard(
                document, category=category, stem=cite_key
            )
            if findings:
                raise StandardRecordError(
                    f"{library} {category}/{cite_key}", findings
                )
            memo[key] = document
        return memo[key]

    def _own(self, cite_key: str, memo: _Memo) -> list[_Slice]:
        """The asking library's slices of ``cite_key`` that may carry a ``complement_with`` list."""
        return [
            _Slice(
                self.library,
                category,
                self._read(
                    self.library, self._store, category, cite_key, memo
                ),
            )
            for category, spec in self._categories.items()
            if "complement_with" not in spec["forbidden_keys"]
            and cite_key in self._store.list_config(category)
        ]

    def _targets(self, cite_key: str, block: str, memo: _Memo) -> list[str]:
        """The asking library's ordered complement list of ``cite_key`` nearest to ``block``."""
        targets: list[str] = []
        for own in self._own(cite_key, memo):
            inner = own.document.get(block)
            if isinstance(inner, Mapping) and "complement_with" in inner:
                targets.extend(inner["complement_with"])
            else:
                targets.extend(own.document["complement_with"])
        return targets

    def _assert_acyclic(self, start: str, block: str, memo: _Memo) -> None:
        """Refuse a cycle anywhere in the complement graph reachable from ``start``."""
        done: set[str] = set()

        def visit(cite_key: str, route: tuple[str, ...]) -> None:
            if cite_key in route:
                cycle = " -> ".join(
                    [*route[route.index(cite_key) :], cite_key]
                )
                raise StandardCycleError(
                    f"{self.library}: complement_with cycle {cycle}."
                )
            if cite_key in done:
                return
            for target in self._targets(cite_key, block, memo):
                visit(target, (*route, cite_key))
            done.add(cite_key)

        visit(start, ())

    def _superseded(self, cite_key: str, memo: _Memo) -> set[str]:
        """The cite keys ``cite_key`` supersedes, transitively, over every reachable slice."""
        seen: set[str] = set()
        queue = deque([cite_key])
        while queue:
            for piece in self._slices(queue.popleft(), memo):
                if "supersedes" not in piece.document:
                    continue
                for older in piece.document["supersedes"]:
                    if older not in seen:
                        seen.add(older)
                        queue.append(older)
        return seen

    def _walk(self, start: str, block: str, memo: _Memo) -> Iterator[_Node]:
        self._assert_acyclic(start, block, memo)
        queue: deque[_Node] = deque()
        seen = {start}
        queue.append(_Node(start, 0, (start,), self._slices(start, memo)))
        while queue:
            node = queue.popleft()
            if not node.slices:
                libraries = [name for name, _ in self._readers]
                raise StandardUnreachableError(
                    f"{self.library}: {node.cite_key!r} block {block!r} is held by no library reachable from "
                    f"{self.library} {libraries}; add the door dependency, never copy the block."
                )
            yield node
            older = None
            for target in self._targets(node.cite_key, block, memo):
                if older is None:
                    older = self._superseded(node.cite_key, memo)
                if target in older:
                    raise StandardSupersedesError(
                        f"{self.library}: {node.cite_key!r} complements itself with {target!r}, an edition it "
                        f"supersedes; the old edition is complemented by the new one, never the reverse."
                    )
                if target not in seen:
                    seen.add(target)
                    queue.append(
                        _Node(
                            target,
                            node.hop + 1,
                            (*node.route, target),
                            self._slices(target, memo),
                        )
                    )

    def _holders(
        self,
        start: str,
        block: str,
        memo: _Memo,
        reasons: list[str],
    ) -> Iterator[tuple[_Node, _Slice | None]]:
        """Yield each node of the walk with the one slice that prints ``block`` (None when none does)."""
        for node in self._walk(start, block, memo):
            holders = [
                piece
                for piece in node.slices
                if block in piece.document
                and piece.document[block] is not None
            ]
            if len(holders) > 1:
                names = [f"{p.library} {p.category}" for p in holders]
                raise StandardOwnershipError(
                    f"{self.library}: block {block!r} of {node.cite_key!r} is held by {names}; a block has one "
                    f"owner in the suite."
                )
            if not holders:
                for piece in node.slices:
                    why = piece.document.get(_RESERVED_NEEDS, {})
                    if block in why:
                        reasons.append(f"{node.cite_key}: {why[block]}")
            yield node, (holders[0] if holders else None)
