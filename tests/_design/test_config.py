"""Tests of ``epy_kepygit._design._config`` (the configuration wrap)."""

from __future__ import annotations

import pytest

import epy_kepygit
from epy_kepygit import epy_suite_connect
from epy_kepygit._core import _config_store, _epyson, _loader
from epy_kepygit._design import _config

_LOADER_NAMES = (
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
)


@pytest.mark.parametrize("name", _config.__all__)
def test_each_name_reaches_the_door_and_the_api_as_the_same_object(name):
    assert getattr(epy_suite_connect, name) is getattr(_config, name)
    assert getattr(epy_kepygit, name) is getattr(_config, name)


@pytest.mark.parametrize("name", _LOADER_NAMES)
def test_the_functions_are_the_stores_own(name):
    assert getattr(_config, name) is getattr(_loader, name)


def test_the_classes_and_the_format_are_the_core_ones():
    assert _config.ConfigStore is _config_store.ConfigStore
    assert _config.ConfigEntryError is _config_store.ConfigEntryError
    assert _config.dumps_epyson is _epyson.dumps_epyson
