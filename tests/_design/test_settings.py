"""Tests of ``epy_kepygit._design._settings`` (catalog readers)."""

from __future__ import annotations

from epy_kepygit._design._settings import settings, sync_patterns


def test_the_settings_name_the_store_facts():
    cfg = settings()
    assert cfg["settings_id"] == "reconcile_settings"
    assert cfg["meta_keys"]["project_id"] == "project_id"
    assert cfg["canonical_schema_version"] == "2"


def test_every_pattern_cites_its_source_and_unverified_ones_are_apart():
    cfg = sync_patterns()
    assert cfg["patterns"]
    for item in cfg["patterns"]:
        assert item["source"].startswith("https://")
        assert item["verified"]
    assert {u["client"] for u in cfg["unverified"]} == {
        "OneDrive",
        "Google Drive",
    }
    assert not {p["client"] for p in cfg["patterns"]} & {
        u["client"] for u in cfg["unverified"]
    }


def test_the_field_declarations_key_has_one_declared_home():
    from epy_kepygit._design._settings import field_declarations_key
    from epy_kepygit.epy_suite_connect import (
        field_declarations_key as through_the_door,
    )

    assert field_declarations_key() == settings()["field_declarations_key"]
    assert through_the_door is field_declarations_key
