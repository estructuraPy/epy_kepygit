"""Tests of ``epy_kepygit._core._pickles`` (non-executing inspection)."""

from __future__ import annotations

import gzip
import pickle

import pytest

from epy_kepygit._core._pickles import (
    classify,
    decode,
    logical_digest,
    summarize,
)

BIN = ["SHORT_BINBYTES", "BINBYTES", "BINBYTES8", "BYTEARRAY8"]
FRAME = ["PROTO", "FRAME", "MEMOIZE"]
CODE = ["GLOBAL", "STACK_GLOBAL", "REDUCE", "BUILD", "NEWOBJ"]


class _Thing:
    pass


def _kind(value: object) -> str:
    return classify(pickle.dumps(value, protocol=5), BIN, FRAME, CODE)


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        (b"abc", "binary"),
        (bytearray(b"abc"), "binary"),
        ({"a": [1, 2.5, None, "x"]}, "data"),
        (_Thing(), "object"),
    ],
)
def test_classify_reads_opcodes_without_executing(value, kind):
    assert _kind(value) == kind


def test_a_truncated_pickle_is_opaque():
    assert classify(b"\x80\x05\x95", BIN, FRAME, CODE) == "opaque"


def test_decode_and_digest_ignore_the_compression():
    raw = pickle.dumps({"a": 1})
    packed = gzip.compress(raw)
    assert decode(packed, True) == raw
    assert decode(raw, False) == raw
    assert logical_digest(packed, True) == logical_digest(raw, False)


def test_summaries_are_short_and_never_run_code():
    data = pickle.dumps(list(range(100)))
    text = summarize(data, "data", 20)
    assert len(text) == 20 and text.endswith("...")
    assert summarize(pickle.dumps(3), "data", 20) == "3"
    other = summarize(b"xyz", "binary", 20)
    assert other.startswith("<binary 3 bytes sha256:")
