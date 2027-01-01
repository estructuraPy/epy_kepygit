"""Engineering criteria sets: the record, the overlay and the origin."""

from __future__ import annotations

import copy
import json

import pytest

from epy_kepygit.kepygit import (
    CRITERIA_CATEGORY,
    ConfigEntryError,
    ConfigStore,
    CriteriaError,
    validate_criteria_set,
)

CODE = {
    "value": "C",
    "unit": None,
    "title": {"es": "Exposicion", "en": "Exposure"},
    "options": ["B", "C", "D"],
    "basis": "code",
    "cite_key": "tia222h",
    "locus": {"es": "2.6.5.1", "en": "2.6.5.1"},
    "applies_when": {"structure": ["lattice", "pole"]},
}
ENGINEERING = {
    "value": 2.0,
    "unit": "mm",
    "title": {"es": "Holgura", "en": "Clearance"},
    "range": [1.0, None],
    "basis": "engineering",
    "reason": {"es": "Taller.", "en": "Shop."},
    "confirm_with": {"es": "Fabricante.", "en": "Fabricator."},
}
SET = {
    "criteria_set_id": "demo",
    "title": {"es": "Demo", "en": "Demo"},
    "criteria": {"exposure": CODE, "clearance": ENGINEERING},
}


@pytest.fixture
def store(tmp_path, monkeypatch) -> ConfigStore:
    monkeypatch.setenv("EPY_FAKE_CONFIG_HOME", str(tmp_path / "home"))
    path = tmp_path / "pkg" / "_config" / CRITERIA_CATEGORY / "demo.epyson"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(SET), encoding="utf-8")
    return ConfigStore("epy_fake", tmp_path / "pkg" / "_config")


def _bad(**changes):
    record = copy.deepcopy(CODE)
    for key, value in changes.items():
        if value is ...:
            del record[key]
        else:
            record[key] = value
    return {**SET, "criteria": {"exposure": record}}


def _set(store, key, value, set_id="demo"):
    store.set_config_value("_criteria", set_id, key, value)


def test_shipped_value_with_origin(store):
    record = store.read_criterion("demo", "exposure")
    assert (record.value, record.origin) == ("C", "shipped")
    assert record.options == ("B", "C", "D")
    assert record.range is None
    loaded = store.read_criteria_set("demo")
    assert loaded.origin == "shipped"
    assert loaded.criteria["clearance"].range == (1.0, None)
    assert len(loaded.content_hash) == 64


def test_user_value_changes_origin_and_hash(store):
    before = store.read_criteria_set("demo").content_hash
    _set(store, "criteria.exposure.value", "D")
    record = store.read_criterion("demo", "exposure")
    assert (record.value, record.origin) == ("D", "user")
    assert store.read_criterion("demo", "clearance").origin == "shipped"
    loaded = store.read_criteria_set("demo")
    assert loaded.origin == "user"
    assert loaded.content_hash != before


def test_user_value_outside_options_is_refused(store):
    with pytest.raises(CriteriaError, match="not among the options"):
        _set(store, "criteria.exposure.value", "E")
    assert store.read_criterion("demo", "exposure").value == "C"


def test_user_cannot_change_the_basis_of_a_shipped_criterion(store):
    with pytest.raises(CriteriaError, match="cannot change"):
        _set(store, "criteria.exposure.options", ["C", "E"])
    with pytest.raises(CriteriaError, match="under a new id"):
        _set(store, "title.es", "Otro")


def test_hand_written_overlay_is_validated_on_read(store):
    target = store.user_home() / "_criteria" / "demo.epyson"
    target.parent.mkdir(parents=True)
    overlay = {
        "criteria_set_id": "demo",
        "criteria": {"clearance": {"value": 0.5}},
    }
    target.write_text(json.dumps(overlay), encoding="utf-8")
    with pytest.raises(CriteriaError, match="outside the range"):
        store.read_criteria_set("demo")


