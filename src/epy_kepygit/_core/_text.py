"""Block cutting, content addressing and unified line diffs of a text."""

from __future__ import annotations

import hashlib
from difflib import unified_diff
from functools import cache
from typing import Any

from epy_kepygit._core._loader import read_config

__all__ = ["block_separator", "blocks", "diff_text", "sha"]


@cache
def _format() -> dict[str, Any]:
    return read_config("_settings", "store_format")


def block_separator() -> str:
    """Return the text that separates two blocks of a document."""
    return str(_format()["block_separator"])


def blocks(text: str) -> list[str]:
    """Cut ``text`` into its ordered blocks."""
    return text.split(block_separator())


def sha(text: str) -> str:
    """Return the SHA-256 hex digest of ``text``."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def diff_text(old: str, new: str, *, name: str = "document") -> str:
    """Return a unified, line-by-line diff between two texts."""
    labels = _format()["diff_labels"]
    return "\n".join(
        unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile=f"{name} ({labels['before']})",
            tofile=f"{name} ({labels['after']})",
            lineterm="",
        )
    )
