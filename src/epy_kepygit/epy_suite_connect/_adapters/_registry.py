"""Package metadata for the cross-suite registry."""

from __future__ import annotations

__all__ = ["get_suite_info"]


def get_suite_info() -> dict[str, str]:
    """Return package metadata for the cross-suite registry.

    Returns:
        The package name and its version.
    """
    # Resolved inside the call: ``__version__`` is bound by the package
    # facade, so reading it at module level would close an import cycle.
    from epy_kepygit import __version__  # noqa: PLC0415

    return {"pkg": "epy_kepygit", "version": __version__}
