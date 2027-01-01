"""Engineering criteria sets: the record, its validation and the typed views.

A criterion is a decision of the engineer that a calculation needs and that no
measurement gives. A library ships its sets as
``_config/_criteria/<set_id>.epyson``::

    {"criteria_set_id": "<set_id>", "title": {"es": ..., "en": ...},
     "criteria": {"<name>": <record>, ...}}

A record holds ``value``, ``unit`` (text or null), ``title``, exactly one of
``options`` or ``range`` (``[min, max]``, null for an open side) and
``basis``:

* ``"code"``: a clause supports the value; ``cite_key`` and ``locus`` are
  required.
* ``"engineering"``: no clause fixes it; ``reason`` is required, and a
  reference that recommends it is given as ``cite_key`` plus ``locus``.

``applies_when`` (``{fact: value or [values]}``) and ``confirm_with`` are
optional. Every text is an object with ``es`` and ``en``. An unknown key is
refused.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, cast

from epy_kepygit._core._emit import dumps_compact

__all__ = [
    "CRITERIA_CATEGORY",
    "Criterion",
    "CriteriaError",
    "CriteriaSet",
    "validate_criteria_set",
]

CRITERIA_CATEGORY: Final[str] = "_criteria"

_LANGUAGES: Final[tuple[str, str]] = ("es", "en")
_BASES: Final[tuple[str, str]] = ("code", "engineering")
_SET_KEYS: Final[frozenset[str]] = frozenset(
    {"criteria_set_id", "title", "criteria"}
)
_REQUIRED: Final[tuple[str, ...]] = ("value", "unit", "title", "basis")
_RECORD_KEYS: Final[frozenset[str]] = frozenset(
    {
        *_REQUIRED,
        "options",
        "range",
        "cite_key",
        "locus",
        "reason",
        "applies_when",
        "confirm_with",
    }
)
#: The only keys of a SHIPPED criterion a user overlay may change.
_USER_KEYS: Final[frozenset[str]] = frozenset(
    {"value", "reason", "confirm_with"}
)


class CriteriaError(LookupError):
    """A criteria set or criterion that is missing or malformed, by name."""


@dataclass(frozen=True)
class Criterion:
    """One criterion as read from a set, with where its value comes from.

    ``origin`` is ``"user"`` when the user's configuration gives the value and
    ``"shipped"`` when the library does.
    """

    set_id: str
    name: str
    value: Any
    unit: str | None
    basis: str
    title: Mapping[str, str]
    origin: str
    options: tuple[Any, ...] | None = None
    range: tuple[float | None, float | None] | None = None
    cite_key: str | None = None
    locus: Mapping[str, str] | None = None
    reason: Mapping[str, str] | None = None
    applies_when: Mapping[str, Any] | None = None
    confirm_with: Mapping[str, str] | None = None

    def unmet(self, facts: Mapping[str, Any]) -> list[str]:
        """Return why ``applies_when`` fails for ``facts`` (empty: applies).

        A condition whose fact is not given is unmet.
        """
        problems: list[str] = []
        for fact, wanted in (self.applies_when or {}).items():
            allowed = wanted if isinstance(wanted, list) else [wanted]
            if fact not in facts:
                problems.append(f"the fact {fact!r} is not given")
            elif not _among(facts[fact], cast("list[Any]", allowed)):
                problems.append(
                    f"{fact}={facts[fact]!r} is not among {allowed}"
                )
        return problems


@dataclass(frozen=True)
class CriteriaSet:
    """One effective set (shipped plus the user's overlay) and its hash."""

    set_id: str
    title: Mapping[str, str]
    criteria: Mapping[str, Criterion]
    origin: str
    content_hash: str


def _among(value: Any, allowed: list[Any]) -> bool:
    """Membership that does not take ``True`` for ``1``."""
    return any(
        item == value and isinstance(item, bool) == isinstance(value, bool)
        for item in allowed
    )


def _number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _scalar(value: Any) -> bool:
    return isinstance(value, (str, bool)) or _number(value)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _bilingual(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    mapping = cast("dict[str, Any]", value)
    return set(mapping) == set(_LANGUAGES) and all(
        _text(item) for item in mapping.values()
    )


def _bounds_problem(record: dict[str, Any]) -> str | None:
    """Check ``options``/``range`` and that ``value`` lies inside."""
    value = record.get("value")
    if ("options" in record) == ("range" in record):
        return "needs exactly one of 'options' or 'range'"
    if "options" in record:
        options = record["options"]
        if not isinstance(options, list) or not options:
            return "'options' must be a non-empty list"
        items = cast("list[Any]", options)
        if not all(_scalar(item) for item in items):
            return "'options' must hold texts, numbers or booleans"
        if not _among(value, items):
            return f"value {value!r} is not among the options {items}"
        return None
    limits = record["range"]
    if not isinstance(limits, list) or len(cast("list[Any]", limits)) != 2:
        return "'range' must be [min, max], null for an open side"
    low, high = cast("list[Any]", limits)
    if not all(end is None or _number(end) for end in (low, high)) or (
        low is None and high is None
    ):
        return "'range' needs at least one numeric limit"
    if low is not None and high is not None and low > high:
        return f"'range' {limits} is reversed"
    if not _number(value):
        return f"value {value!r} of a ranged criterion must be a number"
    if (low is not None and value < low) or (
        high is not None and value > high
    ):
        return f"value {value} is outside the range {limits}"
    return None


def _record_problems(record: Any) -> list[str]:
    if not isinstance(record, dict):
        return ["must be an object"]
    data = cast("dict[str, Any]", record)
    problems: list[str] = []
    unknown = sorted(set(data) - _RECORD_KEYS)
    if unknown:
        problems.append(f"unknown keys {unknown}")
    missing = [key for key in _REQUIRED if key not in data]
    if missing:
        problems.append(f"missing keys {missing}")
        return problems
    if not _scalar(data["value"]):
        problems.append("'value' must be a text, a number or a boolean")
    if data["unit"] is not None and not _text(data["unit"]):
        problems.append("'unit' must be a text or null")
    bounds = _bounds_problem(data)
    if bounds:
        problems.append(bounds)
    for key in ("title", "locus", "reason", "confirm_with"):
        if key in data and not _bilingual(data[key]):
            problems.append(f"{key!r} needs exactly the texts 'es' and 'en'")
    if "cite_key" in data and not _text(data["cite_key"]):
        problems.append("'cite_key' must be a text")
    basis = data["basis"]
    if basis not in _BASES:
        problems.append(f"'basis' must be one of {list(_BASES)}")
    elif basis == "code" and not ("cite_key" in data and "locus" in data):
        problems.append("basis 'code' needs 'cite_key' and 'locus'")
    elif basis == "engineering":
        if "reason" not in data:
            problems.append("basis 'engineering' needs 'reason'")
        if ("cite_key" in data) != ("locus" in data):
            problems.append("'cite_key' and 'locus' go together")
    if "applies_when" in data:
        when = data["applies_when"]
        if not isinstance(when, dict) or not when:
            problems.append("'applies_when' must be a non-empty object")
        else:
            for fact, wanted in cast("dict[str, Any]", when).items():
                items = (
                    cast("list[Any]", wanted)
                    if isinstance(wanted, list)
                    else [wanted]
                )
                if not items or not all(_scalar(item) for item in items):
                    problems.append(
                        f"'applies_when' {fact!r} needs a value or a list"
                    )
    return problems


def validate_criteria_set(
    document: Any, where: str, shipped: Any = None, overlay: Any = None
) -> None:
    """Refuse a set that breaks the record, naming every problem.

    Args:
        document: The effective set (shipped plus overlay, or a user set).
        where: Name of the entry, for the message.
        shipped: The shipped document when ``overlay`` is checked against it.
        overlay: The user's overlay: over a shipped criterion it may only
            change ``value``, ``reason`` and ``confirm_with``.

    Raises:
        CriteriaError: With one line per problem.
    """
    problems: list[str] = []
    if not isinstance(document, dict):
        raise CriteriaError(f"{where}: a criteria set must be a JSON object.")
    data = cast("dict[str, Any]", document)
    unknown = sorted(set(data) - _SET_KEYS)
    if unknown:
        problems.append(f"unknown keys {unknown}")
    if not _bilingual(data.get("title")):
        problems.append("the set needs a 'title' with 'es' and 'en'")
    criteria = data.get("criteria")
    if not isinstance(criteria, dict) or not criteria:
        problems.append("the set needs a non-empty 'criteria' object")
    else:
        for name, record in cast("dict[str, Any]", criteria).items():
            problems += [
                f"{name}: {problem}" for problem in _record_problems(record)
            ]
    if isinstance(shipped, dict) and isinstance(overlay, dict):
        problems += _overlay_problems(
            cast("dict[str, Any]", shipped), cast("dict[str, Any]", overlay)
        )
    if problems:
        raise CriteriaError(f"{where}: " + "; ".join(problems) + ".")


def _overlay_problems(
    shipped: dict[str, Any], overlay: dict[str, Any]
) -> list[str]:
    known = cast("dict[str, Any]", shipped.get("criteria", {}))
    edits = overlay.get("criteria")
    problems = [
        f"a user overlay cannot change {key!r}; save a set under a new id"
        for key in sorted(set(overlay) - {"criteria", "criteria_set_id"})
    ]
    if not isinstance(edits, dict):
        return problems
    for name, change in cast("dict[str, Any]", edits).items():
        if name in known and isinstance(change, dict):
            locked = sorted(set(cast("dict[str, Any]", change)) - _USER_KEYS)
            if locked:
                problems.append(
                    f"{name}: a user overlay cannot change {locked} of a "
                    "shipped criterion; save a set under a new id"
                )
    return problems


def build_set(
    set_id: str,
    document: dict[str, Any],
    user_values: frozenset[str],
    edited: bool,
) -> CriteriaSet:
    """Return the typed view of a validated effective document.

    Args:
        set_id: The entry id.
        document: The validated effective document.
        user_values: Names whose value the user's configuration gives.
        edited: Whether the user's configuration touches the set at all.
    """
    criteria: dict[str, Criterion] = {}
    for name, record in cast("dict[str, Any]", document["criteria"]).items():
        data = cast("dict[str, Any]", record)
        limits = data.get("range")
        options = data.get("options")
        criteria[name] = Criterion(
            set_id=set_id,
            name=name,
            value=data["value"],
            unit=data["unit"],
            basis=data["basis"],
            title=data["title"],
            origin="user" if name in user_values else "shipped",
            options=None if options is None else tuple(options),
            range=None if limits is None else (limits[0], limits[1]),
            cite_key=data.get("cite_key"),
            locus=data.get("locus"),
            reason=data.get("reason"),
            applies_when=data.get("applies_when"),
            confirm_with=data.get("confirm_with"),
        )
    text = dumps_compact(document)
    return CriteriaSet(
        set_id=set_id,
        title=document["title"],
        criteria=criteria,
        origin="user" if edited else "shipped",
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