def test_write_config_stores_only_the_change(store):
    document = store.read_config("_criteria", "demo")
    path = store.write_config("_criteria", "demo", document)
    assert not path.exists()
    document["criteria"]["clearance"]["value"] = 3.0
    store.write_config("_criteria", "demo", document)
    assert store.read_criterion("demo", "clearance").origin == "user"
    document["criteria"]["clearance"]["basis"] = "code"
    with pytest.raises(CriteriaError, match="cannot change"):
        store.write_config("_criteria", "demo", document)


def test_user_set_is_complete_and_wholly_user(store):
    mine = {**SET, "criteria_set_id": "mine"}
    store.write_config("_criteria", "mine", mine)
    loaded = store.read_criteria_set("mine")
    assert loaded.origin == "user"
    assert loaded.criteria["exposure"].origin == "user"
    _set(store, "criteria.exposure.value", "B", "mine")
    assert store.read_criterion("mine", "exposure").value == "B"
    assert store.criteria_sets_holding("exposure") == ["demo", "mine"]
    with pytest.raises(CriteriaError, match="not among"):
        _set(store, "criteria.exposure.value", 7, "mine")
    broken = {**mine, "criteria": {}}
    with pytest.raises(CriteriaError, match="non-empty"):
        store.write_config("_criteria", "mine", broken)


def test_missing_criterion_names_the_sets_that_hold_it(store):
    other = {
        **SET,
        "criteria_set_id": "other",
        "criteria": {"gap": ENGINEERING},
    }
    store.write_config("_criteria", "other", other)
    with pytest.raises(CriteriaError, match=r"hold it: \['other'\]"):
        store.read_criterion("demo", "gap")
    with pytest.raises(ConfigEntryError, match="not available"):
        store.read_criteria_set("absent")


def test_applies_when(store):
    record = store.read_criterion("demo", "exposure")
    assert record.unmet({"structure": "pole"}) == []
    assert "not among" in record.unmet({"structure": "bridge"})[0]
    assert "not given" in record.unmet({})[0]
    assert store.read_criterion("demo", "clearance").unmet({}) == []


def _ranged(limits, value=5):
    return _bad(options=..., range=limits, value=value)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ([], "must be a JSON object"),
        ({**SET, "extra": 1}, "unknown keys"),
        ({**SET, "title": {"es": "x"}}, "the set needs a 'title'"),
        ({**SET, "title": "x"}, "the set needs a 'title'"),
        ({**SET, "criteria": []}, "non-empty"),
        ({**SET, "criteria": {"a": 1}}, "must be an object"),
        (_bad(extra=1), "unknown keys"),
        (_bad(value=...), "missing keys"),
        (_bad(value=[1]), "'value' must be"),
        (_bad(unit=3), "'unit' must be"),
        (_bad(range=[1, 2]), "exactly one of"),
        (_bad(options=...), "exactly one of"),
        (_bad(options=[]), "non-empty list"),
        (_bad(options=[["C"]]), "must hold texts"),
        (_ranged([1]), r"\[min, max\]"),
        (_ranged([None, None]), "at least one"),
        (_ranged(["a", 1]), "at least one"),
        (_ranged([2, 1]), "reversed"),
        (_ranged([1, 2], "C"), "must be a number"),
        (_ranged([1, 2]), "outside the range"),
        (_bad(value=True, options=[1]), "not among"),
        (_bad(locus={"es": "a", "en": " "}), "'locus' needs"),
        (_bad(cite_key=""), "'cite_key' must be"),
        (_bad(basis="opinion"), "'basis' must be"),
        (_bad(locus=...), "needs 'cite_key' and 'locus'"),
        (_bad(basis="engineering"), "needs 'reason'"),
        (
            _bad(basis="engineering", reason=ENGINEERING["reason"], locus=...),
            "go together",
        ),
        (_bad(applies_when={}), "non-empty object"),
        (_bad(applies_when={"structure": []}), "needs a value or a list"),
    ],
)
def test_malformed_sets_are_refused(document, message):
    with pytest.raises(CriteriaError, match=message):
        validate_criteria_set(document, "demo")


def test_overlay_may_add_a_criterion():
    validate_criteria_set(SET, "demo", SET, {"criteria_set_id": "demo"})
    added = {"criteria": {"added": ENGINEERING}}
    validate_criteria_set(SET, "demo", SET, added)
