"""Cached readers of the reconciliation catalogs in ``_config``."""

from __future__ import annotations

from functools import cache
from typing import Any

from epy_kepygit._core._loader import read_config

__all__ = [
    "field_declarations_key",
    "report_text",
    "settings",
    "sync_patterns",
]


@cache
def settings() -> dict[str, Any]:
    """Return the ``reconcile_settings`` catalog."""
    return read_config("_settings", "reconcile_settings")


def field_declarations_key() -> str:
    """Return the state key under which a project keeps its field declarations.

    The key is declared once, in ``reconcile_settings``; the reconcile
    engine reads it here and every writer of the declarations (the
    ``epy_files`` door) asks for it by this name.
    """
    return str(settings()["field_declarations_key"])


@cache
def sync_patterns() -> dict[str, Any]:
    """Return the ``sync_conflict_patterns`` catalog."""
    return read_config("_catalogs", "sync_conflict_patterns")


@cache
def report_text() -> dict[str, Any]:
    """Return the ``report_text`` catalog."""
    return read_config("_catalogs", "report_text")
