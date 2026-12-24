"""Tests of ``epy_kepygit.kepygit`` (the one public API module)."""

from __future__ import annotations

import re

import pytest

import epy_kepygit
from epy_kepygit import kepygit


@pytest.mark.parametrize("name", kepygit.__all__)
def test_each_public_name_is_the_api_object(name):
    assert getattr(epy_kepygit, name) is getattr(kepygit, name)
    assert name in epy_kepygit.__all__


def test_the_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", epy_kepygit.__version__)
    assert "__version__" in epy_kepygit.__all__


def test_the_api_declares_the_store_and_the_reconciliation_names():
    names = set(kepygit.__all__)
    assert {"KepyGit", "Version", "diff_text"} <= names
    assert {
        "build_plan",
        "apply_plan",
        "find_sync_conflicts",
        "ResolutionPolicy",
        "declare_project",
        "RolePolicy",
        "ProjectSettings",
        "read_project_settings",
        "read_audit",
        "report_languages",
        "ProjectSettingsError",
    } <= names
    assert names == set(epy_kepygit.__all__) - {"__version__"}
