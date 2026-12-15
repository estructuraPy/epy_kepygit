"""Tests of ``epy_kepygit._design._integrity`` (refuse unsafe files)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from conftest import save_case

from epy_kepygit._design import _integrity
from epy_kepygit._design._errors import (
    StoreBusyError,
    StoreCorruptError,
    StoreTruncatedError,
    UnsupportedStoreError,
)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(_integrity.time, "sleep", lambda _s: None)


def _big(path: Path) -> Path:
    return save_case(
        path,
        {f"k{i}": "x" * 2000 for i in range(60)},
        author="a",
        at="2026-01-01T00:00:00+00:00",
    )


def test_a_finished_store_passes_and_is_hashed(tmp_path):
    path = _big(tmp_path / "p.kepy")
    first = _integrity.check_store(path)
    assert first == _integrity.file_sha256(path)
    conn = _integrity.open_readonly(path)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE t (a)")
    conn.close()


def test_a_missing_file_or_a_non_store_is_refused(tmp_path):
    with pytest.raises(UnsupportedStoreError):
        _integrity.check_store(tmp_path / "none.kepy")
    text = tmp_path / "t.kepy"
    text.write_bytes(b"x" * 500)
    with pytest.raises(UnsupportedStoreError):
        _integrity.check_store(text)


@pytest.mark.parametrize("size", [0, 40])
def test_an_empty_or_headerless_file_is_truncated(tmp_path, size):
    path = tmp_path / "t.kepy"
    path.write_bytes(b"S" * size)
    with pytest.raises(StoreTruncatedError):
        _integrity.check_store(path)


def test_a_partially_synced_file_is_truncated(tmp_path):
    path = _big(tmp_path / "p.kepy")
    data = path.read_bytes()
    cut = tmp_path / "cut.kepy"
    cut.write_bytes(data[: len(data) // 2])
    with pytest.raises(StoreTruncatedError):
        _integrity.check_store(cut)
    ragged = tmp_path / "ragged.kepy"
    ragged.write_bytes(data[:-100])
    with pytest.raises(StoreTruncatedError):
        _integrity.check_store(ragged)


@pytest.mark.parametrize("suffix", ["-wal", "-journal"])
def test_a_pending_journal_means_another_process_writes(tmp_path, suffix):
    path = _big(tmp_path / "p.kepy")
    Path(str(path) + suffix).write_bytes(b"pending")
    with pytest.raises(StoreBusyError):
        _integrity.check_store(path)


def test_an_empty_sidecar_does_not_block(tmp_path):
    path = _big(tmp_path / "p.kepy")
    Path(str(path) + "-wal").write_bytes(b"")
    assert _integrity.check_store(path)


def test_a_file_that_changes_while_observed_is_busy(tmp_path, monkeypatch):
    path = _big(tmp_path / "p.kepy")
    stamps = iter([1, 2])
    real = path.stat().st_size
    monkeypatch.setattr(_integrity, "_stat", lambda _p: (real, next(stamps)))
    with pytest.raises(StoreBusyError):
        _integrity.check_store(path)


def test_damaged_pages_are_corrupt(tmp_path):
    path = _big(tmp_path / "p.kepy")
    data = bytearray(path.read_bytes())
    for offset in range(8192, len(data) - 4096, 4096):
        data[offset : offset + 64] = b"\xff" * 64
    path.write_bytes(bytes(data))
    with pytest.raises(StoreCorruptError):
        _integrity.check_store(path)


def test_a_failing_quick_check_is_corrupt(tmp_path, monkeypatch):
    path = _big(tmp_path / "p.kepy")

    class _Conn:
        def execute(self, _sql):
            return self

        def fetchone(self):
            return ("*** in database main ***",)

        def close(self):
            pass

    monkeypatch.setattr(_integrity, "open_readonly", lambda _p: _Conn())
    with pytest.raises(StoreCorruptError):
        _integrity.check_store(path)
