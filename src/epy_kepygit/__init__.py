"""Mini-git versioning and diffs over the kepy store.

Re-exports the one public API module; see :mod:`epy_kepygit._api`.
"""

from __future__ import annotations

from epy_kepygit._api import KepyGit, Version, diff_text

__all__ = ["KepyGit", "Version", "__version__", "diff_text"]
__version__ = "0.1.0"
