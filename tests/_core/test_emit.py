"""Tests of ``epy_kepygit._core._emit`` (the compact-leaf text)."""

from __future__ import annotations

import datetime
import json

import pytest

from epy_kepygit._core._emit import dumps_compact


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


def test_scalars_empties_and_lists() -> None:
    assert dumps_compact({}) == "{}"
    assert dumps_compact([]) == "[]"
    assert dumps_compact(3) == "3"
    assert dumps_compact([1, [2, 3]]) == "[\n  1,\n  [2, 3]\n]"
    assert dumps_compact({"é": "ñ"}) == '{\n  "é": "ñ"\n}'


@pytest.mark.parametrize(
    ("value", "path"),
    [
        ({"model": object()}, r"model \(builtins\.object\)"),
        (
            {"a": [{"day": datetime.date(2026, 1, 2)}]},
            r"a\[0\]\.day \(datetime\.date\)",
        ),
        ({"a": {"tags": {1}}}, r"a\.tags \(builtins\.set\)"),
        (object(), r"the value \(builtins\.object\)"),
    ],
)
def test_a_value_json_cannot_carry_is_refused_by_its_key(value, path) -> None:
    with pytest.raises(TypeError, match=path):
        dumps_compact(value)


def test_keys_that_cannot_be_ordered_keep_the_json_error() -> None:
    with pytest.raises(TypeError, match="not supported between"):
        dumps_compact({1: "a", "b": 2})
