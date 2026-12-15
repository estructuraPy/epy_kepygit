"""Tests of ``epy_kepygit._design._plan`` (clashes and resolutions)."""

from __future__ import annotations

import json

import pytest

from epy_kepygit._design._errors import (
    InvalidResolutionError,
    UnresolvedClashError,
)
from epy_kepygit._design._plan import (
    AutoTake,
    Clash,
    ReconcilePlan,
    ResolutionPolicy,
    SideInfo,
)


def _clash(unit, kind="modified_both", *, base=True, mine="1", theirs="2"):
    return Clash(
        unit,
        kind,
        {"mine": mine, "theirs": theirs},
        {"mine": mine and "d1", "theirs": theirs and "d2"},
        "0" if base else None,
        "d0" if base else None,
        {
            "mine": {"author": "eng", "at": "2026-01-02", "version": "1"},
            "theirs": {"author": "arch", "at": "2026-01-03", "version": "1"},
        },
        base,
    )


@pytest.fixture
def plan():
    sides = [
        SideInfo("mine", "a.kepy", "s1", None, "1", "eng", "2026-01-02"),
        SideInfo("theirs", "b.kepy", "s2", None, "1", "arch", "2026-01-03"),
    ]
    return ReconcilePlan(
        sides,
        "0_0_1",
        "fp",
        None,
        "shared_history",
        [
            _clash("state:model.wall"),
            _clash("state:drawing.a"),
            _clash("doc:gone", "deleted_vs_modified", theirs=None),
        ],
        [AutoTake("state:x", "one_side", ["mine"])],
    )


def test_a_side_base_both_or_manual_resolution_is_recorded(plan):
    plan.resolve("state:model.wall", "mine")
    plan.resolve("state:drawing.a", "both")
    assert plan.clash("state:model.wall").resolution.side == "mine"
    assert plan.clash("state:drawing.a").resolution.choice == "both"
    plan.resolve("state:drawing.a", "base")
    plan.resolve("state:drawing.a", "manual", manual={"k": 1})
    assert plan.clash("state:drawing.a").resolution.manual == {"k": 1}
    assert [c.unit for c in plan.unresolved()] == ["doc:gone"]


@pytest.mark.parametrize("choice", ["nope", "side"])
def test_an_unknown_choice_is_refused(plan, choice):
    with pytest.raises(InvalidResolutionError, match="unknown choice"):
        plan.resolve("state:model.wall", choice)


def test_manual_needs_a_value_and_both_needs_two_values(plan):
    with pytest.raises(InvalidResolutionError, match="needs a value"):
        plan.resolve("state:model.wall", "manual")
    with pytest.raises(InvalidResolutionError, match="two different"):
        plan.resolve("doc:gone", "both")


def test_base_needs_a_common_ancestor(plan):
    plan.clashes[0].has_base = False
    with pytest.raises(InvalidResolutionError, match="no common ancestor"):
        plan.resolve("state:model.wall", "base")


def test_an_unknown_unit_is_a_key_error(plan):
    with pytest.raises(KeyError):
        plan.clash("state:none")


def test_applying_with_open_clashes_names_them(plan):
    plan.resolve("state:model.wall", "mine")
    with pytest.raises(UnresolvedClashError) as caught:
        plan.require_resolved()
    assert caught.value.units == ["state:drawing.a", "doc:gone"]
    plan.resolve("state:drawing.a", "theirs")
    plan.resolve("doc:gone", "mine")
    plan.require_resolved()


def test_a_policy_by_path_prefix_resolves_only_what_it_matches(plan):
    policy = ResolutionPolicy("engineer owns the model", "mine", None,
                              "state:model")
    assert plan.apply_policy(policy) == 1
    done = plan.clash("state:model.wall").resolution
    assert (done.side, done.policy) == ("mine", "engineer owns the model")
    assert plan.clash("state:drawing.a").resolution is None
    assert plan.apply_policy(policy) == 0


def test_a_policy_by_author_takes_the_side_that_author_changed(plan):
    assert plan.apply_policy(ResolutionPolicy("arch", None, "arch")) == 3
    assert {c.resolution.side for c in plan.clashes} == {"theirs"}


def test_an_author_policy_without_that_author_matches_nothing(plan):
    assert plan.apply_policy(ResolutionPolicy("x", None, "nobody")) == 0
    assert plan.apply_policy(ResolutionPolicy("x", "mine", "nobody")) == 0


def test_an_author_policy_is_ambiguous_when_both_sides_share_it(plan):
    for item in plan.clashes:
        item.changed_by["theirs"]["author"] = "eng"
    assert plan.apply_policy(ResolutionPolicy("x", None, "eng")) == 0


def test_a_policy_by_kind_and_the_named_latest_change(plan):
    only = ResolutionPolicy("late", "latest_change", None, None,
                            "deleted_vs_modified")
    assert plan.apply_policy(only) == 1
    assert plan.clash("doc:gone").resolution.side == "theirs"
    assert plan.apply_policy(ResolutionPolicy("late", "latest_change")) == 2


def test_latest_change_without_timestamps_decides_nothing(plan):
    for item in plan.clashes:
        item.changed_by = {"mine": {"author": None, "at": None}}
    assert plan.apply_policy(ResolutionPolicy("late", "latest_change")) == 0


def test_a_policy_that_does_not_fit_leaves_the_clash_open(plan):
    assert plan.apply_policy(ResolutionPolicy("b", "both",
                                              unit_kind="deleted_vs_modified")) == 0
    assert plan.clash("doc:gone").resolution is None


def test_the_plan_round_trips_through_json_with_bytes(plan):
    plan.resolve("state:model.wall", "manual", manual=b"\x00\x01")
    plan.resolve("state:drawing.a", "theirs")
    again = ReconcilePlan.from_json(plan.to_json())
    assert again == plan
    assert again.clash("state:model.wall").resolution.manual == b"\x00\x01"
    assert json.loads(plan.to_json())["base_version"] == "0_0_1"
