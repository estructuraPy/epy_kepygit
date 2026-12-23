"""Tests of ``epy_kepygit._design._standard_records`` (the standards wrap)."""

from __future__ import annotations

import pytest

import epy_kepygit
from epy_kepygit import epy_suite_connect
from epy_kepygit._core import _standard_chain, _standard_envelope
from epy_kepygit._design import _standard_records as _standards


@pytest.mark.parametrize("name", _standards.__all__)
def test_each_name_reaches_the_door_and_the_api_as_the_same_object(name):
    assert getattr(epy_suite_connect, name) is getattr(_standards, name)
    assert getattr(epy_kepygit, name) is getattr(_standards, name)
    assert name in epy_suite_connect.__all__
    assert name in epy_kepygit.__all__


def test_the_wrap_delegates_to_the_core_implementations():
    assert _standards.StandardChain is _standard_chain.StandardChain
    assert _standards.validate_standard is _standard_envelope.validate_standard
    assert (
        _standards.load_standard_record
        is _standard_envelope.load_standard_record
    )


def test_every_chain_error_is_a_config_entry_error():
    for name in _standards.__all__:
        if name.endswith("Error"):
            assert issubclass(
                getattr(_standards, name), epy_kepygit.ConfigEntryError
            )
