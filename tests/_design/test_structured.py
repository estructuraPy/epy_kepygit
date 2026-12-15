"""Tests of ``epy_kepygit._design._structured`` (merge by path)."""

from __future__ import annotations

import pickle

from epy_kepygit._core._plain import MISSING
from epy_kepygit._design._reader import Entry
from epy_kepygit._design._structured import (
    block_unit,
    escape,
    load_plain,
    merge_value,
    path_unit,
)

IDS = ["GlobalId", "id"]


def _walls():
    return [
        {
            "GlobalId": "W-1",
            "class": "IfcWall",
            "name": "North",
            "t": 0.2,
            "x": 0,
        },
        {
            "GlobalId": "W-2",
            "class": "IfcWall",
            "name": "South",
            "t": 0.3,
            "x": 5,
        },
        {"GlobalId": "B-1", "class": "IfcBeam", "section": "HEB200"},
    ]


def _merge(base, sides, ids=IDS):
    seen = []

    def resolve(leaf):
        seen.append(leaf)
        return "<open>"

    return merge_value(base, sides, ids, resolve), seen


def test_one_side_edits_inside_one_record_and_another_in_another_record():
    base = {"walls": _walls(), "meta": {"v": 1}}
    mine = {"walls": _walls(), "meta": {"v": 1}}
    mine["walls"][0]["x"] = 9  # the draftsperson moves a wall
    theirs = {"walls": _walls(), "meta": {"v": 1}}
    theirs["walls"][2]["section"] = "HEB300"  # the engineer re-sizes a beam
    merged, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert not seen
    assert merged["walls"][0]["x"] == 9
    assert merged["walls"][2]["section"] == "HEB300"
    assert merged["walls"][1] == base["walls"][1] and merged["meta"] == {
        "v": 1
    }


def test_two_fields_of_one_record_merge_and_the_same_field_clashes():
    base = {"walls": _walls()}
    mine = {"walls": _walls()}
    mine["walls"][0].update(x=9, t=0.4)
    theirs = {"walls": _walls()}
    theirs["walls"][0].update(t=0.5, name="Hall")
    merged, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert [leaf.path for leaf in seen] == [("walls", "[W-1]", "t")]
    leaf = seen[0]
    assert leaf.kind == "modified_both" and leaf.base == 0.2
    assert leaf.values == {"mine": 0.4, "theirs": 0.5}
    assert leaf.record == {
        "id_field": "GlobalId",
        "id": "W-1",
        "class": "IfcWall",
        "name": "North",
    }
    first = merged["walls"][0]
    assert (
        first["x"] == 9 and first["name"] == "Hall" and first["t"] == "<open>"
    )


def test_delete_against_modify_at_depth_and_at_record_level():
    base = {"walls": _walls()}
    mine = {"walls": _walls()}
    del mine["walls"][0]["name"]
    theirs = {"walls": _walls()}
    theirs["walls"][0]["name"] = "Hall"
    del mine["walls"][1]
    theirs["walls"][1]["t"] = 0.9
    merged, seen = _merge(base, {"mine": mine, "theirs": theirs})
    kinds = {leaf.path: leaf.kind for leaf in seen}
    assert kinds == {
        ("walls", "[W-1]", "name"): "deleted_vs_modified",
        ("walls", "[W-2]"): "deleted_vs_modified",
    }
    assert seen[1].values["mine"] is MISSING
    assert merged["walls"][1] == "<open>"
    assert merged["walls"][0]["name"] == "<open>"
    assert merged["walls"][2]["GlobalId"] == "B-1"


def test_a_deletion_on_one_side_alone_is_taken_and_additions_are_kept():
    base = {"walls": _walls()}
    mine = {"walls": _walls()[1:]}
    theirs = {"walls": [*_walls(), {"GlobalId": "W-9", "t": 1}]}
    merged, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert not seen
    assert [w["GlobalId"] for w in merged["walls"]] == ["W-2", "B-1", "W-9"]


def test_two_records_added_with_the_same_id_clash_as_added_both():
    base = {"walls": []}
    mine = {"walls": [{"GlobalId": "N", "t": 1}]}
    theirs = {"walls": [{"GlobalId": "N", "t": 2}]}
    _, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert [(leaf.path, leaf.kind) for leaf in seen] == [
        (("walls", "[N]"), "added_both")
    ]


