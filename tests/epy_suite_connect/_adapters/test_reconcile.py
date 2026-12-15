"""Tests of ``epy_kepygit.epy_suite_connect._adapters._reconcile``."""

from __future__ import annotations

import pytest

import epy_kepygit
from epy_kepygit import epy_suite_connect as door
from epy_kepygit.epy_suite_connect._adapters import _reconcile

NAMES = [
    "ProjectSettings",
    "ReconcilePlan",
    "ReconcileResult",
    "ResolutionPolicy",
    "RolePolicy",
    "ScanResult",
    "apply_plan",
    "build_plan",
    "declare_project",
    "find_project_versions",
    "find_sync_conflicts",
    "project_identity",
    "read_audit",
    "read_project_settings",
    "report_languages",
    "verify_reconciled",
]


@pytest.mark.parametrize("name", NAMES)
def test_the_door_exposes_the_public_api_objects(name):
    assert getattr(door, name) is getattr(epy_kepygit, name)
    assert getattr(_reconcile, name) is getattr(epy_kepygit, name)
    assert name in door.__all__


def test_the_door_flow_works_without_any_ui(case_pair, tmp_path):
    one, two = case_pair
    plan = door.build_plan([one, two])
    out = tmp_path / "joined.kepy"
    result = door.apply_plan(plan, [one, two], out, reconciled_by="me")
    door.verify_reconciled(out, plan)
    assert door.project_identity(out) == plan.project_id
    assert result.output == out
