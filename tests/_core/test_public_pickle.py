"""Tests of ``epy_kepygit._core._public_pickle``.

A kepy value is saved under public paths and read under current paths
only.
"""

from __future__ import annotations

import importlib
import json
import pickle
from pathlib import Path

import pytest

from epy_kepygit import epy_suite_connect
from epy_kepygit._core._public_pickle import (
    kepy_pickle_dumps,
    kepy_pickle_loads,
)

THING = "class Thing:\n    pass\n"


def _package(root: Path, name: str, files: dict[str, str]) -> None:
    """Write the package ``name`` under ``root`` (module -> source)."""
    (root / name).mkdir()
    for module, source in {"__init__": "", **files}.items():
        path = root / name / f"{module}.py"
        path.write_text(source, encoding="utf-8")


@pytest.fixture
def libs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder on ``sys.path`` for the fake libraries a test writes."""
    monkeypatch.syspath_prepend(str(tmp_path))
    return tmp_path


def test_the_door_carries_both_functions_as_the_same_objects() -> None:
    assert epy_suite_connect.kepy_pickle_dumps is kepy_pickle_dumps
    assert epy_suite_connect.kepy_pickle_loads is kepy_pickle_loads


def test_a_class_published_on_the_door_is_recorded_there(
    libs: Path,
) -> None:
    door = "from epy_fakedoor._core import Thing\n"
    _package(
        libs, "epy_fakedoor", {"_core": THING, "epy_suite_connect": door}
    )
    thing = importlib.import_module("epy_fakedoor._core").Thing
    blob = kepy_pickle_dumps({"value": thing()})
    assert b"epy_fakedoor.epy_suite_connect" in blob
    assert b"epy_fakedoor._core" not in blob
    assert type(kepy_pickle_loads(blob)["value"]) is thing


def test_a_library_with_no_door_publishes_through_its_root(
    libs: Path,
) -> None:
    root = "from epy_fakeroot._impl import Thing\n"
    _package(libs, "epy_fakeroot", {"__init__": root, "_impl": THING})
    thing = importlib.import_module("epy_fakeroot").Thing
    blob = kepy_pickle_dumps(thing())
    assert b"epy_fakeroot._impl" not in blob
    assert type(kepy_pickle_loads(blob)) is thing


def test_a_door_failing_on_its_own_dependency_is_not_a_missing_door(
    libs: Path,
) -> None:
    door = "import no_such_dependency_zz\n"
    _package(
        libs, "epy_fakebroken", {"_core": THING, "epy_suite_connect": door}
    )
    thing = importlib.import_module("epy_fakebroken._core").Thing
    with pytest.raises(ModuleNotFoundError) as caught:
        kepy_pickle_dumps(thing())
    assert caught.value.name == "no_such_dependency_zz"


def test_a_private_class_no_public_module_publishes_is_refused(
    libs: Path,
) -> None:
    _package(libs, "epy_fakehidden", {"_hidden": THING})
    hidden = importlib.import_module("epy_fakehidden._hidden").Thing
    match = r"epy_fakehidden\._hidden\.Thing lives in a private module"
    with pytest.raises(pickle.PicklingError, match=match):
        kepy_pickle_dumps(hidden())


def test_a_class_of_a_public_module_keeps_its_own_path(
    libs: Path,
) -> None:
    _package(libs, "epy_fakepublic", {"__init__": THING})
    shown = importlib.import_module("epy_fakepublic").Thing
    blob = kepy_pickle_dumps(shown())
    assert b"epy_fakepublic" in blob
    assert type(kepy_pickle_loads(blob)) is shown


def test_a_module_object_is_recorded_by_its_name() -> None:
    blob = kepy_pickle_dumps({"module": json})
    assert kepy_pickle_loads(blob)["module"] is json


def test_the_protocol_is_the_one_asked_for() -> None:
    assert kepy_pickle_dumps({"a": 1}, protocol=2)[:2] == b"\x80\x02"
    highest = bytes([0x80, pickle.HIGHEST_PROTOCOL])
    assert kepy_pickle_dumps({"a": 1})[:2] == highest


def test_a_module_path_the_code_does_not_have_is_refused_by_name() -> None:
    match = r"'X' in module 'epy_kepygit\._no_such_module', which does not"
    with pytest.raises(ModuleNotFoundError, match=match) as caught:
        kepy_pickle_loads(b"cepy_kepygit._no_such_module\nX\n.")
    assert caught.value.name == "epy_kepygit._no_such_module"


def test_a_dependency_missing_inside_a_live_module_propagates(
    libs: Path,
) -> None:
    source = "import no_such_dependency_zz\n"
    _package(libs, "fakelib_dep", {"__init__": source})
    with pytest.raises(ModuleNotFoundError) as caught:
        kepy_pickle_loads(b"cfakelib_dep\nX\n.")
    assert caught.value.name == "no_such_dependency_zz"


def test_an_unnamed_module_error_propagates_unchanged(libs: Path) -> None:
    source = "raise ModuleNotFoundError('boom')\n"
    _package(libs, "fakelib_unnamed", {"__init__": source})
    with pytest.raises(ModuleNotFoundError, match="^boom$"):
        kepy_pickle_loads(b"cfakelib_unnamed\nX\n.")
