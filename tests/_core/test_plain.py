"""Tests of ``epy_kepygit._core._plain`` (the non-executing decoder)."""

from __future__ import annotations

import pickle

import pytest

from epy_kepygit._core._plain import (
    MISSING,
    canonical,
    decode_plain,
    digest_of,
    same,
    summary_of,
)

SAMPLE = {
    "walls": [
        {"GlobalId": "W-1", "t": 0.2, "pts": (1, 2.5), "ok": True},
        {"GlobalId": "W-2", "t": 0.3, "pts": (3, 4), "ok": False},
    ],
    "note": "n" * 300,
    "blob": b"B" * 300,
    "tiny": b"b",
    "none": None,
    "big": 2**3000,
    "small": 7,
    "mid": 300,
    "wide": 70000,
    "neg": -5,
    "empty": {"a": [], "b": (), "c": {}},
    "t3": (1, "a", None),
    "t1": (1,),
    "long": list(range(3000)),
}


def test_bytes_before_protocol_three_need_code_so_they_are_opaque():
    for protocol in range(3):
        assert decode_plain(pickle.dumps(b"x", protocol=protocol)) is None
    assert decode_plain(pickle.dumps(b"x", protocol=3)) is not None


@pytest.mark.parametrize("protocol", range(6))
def test_every_protocol_is_decoded_without_pickle_loads(protocol, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("pickle.loads must never run")

    monkeypatch.setattr(pickle, "loads", boom)
    sample = (
        SAMPLE
        if protocol >= 3
        else {
            k: v
            for k, v in SAMPLE.items()
            if not k.startswith(("blob", "tiny"))
        }
    )
    payload = pickle.dumps(sample, protocol=protocol)
    got = decode_plain(payload)
    assert got is not None and got.value == sample
    assert got.protocol == protocol
    assert type(got.value["walls"][0]["ok"]) is bool
    assert pickle.dumps(got.value, protocol=protocol) == payload


def test_a_protocol_zero_bool_is_still_a_bool():
    got = decode_plain(pickle.dumps([True, False], protocol=0))
    assert got is not None and got.value == [True, False]
    assert all(type(v) is bool for v in got.value)


def test_shared_objects_stay_shared_through_the_memo():
    shared = ["x"]
    got = decode_plain(pickle.dumps({"a": shared, "b": shared}, protocol=4))
    assert got is not None and got.value["a"] is got.value["b"]


class _Code:
    def __reduce__(self):
        return (print, ("never",))


@pytest.mark.parametrize(
    "value",
    [_Code(), {"k": {1, 2}}, frozenset({1}), 1 + 2j, bytearray(b"x")],
)
def test_anything_that_needs_code_or_other_types_is_opaque(value):
    assert decode_plain(pickle.dumps(value, protocol=5)) is None


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"not a pickle",
        b"]",  # no STOP
        b".",  # STOP on an empty stack
        b"(.",  # a lone mark
        b"]]",  # two values left and no STOP
        b"]]].",  # more than one value left at STOP
        b"}Ja.",  # junk after a dict
        b"}(K\x01K\x02e.",  # APPENDS onto a dict
        b"}K\x01a.",  # APPEND onto a dict
        b"]K\x01K\x02s.",  # SETITEM onto a list
        b"](K\x01K\x02u.",  # SETITEMS onto a list
        b"}(K\x01u.",  # odd number of items
        b"}(]K\x01u.",  # unhashable key
        b"0.",  # POP is not plain data
        b"h\x05.",  # GET of nothing memoized
        b"cbuiltins\nprint\n.",  # GLOBAL
    ],
)
def test_malformed_or_code_streams_are_opaque_never_an_error(payload):
    assert decode_plain(payload) is None


def test_canonical_distinguishes_types_and_ignores_dict_order():
    assert same({"a": 1, "b": 2}, {"b": 2, "a": 1})
    assert not same(1, True)
    assert not same(1, 1.0)
    assert not same([1], (1,))
    assert not same("1", b"1")
    assert not same(None, MISSING)
    assert same(MISSING, MISSING)
    assert canonical(None) == "n" and repr(MISSING) == "MISSING"
    with pytest.raises(TypeError, match="set is not plain data"):
        canonical({1})


def test_digest_and_summary_of_a_value_and_of_nothing():
    assert digest_of(MISSING) is None and summary_of(MISSING, 10) is None
    assert digest_of({"a": 1}) == digest_of({"a": 1})
    assert digest_of({"a": 1}) != digest_of({"a": 2})
    assert summary_of([1, 2], 50) == "[1, 2]"
    assert summary_of("x" * 100, 20) == repr("x" * 100)[:17] + "..."
