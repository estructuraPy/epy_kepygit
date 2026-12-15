"""Tests of ``epy_kepygit._core._blocks`` (diff3 over blocks)."""

from __future__ import annotations

from epy_kepygit._core._blocks import (
    join_blocks,
    merge_blocks,
    merge_texts,
    splice,
)

BASE = ["a", "b", "c", "d", "e"]


def _merged(base, sides, pick=None):
    segments = merge_blocks(base, sides)
    return splice(segments, pick or (lambda seg: seg.versions["x"])), segments


def test_edits_in_different_places_merge_and_nothing_clashes():
    out, segments = _merged(
        BASE,
        {"x": ["A", "b", "c", "d", "e"], "y": ["a", "b", "c", "d", "E"]},
    )
    assert out == ["A", "b", "c", "d", "E"]
    assert not any(seg.versions for seg in segments)


def test_the_same_edit_on_both_sides_is_taken_once():
    out, segments = _merged(
        BASE, {"x": ["a", "B", "c", "d", "e"], "y": ["a", "B", "c", "d", "e"]}
    )
    assert out == ["a", "B", "c", "d", "e"]
    assert not any(seg.versions for seg in segments)


def test_overlapping_edits_clash_on_that_range_with_both_texts():
    out, segments = _merged(
        BASE,
        {"x": ["a", "X", "c", "d", "e"], "y": ["a", "Y", "Z", "d", "e"]},
        lambda seg: seg.versions["y"],
    )
    clash = [seg for seg in segments if seg.versions]
    assert len(clash) == 1
    assert (clash[0].start, clash[0].end) == (1, 3)
    assert clash[0].versions == {"x": ("X", "c"), "y": ("Y", "Z")}
    assert out == ["a", "Y", "Z", "d", "e"]


def test_an_untouched_side_never_makes_a_clash():
    _, segments = _merged(
        BASE,
        {"x": ["a", "B", "c", "d", "e"], "y": list(BASE), "z": list(BASE)},
    )
    assert not any(seg.versions for seg in segments)


def test_two_insertions_at_the_same_point_clash():
    _, segments = _merged(
        BASE,
        {
            "x": ["a", "1", "b", "c", "d", "e"],
            "y": ["a", "2", "b", "c", "d", "e"],
        },
    )
    clash = [seg for seg in segments if seg.versions]
    assert [(c.start, c.end) for c in clash] == [(1, 1)]


def test_touching_insertions_clash_and_adjacent_edits_merge():
    _, touching = _merged(
        BASE,
        {"x": ["a", "B", "c", "d", "e"], "y": ["a", "1", "b", "c", "d", "e"]},
    )
    assert any(seg.versions for seg in touching)
    out, adjacent = _merged(
        BASE, {"x": ["a", "B", "c", "d", "e"], "y": ["a", "b", "C", "d", "e"]}
    )
    assert out == ["a", "B", "C", "d", "e"]
    assert not any(seg.versions for seg in adjacent)


def test_a_deletion_against_an_edit_clashes_with_an_empty_side():
    _, segments = _merged(
        BASE, {"x": ["a", "c", "d", "e"], "y": ["a", "B", "c", "d", "e"]}
    )
    clash = [seg for seg in segments if seg.versions][0]
    assert clash.versions["x"] == () and clash.versions["y"] == ("B",)


def test_an_insertion_inside_a_larger_edit_joins_its_cluster():
    _, segments = _merged(
        BASE,
        {"x": ["a", "Q", "e"], "y": ["a", "b", "c", "1", "d", "e"]},
    )
    clash = [seg for seg in segments if seg.versions][0]
    assert (clash.start, clash.end) == (1, 4)


def test_texts_are_cut_into_blocks_and_joined_back():
    base = "one\n\ntwo\n\nthree"
    segments = merge_texts(
        base, {"x": "ONE\n\ntwo\n\nthree", "y": "one\n\ntwo\n\nTHREE"}
    )
    assert join_blocks(splice(segments, lambda s: s.blocks)) == (
        "ONE\n\ntwo\n\nTHREE"
    )


def test_no_edit_at_all_keeps_the_base_as_one_segment():
    segments = merge_blocks(BASE, {"x": list(BASE), "y": list(BASE)})
    assert len(segments) == 1 and segments[0].blocks == tuple(BASE)
