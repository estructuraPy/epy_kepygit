"""Tests of ``epy_kepygit.epy_suite_connect._adapters._reconcile``."""

from __future__ import annotations

import pytest

import epy_kepygit
from conftest import save_case
from epy_kepygit import epy_suite_connect as door
from epy_kepygit.epy_suite_connect._adapters import _reconcile

NAMES = [
    "AutoTake",
    "Clash",
    "DifferentProjectError",
    "InputChangedError",
    "InvalidResolutionError",
    "KepyReconcileError",
    "NoSharedIdentityError",
    "NotEnoughVersionsError",
    "OutputExistsError",
    "Policy",
    "ProjectSettings",
    "ProjectSettingsError",
    "ReconcilePlan",
    "ReconcileResult",
    "Resolution",
    "ResolutionPolicy",
    "Role",
    "RolePolicy",
    "ScanResult",
    "SideInfo",
    "StoreBusyError",
    "StoreCorruptError",
    "StoreTruncatedError",
    "UnresolvedClashError",
    "UnsafeStoreError",
    "UnsupportedStoreError",
    "VerificationError",
    "VersionGroup",
    "apply_plan",
    "build_plan",
    "check_store",
    "declare_project",
    "diff_text",
    "find_project_versions",
    "find_sync_conflicts",
    "order_sides",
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


def test_the_errors_an_application_catches_are_the_public_apis_own_classes():
    """A caller of the door catches the very classes the public API raises."""
    assert door.InvalidResolutionError is epy_kepygit.InvalidResolutionError
    assert door.UnresolvedClashError is epy_kepygit.UnresolvedClashError
    assert issubclass(door.InvalidResolutionError, door.KepyReconcileError)
    assert issubclass(door.UnresolvedClashError, door.KepyReconcileError)


def test_a_dialog_driven_flow_catches_its_errors_through_the_door(tmp_path):
    """An unresolved clash and a wrong choice raise the door's own classes."""
    base = save_case(
        tmp_path / "base.kepy",
        {"wall": 1},
        author="alice",
        at="2026-01-01T10:00:00+00:00",
    )
    one, two = tmp_path / "a.kepy", tmp_path / "b.kepy"
    one.write_bytes(base.read_bytes())
    two.write_bytes(base.read_bytes())
    day2, day3 = "2026-01-02T10:00:00+00:00", "2026-01-03T10:00:00+00:00"
    save_case(one, {"wall": 10}, author="bob", at=day2)
    save_case(two, {"wall": 20}, author="carol", at=day3)
    plan = door.build_plan([one, two])
    assert [c.unit for c in plan.clashes] == ["state:wall"]
    assert isinstance(plan.clashes[0], door.Clash)
    with pytest.raises(door.UnresolvedClashError):
        door.apply_plan(
            plan, [one, two], tmp_path / "final.kepy", reconciled_by="me"
        )
    with pytest.raises(door.InvalidResolutionError):
        plan.resolve("state:wall", "no_such_choice")
