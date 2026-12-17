"""Mirror tests for epy_kepygit.epy_suite_connect."""

from __future__ import annotations

from epy_kepygit import epy_suite_connect
from epy_kepygit._design._store import KepyGit


def test_the_door_carries_the_store_class_as_the_same_object() -> None:
    assert epy_suite_connect.KepyGit is KepyGit
    assert "KepyGit" in epy_suite_connect.__all__


def test_the_door_carries_the_version_record_as_the_same_object() -> None:
    from epy_kepygit._design._store import Version

    assert epy_suite_connect.Version is Version
    assert "Version" in epy_suite_connect.__all__
