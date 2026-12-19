"""The one ``.epyson`` text format: emitter, reader and writer."""

from __future__ import annotations

import json
from typing import Any

import pytest

from epy_kepygit._core._epyson import dumps_epyson, read_epyson, write_epyson


def test_a_leaf_dict_stays_on_one_line_and_round_trips(tmp_path):
    payload = {
        "config_id": "x",
        "factors": {"D": 1.0, "L": 0.75},
        "nested": {"a": {"b": 1}},
    }
    assert '"factors": {"D": 1.0, "L": 0.75}' in dumps_epyson(payload)
    path = write_epyson(tmp_path / "sub" / "x.epyson", payload)
    assert read_epyson(path) == payload


@pytest.mark.parametrize("suffix", [".epyson", ".epyx"])
def test_both_suffixes_share_the_one_reader_and_writer(tmp_path, suffix):
    payload = {"project_id": "p", "rows": [{"id": "a", "v": 1}]}
    path = write_epyson(tmp_path / f"doc{suffix}", payload)
    assert path.read_text(encoding="utf-8") == dumps_epyson(payload)
    assert read_epyson(path) == payload


@pytest.mark.parametrize("name", ["doc.json", "doc"])
def test_any_other_suffix_is_refused_by_name(tmp_path, name):
    with pytest.raises(ValueError, match=name):
        write_epyson(tmp_path / name, {"a": 1})
    (tmp_path / name).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="must end in"):
        read_epyson(tmp_path / name)


def test_a_missing_file_names_itself(tmp_path):
    with pytest.raises(FileNotFoundError, match="nope.epyson"):
        read_epyson(tmp_path / "nope.epyson")


def test_a_non_object_document_is_refused_by_name(tmp_path):
    (tmp_path / "list.epyson").write_text("[1]", encoding="utf-8")
    with pytest.raises(ValueError, match="list.epyson"):
        read_epyson(tmp_path / "list.epyson")


def test_a_value_json_cannot_carry_is_refused():
    with pytest.raises(TypeError, match="not epyson-serializable"):
        dumps_epyson({"k": {"a": object(), "b": {"c": 1}}})
    with pytest.raises(TypeError, match="not epyson-serializable"):
        dumps_epyson({"k": [object(), [[1]]]})


_FIXTURES: list[tuple[str, dict[str, Any], str]] = [
    (
        "leaves",
        {
            "config_id": "fixture_one",
            "factors": {"D": 1.0, "L": 0.75, "note": None},
            "año": {"ñ": "é", "flag": True},
            "series": {"T_s": [0.1, 0.2], "label": "x", "empty": []},
        },
        "{\n"
        '  "config_id": "fixture_one",\n'
        '  "factors": {"D": 1.0, "L": 0.75, "note": null},\n'
        '  "año": {"ñ": "é", "flag": true},\n'
        '  "series": {"T_s": [0.1, 0.2], "label": "x", "empty": []}\n'
        "}\n",
    ),
    (
        "containers",
        {
            "standard_id": "fixture_two",
            "nested": {"a": {"x": 1}, "b": [1, 2]},
            "rows": [{"id": "A", "n": 1}, {"id": "B", "tags": ["p", "q"]}],
            "matrix": [[1, 2], [3, 4]],
            "deep": [[[1]]],
            "empty": {},
        },
        "{\n"
        '  "standard_id": "fixture_two",\n'
        '  "nested": {\n'
        '    "a": {"x": 1},\n'
        '    "b": [1, 2]\n'
        "  },\n"
        '  "rows": [\n'
        '    {"id": "A", "n": 1},\n'
        '    {"id": "B", "tags": ["p", "q"]}\n'
        "  ],\n"
        '  "matrix": [[1, 2], [3, 4]],\n'
        '  "deep": [\n'
        "    [[1]]\n"
        "  ],\n"
        '  "empty": {}\n'
        "}\n",
    ),
    (
        "top_level",
        {"k": 1, "v": None},
        '{\n  "k": 1,\n  "v": null\n}\n',
    ),
]


@pytest.mark.parametrize(
    ("payload", "expected"),
    [(payload, expected) for _, payload, expected in _FIXTURES],
    ids=[name for name, _, _ in _FIXTURES],
)
def test_the_shared_fixtures_emit_identically(
    payload: dict[str, Any], expected: str
) -> None:
    """Each fixture emits to the text the other two repositories pin."""
    assert dumps_epyson(payload) == expected


@pytest.mark.parametrize(
    "payload",
    [payload for _, payload, _ in _FIXTURES],
    ids=[name for name, _, _ in _FIXTURES],
)
def test_the_emission_parses_back_to_the_payload(
    payload: dict[str, Any],
) -> None:
    """Layout is the only thing the emitter decides; values survive."""
    assert json.loads(dumps_epyson(payload)) == payload


def test_an_empty_mapping_is_an_empty_object() -> None:
    """The empty document is ``{}`` and one newline, in all three."""
    assert dumps_epyson({}) == "{}\n"
