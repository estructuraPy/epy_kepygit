"""Tests of ``epy_kepygit._design._engine`` (identity, base, clashes)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from conftest import save_case
from epy_kepygit import KepyGit
from epy_kepygit._design import _engine
from epy_kepygit._design._errors import (
    DifferentProjectError,
    NoSharedIdentityError,
    NotEnoughVersionsError,
)
from epy_kepygit._design._reader import read_side

T = [f"2026-01-0{n}T10:00:00+00:00" for n in range(1, 9)]


def _diverge(tmp_path: Path, base, left, right, **opts):
    """Copy a base store twice, then edit each copy."""
    root = save_case(tmp_path / "root.kepy", base, author="alice", at=T[0])
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    save_case(one, left, author="bob", at=T[1], **opts.get("l", {}))
    save_case(two, right, author="carol", at=T[2], **opts.get("r", {}))
    return one, two


def _units(plan):
    return {c.unit: c for c in plan.clashes}


def _auto(plan):
    return {a.unit: (a.rule, a.taken_from) for a in plan.auto}


def test_one_side_and_identical_changes_are_taken_automatically(tmp_path):
    one, two = _diverge(
        tmp_path,
        {"a": 1, "b": 1, "c": 1},
        {"a": 2, "same": 5, "c": 3},
        {"b": 2, "same": 5},
    )
    plan = _engine.build_plan([one, two])
    assert plan.clashes == []
    assert _auto(plan) == {
        "state:a": ("one_side", ["mine"]),
        "state:b": ("one_side", ["theirs"]),
        "state:c": ("one_side", ["mine"]),
        "state:same": ("identical", ["mine", "theirs"]),
    }
    assert plan.base_version == "0_0_1"
    assert plan.identity_basis == "shared_history"
    assert [s.label for s in plan.sides] == ["mine", "theirs"]


def test_each_kind_of_clash_is_named_with_both_authors(tmp_path):
    one, two = _diverge(
        tmp_path,
        {"mod": 1, "gone": 1, "bin": b"0", "keep": 1},
        {"mod": 2, "gone": 2, "bin": b"1", "new": 1, "binnew": b"x"},
        {"mod": 3, "bin": b"2", "new": 2, "binnew": b"y"},
        r={"delete": ("gone",)},
    )
    clashes = _units(_engine.build_plan([one, two]))
    assert {k: c.kind for k, c in clashes.items()} == {
        "state:mod": "modified_both",
        "state:gone": "deleted_vs_modified",
        "state:bin": "binary",
        "state:new": "added_both",
        "state:binnew": "binary",
    }
    mod = clashes["state:mod"]
    assert mod.values == {"mine": "2", "theirs": "3"}
    assert mod.base == "1" and mod.has_base
    assert mod.changed_by["mine"] == {
        "author": "bob",
        "at": T[1],
        "version": "0_0_2",
    }
    assert mod.changed_by["theirs"]["author"] == "carol"
    assert clashes["state:gone"].values["theirs"] is None
    assert clashes["state:bin"].values["mine"].startswith("<binary")


def test_a_rename_against_a_modification_is_one_clash(tmp_path):
    one, two = _diverge(
        tmp_path,
        {"old": 1},
        {"old": 2},
        {"fresh": 1},
        r={"delete": ("old",)},
    )
    clash = _units(_engine.build_plan([one, two]))["state:old"]
    assert (clash.kind, clash.renamed_to) == ("renamed", "fresh")


def test_uncommitted_working_changes_are_reported_as_such(tmp_path):
    one, two = _diverge(
        tmp_path, {"a": 1}, {"a": 2}, {"a": 3}, l={"commit": False}
    )
    clash = _units(_engine.build_plan([one, two]))["state:a"]
    assert clash.changed_by["mine"]["author"].startswith("(uncommitted")
    assert clash.changed_by["mine"]["at"] is None


def test_an_unchanged_unit_that_both_deleted_needs_no_decision(tmp_path):
    one, two = _diverge(
        tmp_path,
        {"a": 1, "b": 1},
        {},
        {},
        l={"delete": ("a",)},
        r={"delete": ("a",)},
    )
    plan = _engine.build_plan([one, two])
    assert plan.clashes == []
    assert _auto(plan)["state:a"] == ("identical", ["mine", "theirs"])


def test_without_a_common_ancestor_every_difference_is_a_clash(tmp_path):
    one = save_case(
        tmp_path / "x.kepy", {"a": 1, "s": 9, "only1": 1}, author="a", at=T[0]
    )
    two = save_case(
        tmp_path / "y.kepy", {"a": 2, "s": 9, "only2": 1}, author="b", at=T[1]
    )
    plan = _engine.build_plan([one, two], confirm_same_project=True)
    assert plan.base_version is None and plan.base_fingerprint is None
    assert plan.identity_basis == "user_confirmed"
    clashes = _units(plan)
    assert {k: c.kind for k, c in clashes.items()} == {
        "state:a": "added_both",
        "state:only1": "deleted_vs_modified",
        "state:only2": "deleted_vs_modified",
    }
    assert not clashes["state:a"].has_base
    assert _auto(plan) == {"state:s": ("identical", ["mine", "theirs"])}


def test_unlinked_files_are_refused_until_the_user_confirms(tmp_path):
    one = save_case(tmp_path / "x.kepy", {"a": 1}, author="a", at=T[0])
    two = save_case(tmp_path / "y.kepy", {"a": 2}, author="b", at=T[1])
    with pytest.raises(NoSharedIdentityError, match="confirm_same_project"):
        _engine.build_plan([one, two])


def test_files_of_different_projects_are_refused_even_if_confirmed(tmp_path):
    one = save_case(
        tmp_path / "x.kepy", {"a": 1}, author="a", at=T[0], project_id="P1"
    )
    two = save_case(
        tmp_path / "y.kepy", {"a": 1}, author="a", at=T[0], project_id="P2"
    )
    with pytest.raises(DifferentProjectError, match="P1, P2"):
        _engine.build_plan([one, two], confirm_same_project=True)


def test_a_declared_identity_links_files_without_shared_history(tmp_path):
    one = save_case(
        tmp_path / "x.kepy", {"a": 1}, author="a", at=T[0], project_id="P1"
    )
    two = save_case(
        tmp_path / "y.kepy", {"a": 2}, author="b", at=T[1], project_id="P1"
    )
    plan = _engine.build_plan([one, two])
    assert (plan.identity_basis, plan.project_id) == ("project_id", "P1")


def test_an_old_file_joins_an_identified_one_through_shared_history(tmp_path):
    one, two = _diverge(tmp_path, {"a": 1}, {"a": 2}, {"a": 3})
    save_case(one, {}, author="x", at=T[3], commit=False, project_id="P1")
    plan = _engine.build_plan([one, two])
    assert (plan.identity_basis, plan.project_id) == ("shared_history", "P1")


def test_fewer_than_two_distinct_files_are_refused(tmp_path):
    one = save_case(tmp_path / "x.kepy", {"a": 1}, author="a", at=T[0])
    twin = tmp_path / "twin.kepy"
    shutil.copyfile(one, twin)
    with pytest.raises(NotEnoughVersionsError):
        _engine.build_plan([one])
    with pytest.raises(NotEnoughVersionsError):
        _engine.build_plan([one, one])
    with pytest.raises(NotEnoughVersionsError, match="byte-identical"):
        _engine.build_plan([one, twin])


def test_three_files_are_planned_together_over_their_common_base(tmp_path):
    root = save_case(
        tmp_path / "r.kepy", {"a": 1, "b": 1, "c": 1}, author="alice", at=T[0]
    )
    paths = []
    for name, edit, who, when in [
        ("u1", {"a": 2, "b": 2}, "bob", T[1]),
        ("u2", {"a": 3, "c": 2}, "carol", T[2]),
        ("u3", {"a": 3, "b": 9}, "dave", T[3]),
    ]:
        path = tmp_path / f"{name}.kepy"
        shutil.copyfile(root, path)
        save_case(path, edit, author=who, at=when)
        paths.append(path)
    plan = _engine.build_plan(paths[::-1])
    assert plan.labels() == ["side1", "side2", "side3"]
    assert [s.file_name for s in plan.sides] == [
        "u1.kepy",
        "u2.kepy",
        "u3.kepy",
    ]
    clashes = _units(plan)
    assert set(clashes) == {"state:a", "state:b"}
    assert clashes["state:a"].values["side1"] == "2"
    assert (
        clashes["state:a"].digests["side2"]
        == clashes["state:a"].digests["side3"]
    )
    assert _auto(plan) == {"state:c": ("one_side", ["side2"])}


def test_the_order_is_by_head_time_unless_mine_is_named(tmp_path):
    one, two = _diverge(tmp_path, {"a": 1}, {"a": 2}, {"a": 3})
    chrono = _engine.build_plan([two, one])
    assert [s.file_name for s in chrono.sides] == ["one.kepy", "two.kepy"]
    named = _engine.build_plan([one, two], mine=two)
    assert [s.file_name for s in named.sides] == ["two.kepy", "one.kepy"]
    assert named.sides[0].label == "mine"
    sides = [read_side(p, "x") for p in (two, one)]
    assert _engine.order_sides(sides, None)[0].path == one


def test_document_units_use_the_per_document_common_version(tmp_path):
    root = tmp_path / "r.kepy"
    with KepyGit(root) as git:
        git.commit("both", "v1", author="Tester")
        git.commit("left", "v1", author="Tester")
        git.commit("right", "v1", author="Tester")
        git.commit("same", "v1", author="Tester")
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    with KepyGit(one) as git:
        git.commit("both", "v2 one", author="Tester")
        git.commit("left", "v2", author="Tester")
        git.commit("born", "one", author="Tester")
    with KepyGit(two) as git:
        git.commit("both", "v2 two", author="Tester")
        git.commit("right", "v2", author="Tester")
        git.commit("born", "two", author="Tester")
    plan = _engine.build_plan([one, two])
    clashes = _units(plan)
    assert set(clashes) == {"doc:both#0:1", "doc:born"}
    assert clashes["doc:both#0:1"].kind == "modified_both"
    assert clashes["doc:both#0:1"].base == "v1"
    assert clashes["doc:both#0:1"].blocks == [0, 1]
    assert clashes["doc:born"].kind == "added_both"
    assert (
        clashes["doc:born"].base is None and not clashes["doc:born"].has_base
    )
    assert _auto(plan) == {
        "doc:both": ("merged", ["mine", "theirs"]),
        "doc:left": ("one_side", ["mine"]),
        "doc:right": ("one_side", ["theirs"]),
    }


def test_side_labels():
    assert _engine.side_labels(2) == ["mine", "theirs"]
    assert _engine.side_labels(3) == ["side1", "side2", "side3"]


def test_a_truncated_input_is_refused_before_any_comparison(
    tmp_path, monkeypatch
):
    from epy_kepygit._design import _integrity
    from epy_kepygit._design._errors import StoreTruncatedError

    monkeypatch.setattr(_integrity.time, "sleep", lambda _s: None)
    one, two = _diverge(tmp_path, {"a": 1}, {"a": 2}, {"a": 3})
    data = two.read_bytes()
    two.write_bytes(data[: len(data) // 2])
    with pytest.raises(StoreTruncatedError):
        _engine.build_plan([one, two])


def test_block_clashes_are_named_by_what_each_side_did_to_the_range(tmp_path):
    root = tmp_path / "r.kepy"
    with KepyGit(root) as git:
        git.commit("d", "a\n\nb\n\nc", author="Tester")
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    with KepyGit(one) as git:
        git.commit("d", "a\n\nB\n\nc\n\nx", author="Tester")
    with KepyGit(two) as git:
        git.commit("d", "a\n\nc\n\ny", author="Tester")
    plan = _engine.build_plan([one, two])
    kinds = {c.unit: c.kind for c in plan.clashes}
    assert kinds == {
        "doc:d#1:2": "deleted_vs_modified",
        "doc:d#3:3": "added_both",
    }
    assert plan.clash("doc:d#1:2").base == "b"
    assert plan.clash("doc:d#3:3").values == {"mine": "x", "theirs": "y"}


def test_a_document_clash_names_the_author_and_its_section(tmp_path):
    root = tmp_path / "r.kepy"
    text = "# Memoria\n\nintro\n\n## 3.2 Foundations\n\nbase\n\nend"
    with KepyGit(root) as git:
        git.commit("memoria", text, author="Tester")
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    with KepyGit(one) as git:
        git.commit("memoria", text.replace("base", "ana"), author="Ana")
    with KepyGit(two) as git:
        git.commit("memoria", text.replace("base", "luis"), author="Luis")
    plan = _engine.build_plan([one, two])
    clash = plan.clash("doc:memoria#3:4")
    assert clash.heading == "3.2 Foundations"
    assert clash.blocks == [3, 4]
    who = {k: v["author"] for k, v in clash.changed_by.items()}
    assert sorted(who.values()) == ["Ana", "Luis"]
    assert all(v["at"] for v in clash.changed_by.values())


def test_a_clash_above_every_heading_has_no_heading_but_has_authors(tmp_path):
    root = tmp_path / "r.kepy"
    with KepyGit(root) as git:
        git.commit("d", "a\n\nb", author="Tester")
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    for path, word in ((one, "x"), (two, "y")):
        with KepyGit(path) as git:
            git.commit("d", f"a\n\n{word}", author="Tester")
    plan = _engine.build_plan([one, two])
    clash = plan.clash("doc:d#1:2")
    assert clash.heading is None
    assert {v["author"] for v in clash.changed_by.values()} == {"Tester"}


def test_an_element_clash_carries_the_declared_unit_precision_and_label(
    tmp_path,
):
    declared = {
        "thickness": {"unit": "m", "decimals": 2, "label": "Thickness"},
        "mark": {"unit": "", "decimals": True, "label": 3},
    }
    base = {
        "element": {"thickness": 0.2, "mark": "a", "other": 1},
        "field_declarations": declared,
    }
    left = {"element": {"thickness": 0.25, "mark": "b", "other": 2}}
    right = {"element": {"thickness": 0.3, "mark": "c", "other": 3}}
    one, two = _diverge(tmp_path, base, left, right)
    plan = _engine.build_plan([one, two])
    clashes = _units(plan)
    thick = clashes["state:element/thickness"]
    assert (thick.field_unit, thick.field_decimals, thick.field_label) == (
        "m",
        2,
        "Thickness",
    )
    bad = clashes["state:element/mark"]
    assert (bad.field_unit, bad.field_decimals, bad.field_label) == (
        None,
        None,
        None,
    )
    undeclared = clashes["state:element/other"]
    assert undeclared.field_unit is None
    assert undeclared.field_decimals is None


def test_without_declarations_nothing_is_guessed(tmp_path):
    one, two = _diverge(
        tmp_path,
        {"element": {"thickness": 0.2}},
        {"element": {"thickness": 0.25}},
        {"element": {"thickness": 0.3}},
    )
    clash = _units(_engine.build_plan([one, two]))[
        "state:element/thickness"
    ]
    assert clash.field_unit is None
    assert clash.field_label is None
