"""Tests of ``epy_kepygit._design._errors`` (named refusals)."""

from __future__ import annotations

import pytest

from epy_kepygit import kepygit
from epy_kepygit._design import _errors


def test_every_refusal_is_a_reconcile_error():
    for name in _errors.__all__:
        assert issubclass(getattr(_errors, name), _errors.KepyReconcileError)


@pytest.mark.parametrize(
    "name", ["StoreBusyError", "StoreTruncatedError", "StoreCorruptError"]
)
def test_unsafe_states_share_one_parent(name):
    assert issubclass(getattr(_errors, name), _errors.UnsafeStoreError)
    assert getattr(kepygit, name) is getattr(_errors, name)


def test_unresolved_lists_its_units():
    error = _errors.UnresolvedClashError(["a", "b"])
    assert error.units == ["a", "b"]
    assert "2 unresolved" in str(error)
