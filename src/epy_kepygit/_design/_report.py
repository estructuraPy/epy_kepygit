"""A plain, printable report of a reconciliation plan (es / en)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from epy_kepygit._design._settings import report_text

if TYPE_CHECKING:
    from epy_kepygit._design._plan import Clash, ReconcilePlan

__all__ = ["build_report", "report_languages"]


def report_languages() -> list[str]:
    """Return the languages the report is written in."""
    return sorted(report_text()["languages"])


def _resolution(clash: Clash, words: dict[str, str]) -> str:
    res = clash.resolution
    if res is None:
        return words["open"]
    text = words[res.choice].format(side=res.side)
    return f"{text} ({res.policy})" if res.policy else text


def _clash(clash: Clash, text: dict[str, Any]) -> dict[str, Any]:
    return {
        "unit": clash.unit,
        "kind": clash.kind,
        "kind_text": text["kinds"][clash.kind],
        "path": clash.path,
        "table": clash.table,
        "document": clash.doc_path,
        "blocks": clash.blocks,
        "heading": clash.heading,
        "field_unit": clash.field_unit,
        "field_decimals": clash.field_decimals,
        "field_label": clash.field_label,
        "record": clash.record,
        "values": clash.values,
        "base": clash.base,
        "changed_by": [
            {"side": label, "author": info.get("author"), "at": info.get("at")}
            for label, info in clash.changed_by.items()
        ],
        "resolution": _resolution(clash, text["resolutions"]),
    }


def build_report(
    plan: ReconcilePlan,
    language: str,
    audit: Sequence[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Return the report of ``plan`` in ``language`` as plain data.

    Raises:
        ValueError: ``language`` is not one of :func:`report_languages`.
    """
    languages = report_text()["languages"]
    if language not in languages:
        raise ValueError(
            f"unknown report language {language!r}; "
            f"choose one of {', '.join(report_languages())}"
        )
    text = languages[language]
    counts = Counter(item.rule for item in plan.auto)
    return {
        "language": language,
        "title": text["title"],
        "labels": text["labels"],
        "project_id": plan.project_id,
        "identity": text["identity"][plan.identity_basis],
        "base_version": plan.base_version or text["labels"]["no_base"],
        "sides": [
            {
                "label": s.label,
                "file": s.file_name,
                "head": s.head,
                "author": s.head_author,
                "at": s.head_at,
            }
            for s in plan.sides
        ],
        "automatic": {
            "total": len(plan.auto),
            "by_kind": [
                {"kind": k, "text": text["rules"][k], "count": n}
                for k, n in sorted(counts.items())
            ],
        },
        "clashes": [_clash(c, text) for c in plan.clashes],
        "unresolved": len(plan.unresolved()),
        "audit": list(audit or []),
    }
