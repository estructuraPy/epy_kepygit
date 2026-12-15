"""Tests of ``epy_kepygit._design._audit`` (the stored audit trail)."""

from __future__ import annotations

import pytest

from conftest import save_case
from epy_kepygit._design import _integrity, _writer
from epy_kepygit._design._audit import read_audit
from epy_kepygit._design._engine import build_plan
from epy_kepygit._design._errors import UnsupportedStoreError


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(_integrity.time, "sleep", lambda _s: None)


def test_a_store_that_was_never_reconciled_has_no_audit(tmp_path):
    path = save_case(
        tmp_path / "p.kepy",
        {"a": 1},
        author="x",
        at="2026-01-01T10:00:00+00:00",
    )
    assert read_audit(path) == []


def test_a_reconciled_store_lists_its_records_oldest_first(
    case_pair, tmp_path
):
    one, two = case_pair
    plan = build_plan([one, two])
    out = tmp_path / "joined.kepy"
    _writer.apply_plan(plan, [one, two], out, reconciled_by="me")
    (record,) = read_audit(out)
    assert record["reconciled_by"] == "me"
    assert record["identity_basis"] in ("shared_history", "project_id")
    assert [s["label"] for s in record["sides"]] == ["mine", "theirs"]


def test_a_missing_file_is_refused_by_name(tmp_path):
    with pytest.raises(UnsupportedStoreError, match="nope.kepy"):
        read_audit(tmp_path / "nope.kepy")
