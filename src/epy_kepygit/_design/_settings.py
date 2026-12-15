"""Cached readers of the reconciliation catalogs in ``_config``."""

from __future__ import annotations

from functools import cache
from typing import Any

from epy_kepygit._core._loader import read_catalog

__all__ = ["settings", "sync_patterns"]


@cache
def settings() -> dict[str, Any]:
    """Return the ``reconcile_settings`` catalog."""
    return read_catalog("reconcile_settings")


@cache
def sync_patterns() -> dict[str, Any]:
    """Return the ``sync_conflict_patterns`` catalog."""
    return read_catalog("sync_conflict_patterns")
