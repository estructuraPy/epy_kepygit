"""Tests of ``epy_kepygit._core._loader`` (the library's own store)."""

from __future__ import annotations

from epy_kepygit._core import _config_store, _loader


def test_the_store_is_built_on_the_packaged_config_folder():
    assert _loader.STORE.library == "epy_kepygit"
    assert _loader.STORE.home_env == "EPY_KEPYGIT_CONFIG_HOME"
    assert isinstance(_loader.STORE, _config_store.ConfigStore)


def test_the_two_categories_are_discovered_not_listed():
    assert _loader.config_categories() == ["_catalogs", "_settings"]
    assert _loader.list_config("_settings") == [
        "namespace_contract",
        "portable_paths",
        "reconcile_settings",
        "standard_envelope",
        "store_format",
    ]


def test_the_store_format_setting_declares_its_two_values():
    data = _loader.read_config("_settings", "store_format")
    assert data["block_separator"] == "\n\n"
    assert set(data["diff_labels"]) == {"before", "after"}