def test_without_a_declared_id_or_with_duplicates_a_list_clashes_whole():
    base = {"walls": _walls()}
    mine = {"walls": _walls()}
    mine["walls"][0]["x"] = 1
    theirs = {"walls": _walls()}
    theirs["walls"][1]["x"] = 2
    _, seen = _merge(base, {"mine": mine, "theirs": theirs}, ids=[])
    assert [leaf.path for leaf in seen] == [("walls",)]
    dup = {"walls": [{"GlobalId": "W", "x": 1}, {"GlobalId": "W", "x": 2}]}
    one = {"walls": [{"GlobalId": "W", "x": 1}, {"GlobalId": "W", "x": 3}]}
    two = {"walls": [{"GlobalId": "W", "x": 0}, {"GlobalId": "W", "x": 2}]}
    _, seen = _merge(dup, {"mine": one, "theirs": two})
    assert [leaf.path for leaf in seen] == [("walls",)]


def test_the_first_id_field_every_list_carries_uniquely_is_used():
    base = {"items": [{"id": 1, "v": 0}, {"id": 2, "v": 0}]}
    mine = {"items": [{"id": 1, "v": 5}, {"id": 2, "v": 0}]}
    theirs = {"items": [{"id": 1, "v": 0}, {"id": 2, "v": 6}]}
    merged, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert not seen and merged["items"] == [
        {"id": 1, "v": 5},
        {"id": 2, "v": 6},
    ]
    flag = {"items": [{"id": True, "v": 0}]}
    _, seen = _merge(
        flag,
        {
            "mine": {"items": [{"id": True, "v": 1}]},
            "theirs": {"items": [{"id": True, "v": 2}]},
        },
    )
    assert [leaf.path for leaf in seen] == [("items",)]
    mixed = {"items": [5]}
    _, seen = _merge(mixed, {"mine": {"items": [6]}, "theirs": {"items": [7]}})
    assert [leaf.path for leaf in seen] == [("items",)]


def test_scalars_tuples_and_non_text_keys_are_leaves_and_the_root_can_clash():
    _, seen = _merge(1, {"mine": 2, "theirs": 3})
    assert [(leaf.path, leaf.record) for leaf in seen] == [((), None)]
    _, seen = _merge({1: "a"}, {"mine": {1: "b"}, "theirs": {1: "c"}})
    assert [leaf.path for leaf in seen] == [()]
    base = {"p": (1, 2)}
    _, seen = _merge(base, {"mine": {"p": (1, 3)}, "theirs": {"p": (1, 4)}})
    assert [leaf.path for leaf in seen] == [("p",)]
    _, seen = _merge(base, {"mine": {"p": [1]}, "theirs": {"p": (9,)}})
    assert [leaf.kind for leaf in seen] == ["modified_both"]


def test_added_both_without_a_base_value_and_identical_changes():
    base: dict[str, int] = {}
    _, seen = _merge(base, {"mine": {"k": 1}, "theirs": {"k": 2}})
    assert [(leaf.path, leaf.kind) for leaf in seen] == [
        (("k",), "added_both")
    ]
    merged, seen = _merge(
        {"k": 0}, {"mine": {"k": 1}, "theirs": {"k": 1}, "third": {"k": 0}}
    )
    assert merged == {"k": 1} and not seen


def test_a_clash_can_resolve_to_nothing_and_that_removes_the_key():
    def drop(_leaf):
        return MISSING

    merged = merge_value(
        {"a": 1, "b": 1},
        {"m": {"a": 2, "b": 1}, "t": {"a": 3, "b": 1}},
        IDS,
        drop,
    )
    assert merged == {"b": 1}


def test_paths_are_escaped_and_load_plain_reads_without_running_code():
    assert escape("a/b%") == "a%2Fb%25"
    assert (
        path_unit("model/x", ("walls", "[W/1]"))
        == "state:model%2Fx/walls/[W%2F1]"
    )
    assert block_unit("report", 2, 4) == "doc:report#2:4"
    packed = pickle.dumps({"a": 1}, protocol=4)
    assert load_plain(Entry(packed, False, "d")).value == {"a": 1}
    import gzip

    assert load_plain(Entry(gzip.compress(packed), True, "d")).value == {
        "a": 1
    }
    assert load_plain(Entry(pickle.dumps(print), False, "d")) is None


def test_a_record_list_replaced_by_something_else_is_a_leaf():
    base = {"w": [{"GlobalId": 1, "a": 0}]}
    mine = {"w": None}
    theirs = {"w": [{"GlobalId": 1, "a": 2}]}
    _, seen = _merge(base, {"mine": mine, "theirs": theirs})
    assert [(leaf.path, leaf.kind) for leaf in seen] == [
        (("w",), "modified_both")
    ]
