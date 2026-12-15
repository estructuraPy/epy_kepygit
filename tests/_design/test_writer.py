"""Tests of ``epy_kepygit._design._writer`` (apply and verify)."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from conftest import read_case, save_case
from epy_kepygit import KepyGit
from epy_kepygit._design import _integrity, _writer
from epy_kepygit._design._engine import build_plan
from epy_kepygit._design._errors import (
    InputChangedError,
    InvalidResolutionError,
    OutputExistsError,
    UnresolvedClashError,
    VerificationError,
)
from epy_kepygit._design._integrity import file_sha256
from epy_kepygit._design._plan import ReconcilePlan, ResolutionPolicy
from epy_kepygit._design._reader import read_side, read_version_entries
from epy_kepygit._design._sync import find_sync_conflicts

T = [f"2026-01-0{n}T10:00:00+00:00" for n in range(1, 9)]


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(_integrity.time, "sleep", lambda _s: None)


def _apply(plan, paths, out, **opts):
    return _writer.apply_plan(plan, paths, out, reconciled_by="me", **opts)


def test_one_side_changes_are_merged_with_two_parents(case_pair, tmp_path):
    one, two = case_pair
    plan = build_plan([one, two])
    assert {c.unit for c in plan.clashes} == set()
    before = (file_sha256(one), file_sha256(two))
    out = tmp_path / "joined.kepy"
    result = _apply(plan, [one, two], out)
    assert (file_sha256(one), file_sha256(two)) == before
    assert read_case(out) == {
        "wall": 10,
        "slab": 20,
        "logo": b"L",
        "extra_a": 1,
        "extra_b": 2,
    }
    side = read_side(out, "result")
    merge = side.versions[result.version]
    assert merge.bump_type == "merge" and merge.author == "me"
    assert len(merge.parents) == 2 and set(merge.parents) == set(
        result.parents
    )
    assert {side.versions[p].author for p in merge.parents} == {"bob", "carol"}
    assert result.taken_automatically == 5 and result.clashes_resolved == 0
    assert not list(tmp_path.glob(".*reconcile-tmp"))


def test_every_clash_kind_resolved_each_way_keeps_all_history(tmp_path):
    root = save_case(
        tmp_path / "r.kepy",
        {"mod": 1, "gone": 1, "bin": b"0", "man": 1, "bas": 1, "bo": 1},
        author="alice",
        at=T[0],
    )
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    save_case(
        one,
        {
            "mod": 2,
            "gone": 2,
            "bin": b"1",
            "man": 2,
            "bas": 2,
            "bo": 2,
            "new": 1,
        },
        author="bob",
        at=T[1],
    )
    save_case(
        two,
        {"mod": 3, "bin": b"2", "man": 3, "bas": 3, "bo": 3, "new": 2},
        author="carol",
        at=T[2],
        delete=("gone",),
    )
    plan = build_plan([one, two])
    assert len(plan.unresolved()) == 7
    out = tmp_path / "out.kepy"
    with pytest.raises(UnresolvedClashError) as caught:
        _apply(plan, [one, two], out)
    assert len(caught.value.units) == 7 and not out.exists()
    plan.resolve("state:mod", "mine")
    plan.resolve("state:gone", "theirs")
    plan.resolve("state:bin", "theirs")
    plan.resolve("state:man", "manual", manual={"v": [1, 2]})
    plan.resolve("state:bas", "base")
    plan.resolve("state:bo", "both")
    plan.resolve("state:new", "both")
    _apply(plan, [one, two], out)
    assert read_case(out) == {
        "mod": 2,
        "bin": b"2",
        "man": {"v": [1, 2]},
        "bas": 1,
        "bo": 2,
        "bo.reconciled-theirs": 3,
        "new": 1,
        "new.reconciled-theirs": 2,
    }
    side = read_side(out, "r")
    names = {rec.author for rec in side.versions.values()}
    assert {"alice", "bob", "carol", "me"} <= names
    old = [r for r in side.versions.values() if r.author == "carol"][0]
    kept = read_version_entries(side, old.name)
    assert "gone" not in kept and kept["mod"].digest


def test_bytes_manual_and_base_for_a_deleted_unit(tmp_path):
    root = save_case(tmp_path / "r.kepy", {"a": 1}, author="x", at=T[0])
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    save_case(one, {"a": 2}, author="b", at=T[1])
    save_case(two, {}, author="c", at=T[2], delete=("a",))
    plan = build_plan([one, two])
    plan.resolve("state:a", "manual", manual=b"raw")
    _apply(plan, [one, two], tmp_path / "o1.kepy")
    assert read_case(tmp_path / "o1.kepy") == {"a": b"raw"}
    plan.resolve("state:a", "theirs")
    _apply(plan, [two, one], tmp_path / "o2.kepy")
    assert read_case(tmp_path / "o2.kepy") == {}


def test_uncommitted_work_is_kept_as_its_own_version(tmp_path):
    root = save_case(tmp_path / "r.kepy", {"a": 1}, author="x", at=T[0])
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    save_case(one, {"a": 5}, author="b", at=T[1], commit=False)
    save_case(two, {"a": 6}, author="c", at=T[2])
    plan = build_plan([one, two])
    plan.resolve("state:a", "theirs")
    out = tmp_path / "out.kepy"
    _apply(plan, [one, two], out)
    side = read_side(out, "r")
    work = [r for r in side.versions.values() if r.bump_type == "working"]
    assert len(work) == 1
    assert work[0].author.startswith("(uncommitted")
    assert read_case(out) == {"a": 6}


def test_a_compressed_and_a_plain_side_join_in_one_flag(tmp_path):
    root = save_case(tmp_path / "r.kepy", {"a": 1}, author="x", at=T[0])
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    save_case(two, {"a": 1, "b": 2}, author="c", at=T[2], compress=True)
    plan = build_plan([one, two], confirm_same_project=True)
    assert plan.clashes
    plan.apply_policy(ResolutionPolicy("t", "theirs"))
    out = tmp_path / "out.kepy"
    _apply(plan, [one, two], out)
    assert read_case(out) == {"a": 1, "b": 2}
    assert read_side(out, "r").compressed is False


def test_a_blob_shared_by_both_sides_is_not_duplicated(case_pair, tmp_path):
    one, two = case_pair
    plan = build_plan([one, two])
    out = tmp_path / "o.kepy"
    _apply(plan, [one, two], out)
    conn = sqlite3.connect(out)
    total, distinct = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT hash) FROM _blobs"
    ).fetchone()
    conn.close()
    assert total == distinct


def test_colliding_version_names_get_new_names_and_keep_their_origin(
    case_pair, tmp_path
):
    one, two = case_pair
    out = tmp_path / "o.kepy"
    _apply(build_plan([one, two]), [one, two], out)
    conn = sqlite3.connect(out)
    origin = conn.execute(
        "SELECT version, origin_version, label FROM _version_origin"
    ).fetchall()
    conn.close()
    assert origin == [("0_0_3", "0_0_2", "theirs")]


def test_non_numeric_version_names_are_made_unique(tmp_path):
    root = save_case(tmp_path / "r.kepy", {"a": 1}, author="x", at=T[0])
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    for path, who, when in ((one, "b", T[1]), (two, "c", T[2])):
        save_case(path, {"a": who}, author=who, at=when)
        conn = sqlite3.connect(path)
        conn.execute(
            "UPDATE _versions SET version='draft' WHERE version='0_0_2'"
        )
        conn.execute(
            "UPDATE _version_entries SET version='draft' WHERE version='0_0_2'"
        )
        conn.execute("UPDATE _meta SET value='draft' WHERE key='head_version'")
        conn.commit()
        conn.close()
    plan = build_plan([one, two])
    plan.resolve("state:a", "theirs")
    out = tmp_path / "o3.kepy"
    _apply(plan, [one, two], out)
    assert "draft~1" in read_side(out, "r").versions


def test_documents_are_merged_and_the_losing_text_is_rescued(tmp_path):
    root = tmp_path / "r.kepy"
    with KepyGit(root) as git:
        git.commit("both", "v1")
        git.commit("calm", "v1")
        git.commit("keep", "v1")
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    with KepyGit(one) as git:
        git.commit("both", "v2 one")
        git.commit("calm", "v2 one")
        git.commit("keep", "v2 one")
    with KepyGit(two) as git:
        git.commit("both", "v2 two")
        git.commit("keep", "v2 two")
        git.commit("calm", "v2 two")
    plan = build_plan([one, two])
    plan.resolve("doc:both", "theirs")
    plan.resolve("doc:calm", "mine")
    plan.resolve("doc:keep", "manual", manual="manual text")
    out = tmp_path / "out.kepy"
    _apply(plan, [one, two], out)
    with KepyGit(out) as git:
        assert (
            git.content("both", git.versions("both")[-1].version) == "v2 two"
        )
        assert (
            git.content("calm", git.versions("calm")[-1].version) == "v2 one"
        )
        assert (
            git.content("keep", git.versions("keep")[-1].version)
            == "manual text"
        )
        assert "both@mine" not in git.paths()
        assert "calm@theirs" in git.paths()
        assert "keep@theirs" in git.paths()
        assert git.content("keep@theirs", 2) == "v2 two"


def test_document_choices_base_both_and_a_non_text_manual(tmp_path):
    root = tmp_path / "r.kepy"
    with KepyGit(root) as git:
        git.commit("a", "v1")
        git.commit("b", "v1")
        git.commit("c", "v1")
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    for path, text in ((one, "one"), (two, "two")):
        with KepyGit(path) as git:
            for doc in "abc":
                git.commit(doc, text)
    plan = build_plan([one, two])
    plan.resolve("doc:a", "base")
    plan.resolve("doc:b", "both")
    plan.resolve("doc:c", "manual", manual=3)
    with pytest.raises(InvalidResolutionError, match="text value"):
        _apply(plan, [one, two], tmp_path / "bad.kepy")
    plan.resolve("doc:c", "mine")
    out = tmp_path / "out.kepy"
    _apply(plan, [one, two], out)
    with KepyGit(out) as git:
        assert git.content("a", git.versions("a")[-1].version) == "v1"
        assert git.content("b", git.versions("b")[-1].version) == "one"
        assert "b@theirs" in git.paths()


def test_a_changed_or_foreign_input_is_refused(case_pair, tmp_path):
    one, two = case_pair
    plan = build_plan([one, two])
    other = save_case(tmp_path / "z.kepy", {"q": 1}, author="x", at=T[0])
    with pytest.raises(InputChangedError, match="not an input"):
        _apply(plan, [one, other], tmp_path / "o.kepy")
    with pytest.raises(InputChangedError, match="missing"):
        _apply(plan, [one], tmp_path / "o.kepy")
    save_case(one, {"wall": 99}, author="late", at=T[5])
    with pytest.raises(InputChangedError):
        _apply(plan, [one, two], tmp_path / "o.kepy")


def test_the_output_never_replaces_an_input_or_an_existing_file(
    case_pair, tmp_path
):
    one, two = case_pair
    plan = build_plan([one, two])
    for target in (one, two):
        with pytest.raises(OutputExistsError):
            _apply(plan, [one, two], target, overwrite=True)
    taken = tmp_path / "taken.kepy"
    taken.write_bytes(b"mine")
    with pytest.raises(OutputExistsError):
        _apply(plan, [one, two], taken)
    assert taken.read_bytes() == b"mine"
    _apply(plan, [one, two], taken, overwrite=True)
    assert read_side(taken, "t").versions


def test_a_failed_verification_leaves_no_output(
    case_pair, tmp_path, monkeypatch
):
    one, two = case_pair
    plan = build_plan([one, two])
    out = tmp_path / "o.kepy"

    def _boom(*_args):
        raise VerificationError("forced")

    monkeypatch.setattr(_writer, "verify_reconciled", _boom)
    with pytest.raises(VerificationError):
        _apply(plan, [one, two], out)
    assert not out.exists()
    assert not list(tmp_path.glob(".*reconcile-tmp"))


def test_an_error_while_writing_rolls_back_and_cleans_up(
    case_pair, tmp_path, monkeypatch
):
    one, two = case_pair
    plan = build_plan([one, two])
    monkeypatch.setattr(
        _writer,
        "_insert_version",
        lambda *a: (_ for _ in ()).throw(RuntimeError("disk")),
    )
    with pytest.raises(RuntimeError):
        _apply(plan, [one, two], tmp_path / "o.kepy")
    assert not list(tmp_path.glob("o.kepy*"))
    assert not list(tmp_path.glob(".*reconcile-tmp"))


def test_verification_names_every_way_the_result_can_be_wrong(
    case_pair, tmp_path
):
    one, two = case_pair
    plan = build_plan([one, two])
    out = tmp_path / "o.kepy"
    result = _apply(plan, [one, two], out)
    _writer.verify_reconciled(out, plan)
    with pytest.raises(VerificationError, match="head differs"):
        _writer.verify_reconciled(out, plan, None, "9_9_9")
    with pytest.raises(VerificationError, match="working view"):
        _writer.verify_reconciled(out, plan, {}, result.version)
    plan.project_id = "other"
    with pytest.raises(VerificationError, match="identity"):
        _writer.verify_reconciled(out, plan)
    with pytest.raises(VerificationError, match="not a merge"):
        _writer.verify_reconciled(one, plan)
    with pytest.raises(VerificationError, match="does not reopen"):
        _writer.verify_reconciled(tmp_path / "none.kepy", plan)
    conn = sqlite3.connect(out)
    conn.execute("DELETE FROM _reconcile_log")
    conn.commit()
    conn.close()
    plan.project_id = read_side(out, "r").project_id
    with pytest.raises(VerificationError, match="audit record"):
        _writer.verify_reconciled(out, plan)


def test_a_store_without_any_version_has_no_merge_to_verify(tmp_path):
    path = tmp_path / "d.kepy"
    with KepyGit(path) as git:
        git.commit("doc", "A")
    plan = ReconcilePlan([], None, None, None, "x")
    with pytest.raises(VerificationError, match="not a merge"):
        _writer.verify_reconciled(path, plan)


def _ab(tmp_path: Path):
    """Two users copy one project; each edits and they overlap."""
    base = save_case(
        tmp_path / "project.kepy",
        {
            "model.wall": 1,
            "model.slab": 2,
            "drawing.a1": "v1",
            "report.intro": "i",
        },
        author="engineer",
        at=T[0],
        project_id="PRJ-1",
    )
    local = tmp_path / "project (Architect's conflicted copy 2026-01-03).kepy"
    shutil.copyfile(base, local)
    save_case(
        base,
        {"model.wall": 10, "report.intro": "i2"},
        author="engineer",
        at=T[1],
    )
    save_case(
        local,
        {"model.wall": 11, "drawing.a1": "v2", "report.intro": "i3"},
        author="architect",
        at=T[2],
    )
    return base, local


def test_the_cloud_clash_end_to_end(tmp_path):
    folder = tmp_path / "cloud"
    folder.mkdir()
    base, local = _ab(folder)
    groups = find_sync_conflicts(folder).groups
    assert len(groups) == 1 and groups[0].hinted
    paths = list(groups[0].paths)
    plan = build_plan(paths)
    assert plan.project_id == "PRJ-1"
    assert {c.unit for c in plan.clashes} == {
        "state:model.wall",
        "state:report.intro",
    }
    assert (
        plan.apply_policy(
            ResolutionPolicy(
                "engineer owns the model", None, "engineer", "state:model"
            )
        )
        == 1
    )
    assert [c.unit for c in plan.unresolved()] == ["state:report.intro"]
    with pytest.raises(UnresolvedClashError):
        _apply(plan, paths, folder / "final.kepy")
    plan.resolve("state:report.intro", "both")
    hashes = {p: file_sha256(p) for p in paths}
    result = _apply(plan, paths, folder / "final.kepy")
    assert {p: file_sha256(p) for p in paths} == hashes
    final = read_case(result.output)
    assert final["model.wall"] == 10 and final["drawing.a1"] == "v2"
    assert {
        final["report.intro"],
        final["report.intro.reconciled-theirs"],
    } == {"i2", "i3"}
    side = read_side(result.output, "f")
    merge = side.versions[side.head]
    assert len(merge.parents) == 2 and side.project_id == "PRJ-1"
    again = find_sync_conflicts(folder).groups[0]
    assert len(again.paths) == 3


def test_three_sides_with_documents_and_a_value_two_sides_share(tmp_path):
    root = tmp_path / "r.kepy"
    save_case(root, {"v": 1}, author="alice", at=T[0])
    with KepyGit(root) as git:
        for doc in ("clash", "calm", "same"):
            git.commit(doc, "v1")
    paths = []
    for n, text in enumerate(("one", "two", "one"), start=1):
        path = tmp_path / f"u{n}.kepy"
        shutil.copyfile(root, path)
        save_case(path, {"v": text}, author=f"u{n}", at=T[n])
        with KepyGit(path) as git:
            git.commit("clash", text)
            if n == 1:
                git.commit("calm", "changed")
        paths.append(path)
    plan = build_plan(paths)
    assert {c.unit for c in plan.clashes} == {"state:v", "doc:clash"}
    assert {a.unit for a in plan.auto} == {"doc:calm"}
    plan.resolve("state:v", "both")
    plan.resolve("doc:clash", "manual", manual="joined")
    out = tmp_path / "out.kepy"
    _apply(plan, paths, out)
    assert read_case(out) == {"v": "one", "v.reconciled-side2": "two"}
    with KepyGit(out) as git:
        assert (
            git.content("calm", git.versions("calm")[-1].version) == "changed"
        )
        assert "calm@side2" not in git.paths()
        assert (
            git.content("clash", git.versions("clash")[-1].version) == "joined"
        )
        assert "clash@side2" in git.paths()
        assert "clash@side3" not in git.paths()
