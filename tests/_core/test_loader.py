"""Tests of ``epy_kepygit._core._loader`` (the ``.epyson`` reader)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from epy_kepygit._core import _loader

_SHIPPED = sorted(p.stem for p in _loader._CONFIG_DIR.glob("*.epyson"))


@pytest.mark.parametrize("catalog_id", _SHIPPED)
def test_every_shipped_catalog_loads_under_its_own_id(catalog_id):
    data = _loader.read_catalog(catalog_id)
    assert catalog_id in {
        v for k, v in data.items() if k.endswith("_id")
    }


def test_the_store_format_catalog_declares_its_two_settings():
    data = _loader.read_catalog("store_format")
    assert data["block_separator"] == "\n\n"
    assert set(data["diff_labels"]) == {"before", "after"}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[1, 2]", "top level must be a JSON object"),
        ('{"settings_id": "other"}', "not a declared"),
        ("{}", "not a declared"),
        ('{"settings_id": 3}', "not a declared"),
    ],
)
def test_a_malformed_catalog_is_refused_by_name(
    tmp_path: Path, monkeypatch, body, message
):
    (tmp_path / "bad.epyson").write_text(body, encoding="utf-8")
    monkeypatch.setattr(_loader, "_CONFIG_DIR", tmp_path)
    with pytest.raises(ValueError, match=message):
        _loader.read_catalog("bad")


def test_an_absent_catalog_raises_file_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(_loader, "_CONFIG_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        _loader.read_catalog("missing")


def test_a_valid_catalog_is_returned_whole(tmp_path, monkeypatch):
    payload = {"thing_id": "good", "value": 1}
    (tmp_path / "good.epyson").write_text(json.dumps(payload))
    monkeypatch.setattr(_loader, "_CONFIG_DIR", tmp_path)
    assert _loader.read_catalog("good") == payload
