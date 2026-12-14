"""The one public API module of epy_kepygit.

Mini-git versioning and line diffs over a kepy store: :class:`KepyGit`
commits, restores and diffs documents, :class:`Version` describes one
version, and :func:`diff_text` diffs two plain texts.
"""

from __future__ import annotations

from epy_kepygit._core._text import diff_text
from epy_kepygit._design._store import KepyGit, Version

__all__ = ["KepyGit", "Version", "diff_text"]
