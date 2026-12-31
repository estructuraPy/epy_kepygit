"""The reconciliation plan: clashes, resolutions and bulk policies."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from epy_kepygit._core._plain import canonical
from epy_kepygit._design._errors import (
    InvalidResolutionError,
    UnresolvedClashError,
)
from epy_kepygit._design._report import build_report

__all__ = [
    "AutoTake",
    "Clash",
    "Policy",
    "ReconcilePlan",
    "Resolution",
    "ResolutionPolicy",
    "SideInfo",
]

_CHOICES = ("side", "base", "both", "manual")
_LATEST = "latest_change"


@dataclass
class SideInfo:
    """One input file of a plan."""

    label: str
    file_name: str
    sha256: str
    project_id: str | None
    head: str | None
    head_author: str | None
    head_at: str | None


@dataclass
class Resolution:
    """What the user decided for one clash."""

    choice: str
    side: str | None = None
    manual: Any = None
    policy: str | None = None


@dataclass
class AutoTake:
    """A unit taken without a decision (one side or identical)."""

    unit: str
    rule: str
    taken_from: list[str]


@dataclass
class Clash:
    """One unit on which the sides disagree."""

    unit: str
    kind: str
    values: dict[str, str | None]
    digests: dict[str, str | None]
    base: str | None
    base_digest: str | None
    changed_by: dict[str, dict[str, str | None]]
    has_base: bool
    renamed_to: str | None = None
    resolution: Resolution | None = None
    state_key: str | None = None
    path: list[str] | None = None
    record: dict[str, str | None] | None = None
    doc_path: str | None = None
    blocks: list[int] | None = None
    heading: str | None = None
    field_unit: str | None = None
    """Unit the project declares for the clashing field."""
    field_decimals: int | None = None
    """Decimals the project declares for the clashing field."""
    field_label: str | None = None
    """Display label the project declares for the clashing field."""
    table: str | None = None
    """Table of another library that holds the clashing row."""


@dataclass
class ReconcilePlan:
    """Everything decided or still open about joining N versions."""

    sides: list[SideInfo]
    base_version: str | None
    base_fingerprint: str | None
    project_id: str | None
    identity_basis: str
    clashes: list[Clash] = field(default_factory=list)
    auto: list[AutoTake] = field(default_factory=list)
    record_id_fields: list[str] = field(default_factory=list)
    merged_at: str = ""

    def labels(self) -> list[str]:
        """Return the side labels in plan order."""
        return [side.label for side in self.sides]

    def unresolved(self) -> list[Clash]:
        """Return the clashes with no resolution yet."""
        return [item for item in self.clashes if item.resolution is None]

    def clash(self, unit: str) -> Clash:
        """Return the clash of ``unit``."""
        for item in self.clashes:
            if item.unit == unit:
                return item
        raise KeyError(f"no clash on {unit!r}")

    def resolve(
        self,
        unit: str,
        choice: str,
        *,
        manual: Any = None,
    ) -> None:
        """Resolve one clash.

        A clash on a row of another library (``row:`` units) takes only
        the label of a side that holds the row.

        Args:
            unit: The clash's unit id.
            choice: A side label, ``base``, ``both`` or ``manual``.
            manual: The value for ``manual``: JSON data or ``bytes``.

        Raises:
            InvalidResolutionError: The choice does not fit the clash.
        """
        item = self.clash(unit)
        item.resolution = self._build(item, choice, manual, None)

    def _build(
        self,
        item: Clash,
        choice: str,
        manual: Any,
        policy: str | None,
    ) -> Resolution:
        if item.table is not None and choice not in item.digests:
            raise InvalidResolutionError(
                f"{item.unit}: a row clash takes a side that holds the row"
            )
        if choice in self.labels():
            return Resolution("side", choice, None, policy)
        if choice not in _CHOICES or choice == "side":
            raise InvalidResolutionError(
                f"{item.unit}: unknown choice {choice!r}"
            )
        if choice == "base" and not item.has_base:
            raise InvalidResolutionError(
                f"{item.unit}: there is no common ancestor to take"
            )
        if choice == "both":
            present = {v for v in item.digests.values() if v is not None}
            if len(present) < 2:
                raise InvalidResolutionError(
                    f"{item.unit}: 'both' needs two different values"
                )
        if choice == "manual" and manual is None:
            raise InvalidResolutionError(
                f"{item.unit}: 'manual' needs a value"
            )
        if choice == "manual":
            self._check_manual(item, manual)
        return Resolution(choice, None, manual, policy)

    @staticmethod
    def _check_manual(item: Clash, manual: Any) -> None:
        if item.path is not None:
            try:
                canonical(manual)
            except TypeError as error:
                raise InvalidResolutionError(
                    f"{item.unit}: a path takes plain data only ({error})"
                ) from error
        elif item.doc_path is not None and not isinstance(manual, str):
            raise InvalidResolutionError(
                f"{item.unit}: a document block needs a text value"
            )

    def apply_policy(self, policy: Policy) -> int:
        """Resolve every still-open clash the policy matches.

        Resolutions already set are never overridden. Returns how many
        clashes were resolved.
        """
        done = 0
        for item in self.unresolved():
            choice = policy.pick(item, self.labels())
            if choice is None:
                continue
            try:
                built = self._build(item, choice, None, policy.name)
            except InvalidResolutionError:
                continue  # stays open and is listed when applying
            item.resolution = built
            done += 1
        return done

    def require_resolved(self) -> None:
        """Raise unless every clash has a resolution."""
        open_units = [item.unit for item in self.unresolved()]
        if open_units:
            raise UnresolvedClashError(open_units)

    def to_report(
        self,
        language: str,
        *,
        audit: Sequence[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Return a printable report as plain data, in ``es`` or ``en``.

        It holds the sides with author and time, the automatic takes
        counted by kind, every clash with its path, kind, summarised
        values, who changed it and its resolution, and the ``audit``
        records (see :func:`read_audit`) when given.

        Raises:
            ValueError: ``language`` is not a language of the report.
        """
        return build_report(self, language, audit)

    def to_json(self) -> str:
        """Serialize the plan; manual bytes travel as base64."""
        data = asdict(self)
        for item in data["clashes"]:
            res = item["resolution"]
            if res is not None and isinstance(res["manual"], bytes):
                res["manual"] = {
                    "__bytes__": base64.b64encode(res["manual"]).decode()
                }
        return json.dumps(data, indent=1, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> ReconcilePlan:
        """Rebuild a plan from :meth:`to_json`."""
        data = json.loads(text)
        clashes = []
        for raw in data.pop("clashes"):
            res = raw.pop("resolution")
            if res is not None:
                manual = res["manual"]
                if isinstance(manual, dict) and "__bytes__" in manual:
                    res["manual"] = base64.b64decode(manual["__bytes__"])
                res = Resolution(**res)
            clashes.append(Clash(**raw, resolution=res))
        return cls(
            sides=[SideInfo(**raw) for raw in data.pop("sides")],
            auto=[AutoTake(**raw) for raw in data.pop("auto")],
            clashes=clashes,
            **data,
        )


class Policy(Protocol):
    """Anything that can pick a resolution for a clash by a named rule."""

    @property
    def name(self) -> str:
        """Return the label stored in the audit trail."""
        ...  # pragma: no cover - a protocol stub is never run

    def pick(self, item: Clash, labels: list[str]) -> str | None:
        """Return the choice for ``item`` or ``None`` when no match."""
        ...  # pragma: no cover - a protocol stub is never run


@dataclass(frozen=True)
class ResolutionPolicy:
    """A bulk rule the user chooses explicitly.

    Attributes:
        name: A label stored in the audit trail.
        choose: A side label, ``base``, ``both`` or ``latest_change``
            (the side whose change is newest); ``None`` with ``author``
            means "the side that author changed".
        author: Match only clashes this author changed on some side.
        path_prefix: Match only units whose id starts with this.
        unit_kind: Match only clashes of this kind.
    """

    name: str
    choose: str | None = None
    author: str | None = None
    path_prefix: str | None = None
    unit_kind: str | None = None

    def pick(self, item: Clash, labels: list[str]) -> str | None:
        """Return the choice for ``item`` or ``None`` when no match."""
        if self.path_prefix and not item.unit.startswith(self.path_prefix):
            return None
        if self.unit_kind and item.kind != self.unit_kind:
            return None
        authored = [
            label
            for label in labels
            if item.changed_by.get(label, {}).get("author") == self.author
        ]
        if self.author is not None and not authored:
            return None
        if self.choose is None:
            return authored[0] if len(authored) == 1 else None
        if self.choose == _LATEST:
            stamped = {
                label: at
                for label, info in item.changed_by.items()
                if (at := info.get("at"))
            }
            return max(stamped, key=lambda k: stamped[k]) if stamped else None
        return self.choose
