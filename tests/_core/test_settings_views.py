"""The settings views and ``require``, over one fake library store."""

from __future__ import annotations

import json
import pathlib

import pytest

from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._settings_views import (
    load_settings,
    load_settings_record,
    require,
)

_GOOD = {
    "setting_id": "good",
    "version": "1.2.3",
    "audit_status": "verified",
    "audit_notes": "checked",
    "description": "A description long enough to say what this is for.",
    "references": [],
    "_prose": "ignored",
    "limit": {"max": 5, "min": 1},
    "count": 3,
}


def _put(root: pathlib.Path, name: str, data: dict) -> None:
    path = root / "_settings" / f"{name}.epyson"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def store(tmp_path, monkeypatch) -> ConfigStore:
    root = tmp_path / "pkg" / "_config"
    _put(root, "good", _GOOD)
    for name, patch in {
        "badver": {"version": "1.2"},
        "nover": {"version": None},
        "short": {"description": "too short"},
        "nodesc": {"description": None},
        "badstatus": {"audit_status": "unverified"},
    }.items():
        _put(root, name, {**_GOOD, "setting_id": name, **patch})
    made = ConfigStore("epy_fake", root)
    monkeypatch.setenv(made.home_env, str(tmp_path / "home"))
    return made


def test_the_policy_drops_the_frame_and_the_prose(store) -> None:
    assert load_settings(store, "good") == {
        "limit": {"max": 5, "min": 1},
        "count": 3,
    }


def test_the_record_keeps_the_header(store) -> None:
    record = load_settings_record(store, "good")
    assert record["setting_id"] == "good"
    assert record["limit"] == {"max": 5, "min": 1}


@pytest.mark.parametrize(
    ("name", "needle"),
    [
        ("badver", "version"),
        ("nover", "version"),
        ("short", "description"),
        ("nodesc", "description"),
        ("badstatus", "audit_status"),
    ],
)
def test_a_malformed_header_is_refused_by_name(store, name, needle) -> None:
    with pytest.raises(
        ConfigEntryError, match=f"epy_fake _settings/{name}.*{needle}"
    ):
        load_settings_record(store, name)


def test_an_unknown_entry_is_refused(store) -> None:
    with pytest.raises(ConfigEntryError):
        load_settings(store, "missing")


def test_require_walks_the_path(store) -> None:
    data = load_settings(store, "good")
    assert require(data, "limit", "max") == 5
    assert require(data, "count") == 3


def test_require_names_the_missing_key(store) -> None:
    data = load_settings(store, "good")
    with pytest.raises(KeyError, match=r"limit\.absent"):
        require(data, "limit", "absent")


def test_require_refuses_to_descend_into_a_value(store) -> None:
    data = load_settings(store, "good")
    with pytest.raises(KeyError, match=r"count\.deeper"):
        require(data, "count", "deeper")


def test_require_needs_a_key(store) -> None:
    with pytest.raises(KeyError, match="at least one key"):
        require(load_settings(store, "good"))
