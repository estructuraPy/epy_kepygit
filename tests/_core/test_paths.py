"""A project never stores an absolute local path."""

from __future__ import annotations

import pytest

from epy_kepygit import (
    AbsolutePathError,
    portable_path,
    resolve_portable_path,
)
from epy_kepygit._core._paths import absolute_paths, refuse_absolute


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\someone\\case.kepy",
        "see D:/workspace/temp/x",
        "C:\\",
        "\\\\server\\share\\f",
        "/home/someone/f",
        "file:///C:/x",
        "see \\\\srv\\share\\x.pdf",
        "//server/share/x.pdf",
        "/srv/data/x.ifc",
        "/data/x",
        "~/x.ifc",
        "/etc/app/x.cfg",
        "see /usr/share/x",
        "/d/workspace/temp/x",
        "/projects/house/x.ifc",
        "\\Users\\someone\\x.ifc",
    ],
)
def test_an_absolute_path_is_found(text):
    assert absolute_paths(text)


@pytest.mark.parametrize(
    "text",
    [
        "https://example.org/a",
        "10_Insumos/plan.pdf",
        "${EPY_PROJECTS_ROOT}/tmp/x",
        "ratio 1:/2",
        "a/model",
        "Note:\nnext",
        "// a comment, not a share",
        "rows end with \\\\ \\hline",
        "~~struck~~/kept",
        "N/m/s",
        "docs/etc/usr/notes.md",
        "https://example.org/usr/share/a",
        "see /a/ for the unit",
    ],
)
def test_a_portable_text_is_not_flagged(text):
    assert absolute_paths(text) == []


def test_the_refusal_names_the_key(tmp_path):
    refuse_absolute("d", {"a": [1, "rel/x"]})
    with pytest.raises(AbsolutePathError, match=r"d: a\[0\] holds"):
        refuse_absolute("d", {"a": [str(tmp_path / "f.ifc")]})


def test_a_path_is_stored_relative_or_by_declared_root(tmp_path, monkeypatch):
    project, shared = tmp_path / "project", tmp_path / "shared"
    monkeypatch.delenv("EPY_PROJECTS_ROOT", raising=False)
    monkeypatch.delenv("EPY_REFERENCES_ROOT", raising=False)
    inside = portable_path(project / "a" / "b.ifc", project)
    assert inside == "a/b.ifc"
    assert portable_path("a/b.ifc", project) == inside
    assert resolve_portable_path(inside, project) == project / "a" / "b.ifc"
    with pytest.raises(AbsolutePathError, match="outside"):
        portable_path(shared / "ref.pdf", project)
    monkeypatch.setenv("EPY_REFERENCES_ROOT", str(shared))
    named = portable_path(shared / "ref.pdf", project)
    assert named == "${EPY_REFERENCES_ROOT}/ref.pdf"
    assert resolve_portable_path(named, project) == shared / "ref.pdf"
    with pytest.raises(AbsolutePathError, match="outside"):
        portable_path(tmp_path / "elsewhere.pdf", project)
    monkeypatch.delenv("EPY_REFERENCES_ROOT")
    with pytest.raises(AbsolutePathError, match="set the environment"):
        resolve_portable_path(named, project)
    with pytest.raises(AbsolutePathError, match="not a portable"):
        resolve_portable_path(str(tmp_path), project)
