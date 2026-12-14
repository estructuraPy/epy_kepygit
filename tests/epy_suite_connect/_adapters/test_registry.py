"""Tests of ``epy_kepygit.epy_suite_connect._adapters._registry``."""

from __future__ import annotations

import epy_kepygit
from epy_kepygit.epy_suite_connect import get_suite_info


def test_the_registry_names_the_package_and_its_version():
    assert get_suite_info() == {
        "pkg": "epy_kepygit",
        "version": epy_kepygit.__version__,
    }
