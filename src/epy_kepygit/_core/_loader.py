"""The library's own configuration store over its ``_config`` folder.

``_config`` holds one plural folder per category (``_settings``,
``_catalogs``); the store discovers the entries by scanning, applies the
user's key-level overlay and refuses a missing or malformed entry by name.
Nothing is read at import time.
"""

from __future__ import annotations

from pathlib import Path

from epy_kepygit._core._config_store import ConfigStore

__all__ = [
    "STORE",
    "clear_config_caches",
    "config_catalogue",
    "config_categories",
    "config_schema",
    "list_config",
    "read_config",
    "remove_config",
    "reset_config",
    "set_config_value",
    "user_config_home",
    "write_config",
]

STORE = ConfigStore(
    "epy_kepygit", Path(__file__).resolve().parent.parent / "_config"
)

list_config = STORE.list_config
read_config = STORE.read_config
write_config = STORE.write_config
set_config_value = STORE.set_config_value
reset_config = STORE.reset_config
remove_config = STORE.remove_config
config_categories = STORE.categories
config_catalogue = STORE.catalogue
config_schema = STORE.config_schema
user_config_home = STORE.user_home
clear_config_caches = STORE.clear_caches
