"""Tests of ``epy_kepygit._design._project`` (project identity)."""

from __future__ import annotations

import pytest

from conftest import save_case
from epy_kepygit import KepyGit
from epy_kepygit._design._errors import DifferentProjectError
from epy_kepygit._design._project import declare_project, project_identity

T1 = "2026-01-01T00:00:00+00:00"


def test_an_old_store_has_no_identity_until_it_is_declared(tmp_path):
    path = save_case(tmp_path / "p.kepy", {"a": 1}, author="x", at=T1)
    assert project_identity(path) is None
    declared = declare_project(path)
    assert project_identity(path) == declared
    assert declare_project(path) == declared
    assert declare_project(path, declared) == declared


def test_an_identity_is_never_changed(tmp_path):
    path = save_case(
        tmp_path / "p.kepy", {"a": 1}, author="x", at=T1, project_id="P1"
    )
    assert project_identity(path) == "P1"
    with pytest.raises(DifferentProjectError):
        declare_project(path, "P2")
    assert project_identity(path) == "P1"


def test_a_document_store_can_carry_an_identity(tmp_path):
    path = tmp_path / "d.kepy"
    with KepyGit(path) as git:
        git.commit("doc", "A", author="Tester")
    assert project_identity(path) is None
    assert declare_project(path, "P9") == "P9"
    assert project_identity(path) == "P9"
