"""Tests of ``epy_kepygit._api`` (the one public API module)."""

from __future__ import annotations

import re

import pytest

import epy_kepygit
from epy_kepygit import _api


@pytest.mark.parametrize("name", ["KepyGit", "Version", "diff_text"])
def test_each_public_name_is_the_api_object(name):
    assert getattr(epy_kepygit, name) is getattr(_api, name)
    assert name in epy_kepygit.__all__


def test_the_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", epy_kepygit.__version__)
    assert "__version__" in epy_kepygit.__all__


def test_the_api_declares_exactly_the_public_names():
    assert sorted(_api.__all__) == ["KepyGit", "Version", "diff_text"]
