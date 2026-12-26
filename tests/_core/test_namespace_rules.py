"""The pure rules of the namespace contract."""

from __future__ import annotations

from epy_kepygit._core._namespace_rules import (
    check_name,
    is_namespaced,
    iter_refs,
    make_ref,
)


def test_only_a_library_prefix_with_a_name_is_namespaced():
    assert is_namespaced("epy_concrete/design")
    assert not is_namespaced("epy_draft")
    assert not is_namespaced("modelo/model")


def test_a_name_joins_its_namespace_and_references_are_found():
    assert check_name("a/b.v1", "epy_x") == "epy_x/a/b.v1"
    ref = make_ref("epy_x/a", "abc")
    assert list(iter_refs({"k": [ref, 1], "s": "t"})) == [("epy_x/a", "abc")]
