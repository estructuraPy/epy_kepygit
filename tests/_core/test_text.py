"""Tests of ``epy_kepygit._core._text`` (blocks, digests and line diffs)."""

from __future__ import annotations

import hashlib

import pytest

from epy_kepygit._core import _text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A\n\nB\n\nC", ["A", "B", "C"]),
        ("A\nB", ["A\nB"]),
        ("", [""]),
        ("A\n\n\n\nB", ["A", "", "B"]),
    ],
)
def test_blocks_cut_at_every_blank_line(text, expected):
    assert _text.blocks(text) == expected


def test_the_separator_comes_from_the_catalog():
    assert _text.block_separator() == "\n\n"


@pytest.mark.parametrize("text", ["", "a", "áéí", "A\n\nB"])
def test_sha_is_the_sha256_hex_of_the_utf8_text(text):
    assert _text.sha(text) == hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize(
    ("old", "new", "name", "expected"),
    [
        (
            "a",
            "b",
            "doc",
            ["--- doc (before)", "+++ doc (after)", "@@ -1 +1 @@", "-a", "+b"],
        ),
        ("a", "b", "x/y", ["--- x/y (before)", "+++ x/y (after)"]),
        ("", "a", "doc", ["--- doc (before)", "+++ doc (after)", "+a"]),
        ("a", "", "doc", ["-a"]),
    ],
)
def test_diff_text_labels_and_lines(old, new, name, expected):
    lines = _text.diff_text(old, new, name=name).splitlines()
    for line in expected:
        assert line in lines


def test_diff_text_default_name_and_identical_texts():
    assert "document (before)" in _text.diff_text("a", "b")
    assert _text.diff_text("same", "same") == ""
