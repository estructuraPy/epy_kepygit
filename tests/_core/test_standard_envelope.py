"""The standard envelope validator and loader, rule by rule."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import make_method, make_source, make_standard, put_entry
from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._standard_envelope import (
    Finding,
    StandardRecordError,
    child_governor,
    load_standard_record,
    schema,
    validate_standard,
)


def _check(
    document: dict[str, Any], category: str = "_standards"
) -> list[Finding]:
    return validate_standard(
        document,
        category=category,
        stem=document[
            "standard_id" if category == "_standards" else "method_id"
        ],
    )


def _rules(document: dict[str, Any], category: str = "_standards") -> set[str]:
    return {finding.rule for finding in _check(document, category)}


def test_a_valid_standard_and_a_valid_method_pass() -> None:
    assert _check(make_standard()) == []
    assert _check(make_method(), "_methods") == []


def test_the_schema_is_data_with_a_header() -> None:
    data = schema()
    assert data["setting_id"] == "standard_envelope"
    assert set(data["categories"]) == {"_standards", "_methods"}
    assert {"SC001", "SC014"} <= set(data["rules"])


def test_a_finding_reads_with_its_rule_and_path() -> None:
    assert str(Finding("SC003", "bad", ("a", "b"))) == "SC003 a.b: bad"
    assert str(Finding("SC001", "bad")) == "SC001 <file>: bad"


# -- SC001 and the envelope (SC003) ----------------------------------------------------------------------------


def test_sc001_wrong_id_key_or_value_or_empty() -> None:
    wrong = make_standard()
    wrong["standard_id"] = "other"
    findings = validate_standard(wrong, category="_standards", stem="2099xx")
    assert [f.rule for f in findings] == ["SC001"]
    swapped = {
        "method_id": "2099xx",
        **{k: v for k, v in make_standard().items() if k != "standard_id"},
    }
    findings = validate_standard(swapped, category="_standards", stem="2099xx")
    assert any(
        f.rule == "SC001" and "method_id" in f.message for f in findings
    )
    empty = validate_standard({}, category="_standards", stem="2099xx")
    assert any(f.rule == "SC001" and "nothing" in f.message for f in empty)


def test_a_file_that_is_not_an_object_is_refused_by_the_reader(
    tmp_path: Path,
) -> None:
    path = tmp_path / "_standards" / "2099xx.epyson"
    path.parent.mkdir()
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        validate_standard(path)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("version", "1.0"),
        ("version", 1),
        ("designation", ""),
        ("description", "too short"),
        ("edition_year", "2099"),
        ("edition_year", True),
        ("country", "Atlantis"),
        ("country", None),
        ("unit_system", None),
        ("unit_system", "furlongs"),
        ("philosophy", []),
        ("philosophy", "LRFD"),
        ("philosophy", ["LRFD", ""]),
        ("philosophy", ["magic"]),
        ("audit_status", "great"),
        ("audit_notes", None),
        ("supersedes", "x"),
        ("complement_with", [1]),
        ("needs_source", {"a": ""}),
        ("needs_source", []),
    ],
)
def test_sc003_each_envelope_key_is_typed_and_in_its_vocabulary(
    key: str, bad: Any
) -> None:
    document = make_standard(**{key: bad})
    assert any(
        f.rule == "SC003" and f.path == (key,) for f in _check(document)
    )


def test_sc003_a_missing_required_key_and_an_optional_one_may_be_absent() -> (
    None
):
    document = make_standard()
    del document["country"]
    findings = _check(document)
    assert [
        (f.rule, f.path)
        for f in findings
        if f.rule == "SC003" and f.path == ("country",)
    ]
    assert not any(
        f.path == ("needs_source",) for f in _check(make_standard())
    )


def test_sc003_order_and_body_before_envelope() -> None:
    document = make_standard()
    reordered = {
        "standard_id": document["standard_id"],
        "limits": document["limits"],
        **{
            k: v
            for k, v in document.items()
            if k not in ("standard_id", "limits")
        },
    }
    assert any("come first" in f.message for f in _check(reordered))
    swapped = dict(document)
    swapped["country"], swapped["version"] = (
        swapped.pop("version"),
        swapped.pop("country"),
    )
    assert any("come first" in f.message for f in _check(swapped))


def test_sc003_a_body_key_must_be_a_block_or_null() -> None:
    document = make_standard(loose=3)
    findings = _check(document)
    assert [f.path for f in findings if f.rule == "SC003"] == [("loose",)]


def test_sc003_the_identity_stub_carries_no_data_and_may_leave_nulls() -> None:
    stub = make_standard(
        audit_status="identity_stub",
        unit_system=None,
        philosophy=[],
        needs_source={"limits": "the values were withdrawn"},
        limits=None,
    )
    assert _check(stub) == []
    with_data = make_standard(
        audit_status="identity_stub", unit_system=None, philosophy=[]
    )
    assert any(
        "carries no data blocks" in f.message for f in _check(with_data)
    )


# -- SC004 -----------------------------------------------------------------------------------------------------


def test_sc004_prohibited_keys_at_every_level_name_their_destination() -> None:
    document = make_standard(kind="standard", references={"primary": "x"})
    top = [f for f in _check(document) if f.rule == "SC004"]
    assert {f.path for f in top} == {("kind",), ("references",)}
    assert all("Remove" in f.message or "inline" in f.message for f in top)

    document = make_standard()
    document["limits"]["reference"] = "old"
    document["limits"]["source"]["filename"] = "x.pdf"
    findings = [f for f in _check(document) if f.rule == "SC004"]
    assert {f.path for f in findings} == {
        ("limits", "reference"),
        ("limits", "source", "filename"),
    }


# -- SC005 -----------------------------------------------------------------------------------------------------


def test_sc005_a_value_needs_one_governing_source() -> None:
    document = make_standard(naked={"x": 1})
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC005", ("naked", "x"))
    ]


def test_sc005_the_nearest_source_governs_and_covers_limits_it() -> None:
    document = make_standard(
        table={
            "outer": 1,
            "inner": {"deep": 2},
            "own": {"v": 3, "source": make_source()},
            "source": make_source(covers=["outer", "inner"]),
        }
    )
    assert _check(document) == []
    # a leaf outside covers has no governing source
    document = make_standard(
        table={"outer": 1, "other": 2, "source": make_source(covers=["outer"])}
    )
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC005", ("table", "other"))
    ]
    # an object outside covers cannot lean on a parent that is not its own governor
    document = make_standard(
        table={"a": {"v": 1}, "b": 1, "source": make_source(covers=["b"])}
    )
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC005", ("table", "a", "v"))
    ]


def test_sc005_covers_names_data_keys_of_its_object() -> None:
    document = make_standard(
        table={"x": 1, "source": make_source(covers=["x", "ghost", "note"])}
    )
    assert [f.path for f in _check(document)] == [
        ("table", "source", "covers")
    ] * 2
    document = make_standard(table={"x": 1, "source": make_source(covers="x")})
    assert any(
        f.path == ("table", "source", "covers") for f in _check(document)
    )


def test_sc005_the_source_has_exact_keys_and_types() -> None:
    document = make_standard(limits={"v": 1, "source": "nope"})
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC005", ("limits", "source"))
    ]
    bad = make_source(mystery=1)
    del bad["trace_en"]
    del bad["cite_key"]
    findings = _check(make_standard(limits={"v": 1, "source": bad}))
    assert {(f.rule, f.path[-1]) for f in findings} == {
        ("SC005", "mystery"),
        ("SC005", "trace_en"),
        ("SC005", "cite_key"),
    }


@pytest.mark.parametrize(
    ("change", "last"),
    [
        ({"cite_key": ""}, "cite_key"),
        ({"cite_key": 3}, "cite_key"),
        ({"cite_key": None}, "cite_key"),
        ({"cite_key": None, "pending_document": 4}, "cite_key"),
        ({"pending_document": "ACME 2020"}, "pending_document"),
        ({"section": " "}, "section"),
        ({"page": True}, "page"),
        ({"page": " "}, "page"),
        ({"page": 1.5}, "page"),
        ({"page_pdf": 0}, "page_pdf"),
        ({"page_pdf": []}, "page_pdf"),
        ({"page_pdf": [1, "a"]}, "page_pdf"),
        ({"page_pdf": True}, "page_pdf"),
    ],
)
def test_sc005_source_field_types(change: dict[str, Any], last: str) -> None:
    source = make_source(**change)
    findings = _check(make_standard(limits={"v": 1, "source": source}))
    assert [(f.rule, f.path[-1]) for f in findings] == [("SC005", last)]


def test_sc005_a_pending_document_and_printed_pages_may_be_text_or_lists() -> (
    None
):
    source = make_source(
        cite_key=None,
        pending_document="ACME 2020 printed edition",
        page="xii",
        page_pdf=[3, 4],
    )
    assert _check(make_standard(limits={"v": 1, "source": source})) == []
    source = make_source(page="9, 10", page_pdf=3)
    assert _check(make_standard(limits={"v": 1, "source": source})) == []


# -- SC006 -----------------------------------------------------------------------------------------------------


def test_sc006_null_needs_a_reason_and_a_reason_needs_a_null() -> None:
    document = make_standard()
    document["limits"]["hole"] = None
    document["limits"]["needs_source"] = {"max": "it is printed", "ghost": "x"}
    findings = [f for f in _check(document) if f.rule == "SC006"]
    assert {f.path for f in findings} == {
        ("limits", "hole"),
        ("limits", "needs_source", "max"),
        ("limits", "needs_source", "ghost"),
    }
    top = make_standard(missing=None)
    assert [(f.rule, f.path) for f in _check(top)] == [("SC006", ("missing",))]


def test_sc006_a_null_with_its_reason_is_fine_and_reasons_are_text() -> None:
    document = make_standard(
        missing=None, needs_source={"missing": "the clause is delegated"}
    )
    assert _check(document) == []
    document = make_standard()
    document["limits"]["hole"] = None
    document["limits"]["needs_source"] = {"hole": " "}
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC006", ("limits", "needs_source", "hole"))
    ]
    document["limits"]["needs_source"] = "text"
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC006", ("limits", "needs_source"))
    ]


# -- SC007 -----------------------------------------------------------------------------------------------------


def test_sc007_traces_are_present_text_and_not_generic() -> None:
    source = make_source(
        trace_es="Valor tomado de la Tabla 1: {value}",
        trace_en="Value taken from Table 1: {value}",
    )
    findings = _check(make_standard(limits={"v": 1, "source": source}))
    assert [(f.rule, f.path[-1]) for f in findings] == [
        ("SC007", "trace_es"),
        ("SC007", "trace_en"),
    ]
    source = make_source(trace_es="", trace_en=4)
    findings = _check(make_standard(limits={"v": 1, "source": source}))
    assert [f.rule for f in findings] == ["SC007", "SC007"]


# -- SC008 and SC010 -------------------------------------------------------------------------------------------


def test_sc008_complement_with_is_a_list_of_cite_keys_not_the_stem() -> None:
    assert [
        f.rule for f in _check(make_standard(complement_with=["2099xx"]))
    ] == ["SC008"]
    document = make_standard(complement_with=["2088yy", "2077zz"])
    assert _check(document) == []


def test_sc008_a_block_may_carry_its_own_list_but_nothing_deeper() -> None:
    document = make_standard()
    document["limits"]["complement_with"] = ["2088yy"]
    assert _check(document) == []
    document["limits"]["complement_with"] = [3]
    assert [f.rule for f in _check(document)] == ["SC008"]
    document["limits"]["complement_with"] = ["2099xx"]
    assert [f.rule for f in _check(document)] == ["SC008"]
    deeper = make_standard(
        table={
            "x": 1,
            "inner": {"complement_with": ["a"], "y": 2},
            "source": make_source(),
        }
    )
    assert [(f.rule, f.path) for f in _check(deeper)] == [
        ("SC008", ("table", "inner", "complement_with"))
    ]


def test_sc010_complement_with_never_names_an_edition_it_supersedes() -> None:
    document = make_standard(
        supersedes=["2088yy"], complement_with=["2088yy", "2077zz"]
    )
    assert [(f.rule, f.path) for f in _check(document)] == [
        ("SC010", ("complement_with",))
    ]


# -- SC014 and the method category -----------------------------------------------------------------------------


def test_sc014_a_method_carries_no_standard_only_keys() -> None:
    document = make_method(
        country="Costa Rica",
        philosophy=["LRFD"],
        supersedes=[],
        complement_with=[],
    )
    findings = _check(document, "_methods")
    assert {f.path for f in findings if f.rule == "SC014"} == {
        ("country",),
        ("philosophy",),
        ("supersedes",),
        ("complement_with",),
    }
    document = make_method()
    document["limits"]["complement_with"] = ["x"]
    assert [(f.rule, f.path) for f in _check(document, "_methods")] == [
        ("SC014", ("limits", "complement_with"))
    ]


def test_a_method_block_notes_must_be_text() -> None:
    document = make_method()
    document["limits"]["note"] = 3
    assert [(f.rule, f.path) for f in _check(document, "_methods")] == [
        ("SC003", ("limits", "note"))
    ]


# -- entry points ----------------------------------------------------------------------------------------------


def test_validate_standard_reads_a_path_and_takes_the_category_from_its_folder(
    tmp_path: Path,
) -> None:
    path = put_entry(tmp_path, "_standards", "2099xx", make_standard())
    assert validate_standard(path) == []
    assert validate_standard(str(path)) == []
    bad = put_entry(
        tmp_path, "_methods", "2099book", make_standard("2099book")
    )
    assert any(f.rule == "SC001" for f in validate_standard(bad))
    assert validate_standard(path, category="_standards", stem="2099xx") == []


def test_validate_standard_refuses_a_record_without_its_frame_and_an_unknown_category(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="category= and stem="):
        validate_standard(make_standard())
    with pytest.raises(ValueError, match="no envelope schema"):
        validate_standard(
            make_standard(), category="_materials", stem="2099xx"
        )


def test_child_governor_rules() -> None:
    source = make_source(covers=["a"])
    node = {"a": 1, "b": 2, "source": source}
    assert child_governor(node, "a", None) is source
    assert child_governor(node, "b", "up") is None
    assert child_governor({"a": 1}, "a", "up") == "up"
    plain = {"a": 1, "source": make_source()}
    assert child_governor(plain, "a", None) is plain["source"]
    assert child_governor({"source": 3}, "a", "up") == {}
    assert (
        child_governor({"source": make_source(covers="a")}, "a", None) is None
    )


def _store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ConfigStore:
    store = ConfigStore("epy_fake", tmp_path / "pkg" / "_config")
    monkeypatch.setenv(store.home_env, str(tmp_path / "home"))
    return store


def test_load_standard_record_returns_a_valid_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path, monkeypatch)
    put_entry(store.shipped_root, "_standards", "2099xx", make_standard())
    put_entry(store.shipped_root, "_methods", "2099book", make_method())
    assert load_standard_record(store, "2099xx")["version"] == "1.0.0"
    assert (
        load_standard_record(store, "2099book", "_methods")["method_id"]
        == "2099book"
    )


def test_load_standard_record_refuses_by_rule_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path, monkeypatch)
    put_entry(
        store.shipped_root,
        "_standards",
        "2099xx",
        make_standard(kind="x", naked={"v": 1}),
    )
    with pytest.raises(StandardRecordError) as caught:
        load_standard_record(store, "2099xx")
    message = str(caught.value)
    assert (
        "epy_fake _standards/2099xx" in message
        and "SC004" in message
        and "SC005" in message
    )
    assert {f.rule for f in caught.value.findings} == {"SC004", "SC005"}
    assert isinstance(caught.value, ConfigEntryError)
    with pytest.raises(ConfigEntryError, match="not available"):
        load_standard_record(store, "2088missing")


def test_the_overlay_is_applied_before_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path, monkeypatch)
    put_entry(store.shipped_root, "_standards", "2099xx", make_standard())
    store.set_config_value("_standards", "2099xx", "country", "Atlantis")
    with pytest.raises(StandardRecordError, match="SC003"):
        load_standard_record(store, "2099xx")
    assert (
        json.loads(
            (store.user_home() / "_standards" / "2099xx.epyson").read_text(
                encoding="utf-8"
            )
        )["country"]
        == "Atlantis"
    )
