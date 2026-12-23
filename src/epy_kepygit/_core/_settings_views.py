"""The settings entries of any library, read through its one ``ConfigStore``.

Every library keeps application policy in ``_config/_settings/<name>.epyson`` and each one grew its own
``load_settings`` and ``require`` around the store. They live here once. Two views of an entry exist because two
kinds of caller exist:

* :func:`load_settings` is the POLICY: the keys a caller iterates, without the identity frame (``setting_id``,
  ``version``, ``audit_status``, ``audit_notes``, ``description``, ``references``) and without ``_`` prose.
* :func:`load_settings_record` is the whole citation-bearing RECORD, header included, refused by name when the header
  is not well formed (semver ``version``, a real ``description``, an ``audit_status`` from the suite's closed set).

:func:`require` is the one sanctioned way to reach a configured value: there is no default for an absent key.
"""

from __future__ import annotations

import re
from typing import Any, Final

from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore

SETTINGS_CATEGORY: Final[str] = "_settings"
"""The folder every library keeps its application policy in."""

FRAME_KEYS: Final[tuple[str, ...]] = (
    "setting_id",
    "version",
    "audit_status",
    "audit_notes",
    "description",
    "references",
)
"""The identity header of a settings entry: the file's frame, not its policy."""

VALID_AUDIT_STATUS: Final[frozenset[str]] = frozenset(
    {"verified", "partial", "needs_source_verification", "n_a"}
)
"""The suite's closed set of audit states."""

_SEMVER: Final = re.compile(r"^\d+\.\d+\.\d+$")
_MIN_DESCRIPTION_CHARS: Final[int] = 20


def load_settings(store: ConfigStore, name: str) -> dict[str, Any]:
    """Return the policy of one settings entry, without its identity frame.

    Args:
        store: The library's :class:`ConfigStore`.
        name: The entry id (its file stem).

    Returns:
        The effective entry (shipped plus the user's edits) minus the frame keys and every ``_`` key.

    Raises:
        ConfigEntryError: When the entry is unavailable or breaks the ``setting_id`` convention.
    """
    data = store.read_config(SETTINGS_CATEGORY, name)
    return {
        key: value
        for key, value in data.items()
        if not key.startswith("_") and key not in FRAME_KEYS
    }


def load_settings_record(store: ConfigStore, name: str) -> dict[str, Any]:
    """Return one settings entry whole, its header checked.

    Args:
        store: The library's :class:`ConfigStore`.
        name: The entry id (its file stem).

    Returns:
        The effective entry, identity header included.

    Raises:
        ConfigEntryError: When the entry is unavailable, breaks the ``setting_id`` convention, or its header is not
            well formed; only that entry is refused.
    """
    data = store.read_config(SETTINGS_CATEGORY, name)
    where = f"{store.library} {SETTINGS_CATEGORY}/{name}"
    version = data.get("version")
    if not isinstance(version, str) or not _SEMVER.match(version):
        raise ConfigEntryError(
            f"{where} declares version {version!r}; a MAJOR.MINOR.PATCH string is required."
        )
    description = data.get("description")
    if (
        not isinstance(description, str)
        or len(description.strip()) < _MIN_DESCRIPTION_CHARS
    ):
        raise ConfigEntryError(
            f"{where} needs a 'description' of at least {_MIN_DESCRIPTION_CHARS} characters saying what the "
            f"catalog is for."
        )
    status = data.get("audit_status")
    if status not in VALID_AUDIT_STATUS:
        raise ConfigEntryError(
            f"{where} declares audit_status {status!r}; allowed values are {sorted(VALID_AUDIT_STATUS)}."
        )
    return data


def require(data: dict[str, Any], *keys: str) -> Any:
    """Read a nested catalog value, or raise naming the missing key.

    ``data.get(key, <literal>)`` is banned: a magic literal standing in for an absent catalog entry is a hardcoded
    value wearing a disguise.

    Args:
        data: A catalog loaded through the store.
        *keys: One key per nesting level.

    Returns:
        The configured value.

    Raises:
        KeyError: When no key is given or any level of the path is absent.
    """
    if not keys:
        raise KeyError("require() needs at least one key")
    current: Any = data
    walked: list[str] = []
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            path = ".".join([*walked, key])
            raise KeyError(
                f"Configuration key {path!r} is not published by this catalog. "
                f"Add it to the matching _config/*.epyson -- there is no default for it."
            )
        walked.append(key)
        current = current[key]
    return current
