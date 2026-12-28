"""The one configuration store: discovery, the ``*_id`` convention and the user overlay."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from epy_kepygit._core import _config_store, _loader
from epy_kepygit._core._config_store import (
    ConfigEntryError,
    ConfigStore,
    id_key,
)


def _put(path: pathlib.Path, data: object) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        data if isinstance(data, str) else json.dumps(data), encoding="utf-8"
    )
    return path


@pytest.fixture
def lib(tmp_path, monkeypatch) -> ConfigStore:
    """A fake library ``epy_fake`` with three categories, one bad entry and one broken file."""
    root = tmp_path / "pkg" / "_config"
    _put(
        root / "_materials" / "steel.epyson",
        {"material_id": "steel", "fy": 250, "props": {"E": 200, "nu": 0.3}},
    )
    _put(root / "_materials" / "bad.epyson", {"config_id": "bad", "fy": 1})
    _put(root / "_materials" / "late.epyson", {"fy": 1, "material_id": "late"})
    _put(root / "_materials" / "broken.epyson", "{not json")
    _put(
        root / "_settings" / "limits.epyson",
        {
            "setting_id": "limits",
            "rows": [{"id": "a", "v": 1}, {"id": "b", "v": 2}],
        },
    )
    (root / "__pycache__").mkdir()
    store = ConfigStore("epy_fake", root)
    monkeypatch.setenv(store.home_env, str(tmp_path / "home"))
    return store


def test_the_id_key_is_the_singular_of_the_folder():
    assert id_key("_materials") == "material_id"
    assert id_key("_settings") == "setting_id"
    assert id_key("_libraries") == "library_id"
    assert id_key("_media") == "medium_id"
    assert id_key("_alignment") == "alignment_id"


def test_discovery_is_a_folder_scan_and_one_bad_file_breaks_no_listing(lib):
    assert lib.home_env == "EPY_FAKE_CONFIG_HOME"
    assert lib.categories() == ["_materials", "_settings"]
    assert lib.list_config("_materials") == ["bad", "broken", "late", "steel"]
    assert lib.list_config("_nothing") == []
    assert lib.catalogue() == {
        "_materials": ["bad", "broken", "late", "steel"],
        "_settings": ["limits"],
    }
    assert lib.read_config("_materials", "steel")["fy"] == 250


def test_a_convention_breach_or_a_broken_file_makes_only_that_entry_unavailable(
    lib,
):
    with pytest.raises(
        ConfigEntryError,
        match=r"_materials/bad.epyson must start with material_id='bad'; found config_id='bad'",
    ):
        lib.read_config("_materials", "bad")
    with pytest.raises(ConfigEntryError, match="found fy=1"):
        lib.read_config("_materials", "late")
    with pytest.raises(ConfigEntryError, match="not valid JSON"):
        lib.read_config("_materials", "broken")
    with pytest.raises(
        ConfigEntryError,
        match=r"_materials/ghost is not available. Available in '_materials': \['bad'",
    ):
        lib.read_config("_materials", "ghost")
    assert lib.read_config("_settings", "limits")["rows"][0] == {
        "id": "a",
        "v": 1,
    }


def test_an_edit_is_a_key_level_overlay_and_the_package_is_never_written(lib):
    shipped = (lib.shipped_root / "_materials" / "steel.epyson").read_bytes()
    written = lib.set_config_value("_materials", "steel", "props.E", 210)
    assert written == lib.user_home() / "_materials" / "steel.epyson"
    assert lib.read_config("_materials", "steel")["props"] == {
        "E": 210,
        "nu": 0.3,
    }
    assert (
        lib.shipped_root / "_materials" / "steel.epyson"
    ).read_bytes() == shipped
    assert (
        lib.set_config_value("_materials", "steel", ("note",), "x") == written
    )
    assert lib.reset_config("_materials", "steel", "props.E") is True
    assert lib.read_config("_materials", "steel")["props"]["E"] == 200
    assert lib.reset_config("_materials", "steel", "props.E") is False
    assert lib.reset_config("_materials", "steel", "note.below") is False
    assert lib.reset_config("_materials", "steel", "note") is True
    assert not written.exists(), "an overlay the reset emptied is removed"
    assert lib.reset_config("_materials", "steel") is False
    lib.set_config_value("_materials", "steel", "fy", 300)
    assert (
        lib.reset_config("_materials", "steel") is True
        and lib.read_config("_materials", "steel")["fy"] == 250
    )


def test_write_config_stores_only_the_difference_and_rows_merge_by_id(lib):
    doc = lib.read_config("_settings", "limits")
    doc["rows"] = [{"id": "b", "v": 20}, {"id": "c", "v": 3}]
    path = lib.write_config("_settings", "limits", doc)
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored == {
        "setting_id": "limits",
        "rows": [
            {"id": "b", "v": 20},
            {"id": "c", "v": 3},
            {"id": "a", "_removed": True},
        ],
    }
    assert lib.read_config("_settings", "limits")["rows"] == [
        {"id": "b", "v": 20},
        {"id": "c", "v": 3},
    ]
    assert not lib.write_config(
        "_settings",
        "limits",
        lib.read_config("_settings", "limits")
        | {"rows": [{"id": "a", "v": 1}, {"id": "b", "v": 2}]},
    ).exists()
    steel = lib.read_config("_materials", "steel")
    steel["props"] = {"E": 200, "nu": 0.25}
    assert json.loads(
        lib.write_config("_materials", "steel", steel).read_text(
            encoding="utf-8"
        )
    ) == {"material_id": "steel", "props": {"nu": 0.25}}
    with pytest.raises(
        ValueError,
        match=r"keys \['fy'\] of the shipped entry cannot be dropped",
    ):
        lib.write_config(
            "_materials",
            "steel",
            {"material_id": "steel", "props": {"E": 200, "nu": 0.3}},
        )
    with pytest.raises(
        ConfigEntryError, match="must start with material_id='steel'"
    ):
        lib.write_config("_materials", "steel", {"fy": 1})
    with pytest.raises(ConfigEntryError, match="must hold a JSON object"):
        lib.write_config("_materials", "steel", [1])  # pyright: ignore[reportArgumentType]  # a list is the refused input under test


def test_an_added_entry_is_listed_edited_in_place_and_removed_whole(lib):
    path = lib.write_config(
        "_materials", "alloy", {"material_id": "alloy", "fy": 400}
    )
    assert path == lib.user_home() / "_materials" / "alloy.epyson"
    assert (
        "alloy" in lib.list_config("_materials")
        and lib.config_path("_materials", "alloy") == path
    )
    lib.set_config_value("_materials", "alloy", "fy", 410)
    assert lib.read_config("_materials", "alloy") == {
        "material_id": "alloy",
        "fy": 410,
    }
    with pytest.raises(
        ConfigEntryError, match="remove_config retires a user entry"
    ):
        lib.reset_config("_materials", "alloy")
    assert (
        lib.remove_config("_materials", "alloy") == path and not path.exists()
    )
    assert "alloy" not in lib.list_config("_materials")
    _put(lib.user_home() / "_vendors" / "acme.epyson", {"vendor_id": "acme"})
    assert lib.read_config("_vendors", "acme") == {"vendor_id": "acme"}


def test_a_folder_the_library_does_not_ship_is_never_listed(lib):
    stray = lib.user_home() / "_kept_aside" / "copy.epyson"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("not even JSON", encoding="utf-8")

    assert "_kept_aside" not in lib.categories()
    assert "_kept_aside" not in lib.catalogue()


def test_a_removed_shipped_entry_is_hidden_everywhere_until_written_again(lib):
    shipped = lib.shipped_root / "_materials" / "steel.epyson"
    lib.set_config_value("_materials", "steel", "fy", 1)
    tomb = lib.remove_config("_materials", "steel")
    assert tomb == lib.user_home() / "_materials" / "steel.removed"
    assert not (lib.user_home() / "_materials" / "steel.epyson").exists()
    assert "steel" not in lib.list_config("_materials")
    assert shipped not in lib.glob(shipped.parent, "*.epyson")
    assert not lib.file(shipped).is_file()
    with pytest.raises(ConfigEntryError, match="not available"):
        lib.read_config("_materials", "steel")
    with pytest.raises(ConfigEntryError, match="not available"):
        lib.set_config_value("_materials", "steel", "fy", 2)
    lib.write_config(
        "_materials",
        "steel",
        {"material_id": "steel", "fy": 250, "props": {"E": 200, "nu": 0.3}},
    )
    assert (
        not tomb.exists()
        and lib.read_config("_materials", "steel")["fy"] == 250
    )


def test_paths_outside_the_shipped_configuration_are_read_as_they_are(
    lib, tmp_path
):
    outside = _put(tmp_path / "elsewhere" / "doc.epyson", {"a": 1})
    assert lib.read_file(outside) == {"a": 1}
    assert lib.file(outside) == outside
    assert lib.glob(outside.parent, "*.epyson") == [outside]
    missing = lib.shipped_root / "_materials" / "ghost.epyson"
    assert lib.file(missing) == missing
    assert lib.glob(lib.shipped_root / "_none", "*.epyson") == []
    added = _put(
        lib.user_home() / "_materials" / "extra.epyson",
        {"material_id": "extra"},
    )
    assert lib.file(lib.shipped_root / "_materials" / "extra.epyson") == added
    assert added in lib.glob(lib.shipped_root / "_materials", "*.epyson")
    _put(lib.user_home() / "_materials" / "steel.epyson", "[1]")
    with pytest.raises(ValueError, match="must be a JSON object"):
        lib.read_file(lib.shipped_root / "_materials" / "steel.epyson")
    assert lib.read_file(
        _put(lib.shipped_root / "_materials" / "listing.epyson", "[2]")
    ) == [2]


def test_key_paths_and_identity_keys_are_refused_by_name(lib):
    with pytest.raises(ValueError, match="identity key"):
        lib.set_config_value("_materials", "steel", "material_id", "other")
    with pytest.raises(ValueError, match="non-empty parts"):
        lib.set_config_value("_materials", "steel", "a..b", 1)
    lib.set_config_value("_materials", "steel", "fy.inner", 1)
    assert lib.read_config("_materials", "steel")["fy"] == {"inner": 1}


def test_the_schema_is_read_from_a_shipped_entry(lib):
    assert lib.config_schema("_settings") == {
        "setting_id": "str",
        "rows": "list",
    }
    _put(lib.shipped_root / "_empty" / "0_list.epyson", "[1]")
    with pytest.raises(ConfigEntryError, match="no shipped entry"):
        lib.config_schema("_empty")


def test_the_platform_home_is_used_when_no_override_is_set(
    lib, monkeypatch, tmp_path
):
    monkeypatch.delenv(lib.home_env)
    monkeypatch.setattr(_config_store.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert lib.user_home() == tmp_path / "epy_fake"
    monkeypatch.delenv("APPDATA")
    assert (
        lib.user_home()
        == pathlib.Path.home() / "AppData" / "Roaming" / "epy_fake"
    )
    monkeypatch.setattr(_config_store.sys, "platform", "darwin")
    assert (
        lib.user_home()
        == pathlib.Path.home() / "Library" / "Preferences" / "epy_fake"
    )
    monkeypatch.setattr(_config_store.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert lib.user_home() == tmp_path / "epy_fake"


@pytest.fixture
def home(tmp_path, monkeypatch) -> pathlib.Path:
    monkeypatch.setenv(_loader.STORE.home_env, str(tmp_path))
    yield tmp_path
    _loader.clear_config_caches()


def test_the_library_imports_with_every_shipped_entry_removed(home):
    """Removing any ``.epyson`` never collapses the import: only the call that needs it fails."""
    for category, ids in _loader.config_catalogue().items():
        for config_id in ids:
            _loader.remove_config(category, config_id)
    assert not any(_loader.config_catalogue().values())
    code = (
        "import epy_kepygit, epy_kepygit.epy_suite_connect; print('imported')"
    )
    run = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code],
        env=os.environ | {_loader.STORE.home_env: str(home)},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-3000:]
    assert run.stdout.strip().endswith("imported")


def test_one_removed_entry_breaks_only_itself(home):
    from epy_kepygit._core import _text

    _loader.remove_config("_catalogs", "report_text")
    with pytest.raises(ConfigEntryError, match="report_text"):
        _loader.read_config("_catalogs", "report_text")
    assert _loader.read_config("_settings", "store_format")
    assert _text.block_separator()


def test_an_added_entry_is_listed_and_loads(home):
    _loader.write_config(
        "_settings", "extra", {"setting_id": "extra", "value": 1}
    )
    assert "extra" in _loader.list_config("_settings")
    assert _loader.read_config("_settings", "extra")["value"] == 1


@pytest.mark.parametrize(
    ("category", "config_id"),
    [
        (category, config_id)
        for category, ids in _loader.config_catalogue().items()
        for config_id in ids
    ],
)
def test_every_shipped_entry_keeps_the_id_convention(
    home, category, config_id
):
    key = _config_store.id_key(category)
    assert _loader.read_config(category, config_id)[key] == config_id


def _overlay(lib, category, config_id, data):
    return _put(lib.user_home() / category / f"{config_id}.epyson", data)


def test_an_empty_overlay_table_keeps_the_shipped_rows(lib):
    _overlay(lib, "_settings", "limits", {"setting_id": "limits", "rows": []})
    assert lib.read_config("_settings", "limits")["rows"] == [
        {"id": "a", "v": 1},
        {"id": "b", "v": 2},
    ]


def test_overlay_rows_merge_by_id_and_a_tombstone_deletes_one_row(lib):
    _overlay(
        lib,
        "_settings",
        "limits",
        {
            "setting_id": "limits",
            "rows": [
                {"id": "b", "v": 20},
                {"id": "c", "v": 3},
                {"id": "a", "_removed": True},
            ],
        },
    )
    rows = lib.read_config("_settings", "limits")["rows"]
    assert rows == [{"id": "b", "v": 20}, {"id": "c", "v": 3}]


def test_a_removed_row_never_surfaces_even_when_nothing_matches(lib):
    _overlay(
        lib,
        "_settings",
        "limits",
        {
            "setting_id": "limits",
            "rows": [{"id": "zz", "_removed": True}],
            "extra": {
                "rows": [{"id": "n", "v": 1}, {"id": "m", "_removed": True}]
            },
        },
    )
    doc = lib.read_config("_settings", "limits")
    assert doc["rows"] == [{"id": "a", "v": 1}, {"id": "b", "v": 2}]
    assert doc["extra"] == {"rows": [{"id": "n", "v": 1}]}
    assert "_removed" not in json.dumps(doc)


def test_a_tombstone_over_a_missing_or_empty_table_leaves_no_row(lib):
    _put(
        lib.shipped_root / "_settings" / "bare.epyson",
        {"setting_id": "bare", "rows": []},
    )
    _overlay(
        lib,
        "_settings",
        "bare",
        {"setting_id": "bare", "rows": [{"id": "x", "_removed": True}]},
    )
    assert lib.read_config("_settings", "bare")["rows"] == []


def test_the_overlay_merges_key_by_key_and_never_replaces_the_object(lib):
    _overlay(
        lib,
        "_materials",
        "steel",
        {"material_id": "steel", "props": {"nu": 0.25}},
    )
    assert lib.read_config("_materials", "steel")["props"] == {
        "E": 200,
        "nu": 0.25,
    }
    assert lib.read_config("_materials", "steel")["fy"] == 250


def test_writing_an_empty_table_removes_every_shipped_row_by_tombstones(lib):
    doc = lib.read_config("_settings", "limits")
    doc["rows"] = []
    path = lib.write_config("_settings", "limits", doc)
    assert json.loads(path.read_text(encoding="utf-8"))["rows"] == [
        {"id": "a", "_removed": True},
        {"id": "b", "_removed": True},
    ]
    assert lib.read_config("_settings", "limits")["rows"] == []


def test_the_home_variable_is_the_user_root_itself(lib, tmp_path):
    root = tmp_path / "home"
    assert lib.user_home() == root
    assert lib.user_home().name != lib.library
    written = lib.set_config_value("_materials", "steel", "fy", 1)
    assert written == root / "_materials" / "steel.epyson"
    assert not (root / lib.library).exists()


def test_an_empty_home_variable_falls_back_to_the_platform_root(
    lib, monkeypatch, tmp_path
):
    monkeypatch.setenv(lib.home_env, "")
    monkeypatch.setattr(_config_store.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert lib.user_home() == tmp_path / lib.library


def test_scalar_lists_in_an_overlay_are_kept_as_they_are(lib):
    _overlay(
        lib,
        "_settings",
        "limits",
        {"setting_id": "limits", "tags": ["x", "y"]},
    )
    assert lib.read_config("_settings", "limits")["tags"] == ["x", "y"]


def test_an_existing_shipped_file_is_returned_by_file(lib):
    shipped = lib.shipped_root / "_materials" / "steel.epyson"
    assert lib.file(shipped) == shipped


def test_the_schema_skips_a_user_entry_listed_before_a_shipped_one(lib):
    _put(
        lib.user_home() / "_settings" / "aaa.epyson",
        {"setting_id": "aaa", "z": 1},
    )
    assert lib.config_schema("_settings") == {
        "setting_id": "str",
        "rows": "list",
    }


def test_nested_edits_reuse_an_existing_object_and_prune_only_what_empties(
    lib,
):
    lib.set_config_value("_materials", "steel", "props.E", 210)
    lib.set_config_value("_materials", "steel", "props.nu", 0.25)
    assert lib.reset_config("_materials", "steel", "props.zz") is False
    assert lib.reset_config("_materials", "steel", "props.E") is True
    assert lib.read_config("_materials", "steel")["props"] == {
        "E": 200,
        "nu": 0.25,
    }


def test_a_library_that_ships_no_config_folder_lists_nothing(tmp_path):
    assert ConfigStore("epy_bare", tmp_path / "absent").categories() == []
