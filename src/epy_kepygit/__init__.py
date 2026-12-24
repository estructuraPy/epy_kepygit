"""Mini-git versioning, diffs and version reconciliation of kepy stores.

Re-exports the one public API module; see :mod:`epy_kepygit.kepygit`.
"""

from __future__ import annotations

from epy_kepygit import kepygit
from epy_kepygit.kepygit import *  # noqa: F403

__all__ = [*kepygit.__all__, "__version__"]
__version__ = "0.4.0"
