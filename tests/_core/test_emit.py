"""Tests of ``epy_kepygit._core._emit`` (the compact-leaf text)."""

from __future__ import annotations

import datetime
import json

from epy_kepygit._core._emit import dumps_compact, is_legacy_layout


def test_leaves_stay_on_one_line_and_the_outer_container_expands() -> None:
    value = {
        "b": {"unit": "m", "decimals": 2, "tags": ["x", "y"]},
        "a": [{"id": 1, "n": "q"}, {"id": 2, "n": "r"}],
        "c": 3,
    }
    text = dumps_compact(value)
    assert text == (
        "{\n"
        '  "a": [\n'
        '    {"id": 1, "n": "q"},\n'
        '    {"id": 2, "n": "r"}\n'
        "  ],\n"
        '  "b": {"decimals": 2, "tags": ["x", "y"], "unit": "m"},\n'
        '  "c": 3\n'
        "}"
    )
    assert json.loads(text) == value


def test_a_nested_object_expands_one_level_and_keeps_its_leaves() -> None:
    value = {"a": {"b": {"c": 1}, "d": [1]}}
    text = dumps_compact(value)
    assert text == ('{\n  "a": {\n    "b": {"c": 1},\n    "d": [1]\n  }\n}')
    assert json.loads(text) == value


def test_scalars_empties_lists_and_foreign_values() -> None:
    assert dumps_compact({}) == "{}"
    assert dumps_compact([]) == "[]"
    assert dumps_compact(3) == "3"
    assert dumps_compact([1, [2, 3]]) == "[\n  1,\n  [2, 3]\n]"
    day = datetime.date(2026, 1, 2)
    assert json.loads(dumps_compact({"d": day})) == {"d": "2026-01-02"}
    assert dumps_compact({"é": "ñ"}) == '{\n  "é": "ñ"\n}'


def test_the_earlier_layout_is_recognised_in_both_directions() -> None:
    value = {"a": {"b": 1}, "c": [1, 2]}
    legacy = json.dumps(value, sort_keys=True, indent=2)
    assert is_legacy_layout(legacy)
    assert not is_legacy_layout(dumps_compact(value))
    assert json.loads(legacy) == json.loads(dumps_compact(value))
    assert not is_legacy_layout("not json")
    assert not is_legacy_layout("{}")
