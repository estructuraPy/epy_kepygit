"""Tests of ``epy_kepygit._design._report`` (printable plan report)."""

from __future__ import annotations

import pytest

from epy_kepygit._design._engine import build_plan
from epy_kepygit._design._plan import ResolutionPolicy
from epy_kepygit._design._report import build_report, report_languages


def test_the_report_languages_are_the_catalog_ones():
    assert report_languages() == ["en", "es"]


def test_the_report_of_an_open_plan_counts_and_names_everything(case_pair):
    plan = build_plan(list(case_pair))
    es = build_report(plan, "es", None)
    assert es["clashes"] == [] and es["unresolved"] == 0 and es["audit"] == []
    assert es["automatic"]["total"] == len(plan.auto)
    assert es["base_version"] == plan.base_version
    assert es["labels"]["clashes"] == "Conflictos"
    assert {s["label"] for s in es["sides"]} == {"mine", "theirs"}


def test_every_resolution_has_its_wording_in_both_languages(tmp_path):
    import shutil

    from conftest import save_case

    base = save_case(
        tmp_path / "b.kepy",
        {"a": 1, "b": 1, "c": 1, "d": 1},
        author="x",
        at="2026-01-01T10:00:00+00:00",
    )
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(base, one)
    shutil.copyfile(base, two)
    save_case(
        one,
        dict.fromkeys("abcd", 2),
        author="ana",
        at="2026-01-02T10:00:00+00:00",
    )
    save_case(
        two,
        dict.fromkeys("abcd", 3),
        author="eva",
        at="2026-01-03T10:00:00+00:00",
    )
    plan = build_plan([one, two])
    plan.resolve("state:a", "mine")
    plan.resolve("state:b", "base")
    plan.resolve("state:c", "both")
    plan.resolve("state:d", "manual", manual=9)
    es = [c["resolution"] for c in build_report(plan, "es", None)["clashes"]]
    assert es == [
        "se toma el lado mine",
        "se toma la base común",
        "se conservan ambos",
        "valor manual",
    ]
    plan = build_plan([one, two])
    plan.apply_policy(ResolutionPolicy("latest wins", "latest_change"))
    en = build_report(plan, "en", [{"version": "x"}])
    assert (
        en["clashes"][0]["resolution"]
        == "taken from side theirs (latest wins)"
    )
    assert en["audit"] == [{"version": "x"}]


def test_an_unknown_language_is_refused_with_the_choices(case_pair):
    plan = build_plan(list(case_pair))
    with pytest.raises(ValueError, match="'fr'.*en, es"):
        build_report(plan, "fr", None)


def test_a_plan_without_a_common_ancestor_says_so(tmp_path):
    from conftest import save_case

    one = save_case(
        tmp_path / "o.kepy",
        {"a": 1},
        author="x",
        at="2026-01-01T10:00:00+00:00",
    )
    two = save_case(
        tmp_path / "t.kepy",
        {"a": 2},
        author="y",
        at="2026-01-02T10:00:00+00:00",
    )
    plan = build_plan([one, two], confirm_same_project=True)
    assert (
        build_report(plan, "en", None)["base_version"] == "no common ancestor"
    )
    assert (
        build_report(plan, "en", None)["identity"] == "confirmed by the user"
    )
