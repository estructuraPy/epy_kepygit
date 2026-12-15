"""Mini-git versioning, diffs and version reconciliation of kepy stores.

Re-exports the one public API module; see :mod:`epy_kepygit._api`.
"""

from __future__ import annotations

from epy_kepygit import _api
from epy_kepygit._api import *  # noqa: F403

__all__ = [*_api.__all__, "__version__"]
__version__ = "0.2.0"
