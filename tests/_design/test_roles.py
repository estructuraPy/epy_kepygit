"""Tests of ``epy_kepygit._design._roles`` (project-declared settings)."""

from __future__ import annotations

import json

import pytest

from epy_kepygit._design._errors import ProjectSettingsError
from epy_kepygit._design._plan import Clash
from epy_kepygit._design._roles import (
    ProjectSettings,
    Role,
    RolePolicy,
    read_project_settings,
)

GOOD = {
    "project_settings_id": "team",
    "record_id_fields": ["GlobalId", "id"],
    "roles": {
        "architect": {
            "authors": ["ana"],
            "path_prefixes": ["state:model/walls"],
            "record_classes": ["IfcWall"],
        },
        "structural engineer": {
            "authors": ["eva"],
            "path_prefixes": ["doc:calc"],
            "record_classes": [],
        },
    },
}


def _write(tmp_path, data, name="team.epyson"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_a_project_declares_its_ids_and_roles(tmp_path):
    cfg = read_project_settings(_write(tmp_path, GOOD))
    assert cfg.record_id_fields == ("GlobalId", "id")
    assert [r.name for r in cfg.roles] == ["architect", "structural engineer"]
    assert cfg.role_of("eva") == "structural engineer"
    assert cfg.role_of("nobody") is None and cfg.role_of(None) is None


def _bad(tmp_path, data, message, name="team.epyson"):
    with pytest.raises(ProjectSettingsError, match=message):
        read_project_settings(_write(tmp_path, data, name))


def test_every_way_a_settings_file_can_be_wrong_is_named(tmp_path):
    _bad(tmp_path, [1], "JSON object")
    _bad(tmp_path, GOOD, "stem is not", name="other.epyson")
    _bad(
        tmp_path,
        {**GOOD, "extra": 1},
        "declare 'record_id_fields' and 'roles' only",
    )
    no_roles = {k: v for k, v in GOOD.items() if k != "roles"}
    _bad(tmp_path, no_roles, "declare 'record_id_fields' and 'roles' only")
    _bad(tmp_path, {**GOOD, "roles": [1]}, "'roles' must be an object")
    _bad(
        tmp_path, {**GOOD, "roles": {"r": {"authors": []}}}, "exactly authors"
    )
    _bad(tmp_path, {**GOOD, "roles": {"r": 3}}, "exactly authors")
    _bad(tmp_path, {**GOOD, "record_id_fields": "GlobalId"}, "list of text")
    bad_item = {"authors": [1], "path_prefixes": [], "record_classes": []}
    _bad(tmp_path, {**GOOD, "roles": {"r": bad_item}}, "list of text")
    twice = {"authors": ["ana"], "path_prefixes": [], "record_classes": []}
    _bad(tmp_path, {**GOOD, "roles": {"a": twice, "b": twice}}, "in two roles")
    broken = tmp_path / "team.epyson"
    broken.write_text("{nope", encoding="utf-8")
    with pytest.raises(ProjectSettingsError, match="team.epyson"):
        read_project_settings(broken)
    with pytest.raises(ProjectSettingsError, match="missing.epyson"):
        read_project_settings(tmp_path / "missing.epyson")


def _clash(unit, changed, record=None):
    return Clash(
        unit,
        "modified_both",
        {},
        {},
        None,
        None,
        {label: {"author": author} for label, author in changed.items()},
        True,
        record=record,
    )


CFG = ProjectSettings(
    ("GlobalId",),
    (
        Role(
            "architect",
            ("ana",),
            ("state:model/walls", "doc:plans/"),
            ("IfcWall",),
        ),
        Role("engineer", ("eva",), ("doc:calc",), ()),
    ),
)
POLICY = RolePolicy("owners win", CFG)
LABELS = ["mine", "theirs"]


def test_a_unit_under_a_role_prefix_goes_to_the_side_that_role_changed():
    item = _clash(
        "state:model/walls/[W-1]/t", {"mine": "ana", "theirs": "eva"}
    )
    assert POLICY.pick(item, LABELS) == "mine"
    item = _clash("state:model/walls", {"mine": "eva", "theirs": "ana"})
    assert POLICY.pick(item, LABELS) == "theirs"


def test_prefixes_respect_boundaries_and_documents_use_the_block_separator():
    ana_eva = {"mine": "ana", "theirs": "eva"}
    assert POLICY.pick(_clash("state:model/wallsX", ana_eva), LABELS) is None
    assert POLICY.pick(_clash("doc:calc#2:3", ana_eva), LABELS) == "theirs"
    assert POLICY.pick(_clash("doc:calc", ana_eva), LABELS) == "theirs"
    assert POLICY.pick(_clash("doc:calculus", ana_eva), LABELS) is None
    assert POLICY.pick(_clash("doc:plans/a1#0:1", ana_eva), LABELS) == "mine"


def test_a_record_class_owns_a_clash_wherever_the_record_lives():
    record = {
        "id_field": "GlobalId",
        "id": "W-9",
        "class": "IfcWall",
        "name": None,
    }
    item = _clash("state:other/x", {"mine": "ana", "theirs": "eva"}, record)
    assert POLICY.pick(item, LABELS) == "mine"
    other = {
        "id_field": "GlobalId",
        "id": "B",
        "class": "IfcBeam",
        "name": None,
    }
    assert (
        POLICY.pick(_clash("state:other/x", {"mine": "ana"}, other), LABELS)
        is None
    )


def test_outside_every_role_or_without_a_single_owner_the_clash_stays_open():
    assert (
        POLICY.pick(
            _clash("state:other", {"mine": "ana", "theirs": "eva"}), LABELS
        )
        is None
    )
    both_owner = _clash("state:model/walls", {"mine": "ana", "theirs": "ana"})
    assert POLICY.pick(both_owner, LABELS) is None
    stranger = _clash("state:model/walls", {"mine": "bob", "theirs": "eva"})
    assert POLICY.pick(stranger, LABELS) is None
    nobody = RolePolicy("empty", ProjectSettings((), ()))
    assert (
        nobody.pick(_clash("state:model/walls", {"mine": "ana"}), LABELS)
        is None
    )
