"""Orchestration of the library's editable configuration and ``.epyson`` I/O.

Pure delegation to the ``_core`` store, emitter and reader; the door and the
public API wrap these names.
"""

from __future__ import annotations

from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._criteria import (
    CRITERIA_CATEGORY,
    CriteriaError,
    CriteriaSet,
    Criterion,
    validate_criteria_set,
)
from epy_kepygit._core._epyson import dumps_epyson, read_epyson, write_epyson
from epy_kepygit._core._loader import (
    clear_config_caches,
    config_catalogue,
    config_categories,
    config_schema,
    list_config,
    read_config,
    remove_config,
    reset_config,
    set_config_value,
    user_config_home,
    write_config,
)

__all__ = [
    "ConfigEntryError",
    "ConfigStore",
    "CRITERIA_CATEGORY",
    "CriteriaError",
    "CriteriaSet",
    "Criterion",
    "validate_criteria_set",
    "clear_config_caches",
    "config_catalogue",
    "config_categories",
    "config_schema",
    "dumps_epyson",
    "list_config",
    "read_config",
    "read_epyson",
    "remove_config",
    "reset_config",
    "set_config_value",
    "user_config_home",
    "write_config",
    "write_epyson",
]
