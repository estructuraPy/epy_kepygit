"""Tests of ``epy_kepygit._design._writer`` (apply and verify)."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from conftest import read_case, save_case
from epy_kepygit import KepyGit
from epy_kepygit._design import _integrity, _writer
from epy_kepygit._design._audit import read_audit
from epy_kepygit._design._engine import build_plan
from epy_kepygit._design._errors import (
    DifferentProjectError,
    InputChangedError,
    InvalidResolutionError,
    OutputExistsError,
    UnresolvedClashError,
    UnsafeStoreError,
    VerificationError,
)
from epy_kepygit._design._integrity import file_sha256
from epy_kepygit._design._plan import ReconcilePlan, ResolutionPolicy
from epy_kepygit._design._reader import read_side, read_version_entries
from epy_kepygit._design._report import report_languages
from epy_kepygit._design._roles import ProjectSettings, Role, RolePolicy
from epy_kepygit._design._sync import (
    find_project_versions,
    find_sync_conflicts,
)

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
        git.commit("both", "v1", author="Tester")
        git.commit("calm", "v1", author="Tester")
        git.commit("keep", "v1", author="Tester")
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    with KepyGit(one) as git:
        git.commit("both", "v2 one", author="Tester")
        git.commit("calm", "v2 one", author="Tester")
        git.commit("keep", "v2 one", author="Tester")
    with KepyGit(two) as git:
        git.commit("both", "v2 two", author="Tester")
        git.commit("keep", "v2 two", author="Tester")
        git.commit("calm", "v2 two", author="Tester")
    plan = build_plan([one, two])
    plan.resolve("doc:both#0:1", "theirs")
    plan.resolve("doc:calm#0:1", "mine")
    plan.resolve("doc:keep#0:1", "manual", manual="manual text")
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
        git.commit("a", "v1", author="Tester")
        git.commit("b", "v1", author="Tester")
        git.commit("c", "v1", author="Tester")
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    for path, text in ((one, "one"), (two, "two")):
        with KepyGit(path) as git:
            for doc in "abc":
                git.commit(doc, text, author="Tester")
    plan = build_plan([one, two])
    plan.resolve("doc:a#0:1", "base")
    plan.resolve("doc:b#0:1", "both")
    with pytest.raises(InvalidResolutionError, match="text value"):
        plan.resolve("doc:c#0:1", "manual", manual=3)
    plan.resolve("doc:c#0:1", "mine")
    out = tmp_path / "out.kepy"
    _apply(plan, [one, two], out)
    with KepyGit(out) as git:
        assert git.content("a", git.versions("a")[-1].version) == "v1"
        assert git.content("b", git.versions("b")[-1].version) == "one\n\ntwo"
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
        git.commit("doc", "A", author="Tester")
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
            git.commit(doc, "v1", author="Tester")
    paths = []
    for n, text in enumerate(("one", "two", "one"), start=1):
        path = tmp_path / f"u{n}.kepy"
        shutil.copyfile(root, path)
        save_case(path, {"v": text}, author=f"u{n}", at=T[n])
        with KepyGit(path) as git:
            git.commit("clash", text, author="Tester")
            if n == 1:
                git.commit("calm", "changed", author="Tester")
        paths.append(path)
    plan = build_plan(paths)
    assert {c.unit for c in plan.clashes} == {"state:v", "doc:clash#0:1"}
    assert {a.unit for a in plan.auto} == {"doc:calm", "doc:clash"}
    plan.resolve("state:v", "both")
    plan.resolve("doc:clash#0:1", "manual", manual="joined")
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


# --- merging INSIDE a value: the draftsperson and the engineer -------------


def _model():
    return {
        "walls": [
            {
                "GlobalId": "W-1",
                "class": "IfcWall",
                "name": "North",
                "x": 0,
                "t": 0.2,
            },
            {
                "GlobalId": "W-2",
                "class": "IfcWall",
                "name": "South",
                "x": 5,
                "t": 0.3,
            },
        ],
        "beams": [
            {
                "GlobalId": "B-1",
                "class": "IfcBeam",
                "section": "HEB200",
                "bars": 4,
            },
        ],
    }


def _raw(path: Path) -> dict[str, bytes]:
    conn = sqlite3.connect(path)
    try:
        return {
            k: bytes(v)
            for k, v in conn.execute("SELECT key, value FROM state")
        }
    finally:
        conn.close()


def _team(tmp_path: Path, edit_mine, edit_theirs, *, compress=False):
    """Base by the architect; two people then edit the SAME stored value."""
    base = save_case(
        tmp_path / "project.kepy",
        {"model": _model(), "legend": {"scale": 100}, "count": 3},
        author="ana",
        at=T[0],
        project_id="PRJ-M",
        compress=compress,
    )
    mine = tmp_path / "project (Ana's copy).kepy"
    theirs = tmp_path / "project (Eva's copy).kepy"
    shutil.copyfile(base, mine)
    shutil.copyfile(base, theirs)
    one, two = _model(), _model()
    edit_mine(one)
    edit_theirs(two)
    save_case(
        mine,
        {"model": one, "count": 4},
        author="ana",
        at=T[1],
        compress=compress,
    )
    save_case(theirs, {"model": two}, author="eva", at=T[2], compress=compress)
    return [mine, theirs]


def _move_wall(model):
    model["walls"][0]["x"] = 9


def _resize_beam(model):
    model["beams"][0]["section"] = "HEB300"


def test_a_moved_wall_and_a_resized_beam_in_one_value_both_survive(tmp_path):
    paths = _team(tmp_path, _move_wall, _resize_beam)
    ids = ["GlobalId"]
    plan = build_plan(paths, project_settings=ProjectSettings(tuple(ids), ()))
    assert plan.clashes == [] and plan.record_id_fields == ids
    assert {a.unit: a.rule for a in plan.auto}["state:model"] == "merged"
    before = {p: file_sha256(p) for p in paths}
    out = tmp_path / "final.kepy"
    result = _apply(plan, paths, out)
    assert {p: file_sha256(p) for p in paths} == before
    final = read_case(out)
    assert final["model"]["walls"][0]["x"] == 9
    assert final["model"]["beams"][0]["section"] == "HEB300"
    assert final["count"] == 4 and final["legend"] == {"scale": 100}
    # untouched and one-side values keep their EXACT original bytes
    mine_raw, theirs_raw = (_raw(p) for p in paths)
    got = _raw(out)
    assert got["legend"] == mine_raw["legend"] == theirs_raw["legend"]
    assert got["count"] == mine_raw["count"]
    # the merged value is re-encoded from plain data at the input protocol
    assert got["model"].startswith(b"\x80\x05")
    assert got["model"] != mine_raw["model"] != theirs_raw["model"]
    _writer.verify_reconciled(out, plan, version=result.version)


def test_the_merged_value_keeps_the_protocol_and_compression_of_the_input(
    tmp_path,
):
    paths = _team(tmp_path, _move_wall, _resize_beam, compress=True)
    plan = build_plan(
        paths, project_settings=ProjectSettings(("GlobalId",), ())
    )
    out = tmp_path / "final.kepy"
    _apply(plan, paths, out)
    final = read_case(out)
    assert final["model"]["walls"][0]["x"] == 9
    assert _raw(out)["model"][:2] == b"\x1f\x8b"


def test_without_declared_ids_the_record_list_clashes_as_a_whole_path(
    tmp_path,
):
    paths = _team(tmp_path, _move_wall, lambda m: m["walls"][1].update(t=0.9))
    plan = build_plan(paths)
    assert {c.unit for c in plan.clashes} == {"state:model/walls"}
    assert all(
        c.state_key == "model" and c.record is None for c in plan.clashes
    )


def test_the_same_field_of_one_record_clashes_with_the_record_named(tmp_path):
    paths = _team(
        tmp_path,
        lambda m: m["walls"][0].update(t=0.4, x=9),
        lambda m: m["walls"][0].update(t=0.5, name="Hall"),
    )
    plan = build_plan(
        paths, project_settings=ProjectSettings(("GlobalId",), ())
    )
    (clash,) = plan.clashes
    assert clash.unit == "state:model/walls/[W-1]/t"
    assert (
        clash.path == ["walls", "[W-1]", "t"] and clash.kind == "modified_both"
    )
    assert clash.record == {
        "id_field": "GlobalId",
        "id": "W-1",
        "class": "IfcWall",
        "name": "North",
    }
    assert (
        clash.values == {"mine": "0.4", "theirs": "0.5"}
        and clash.base == "0.2"
    )
    assert {k: v["author"] for k, v in clash.changed_by.items()} == {
        "mine": "ana",
        "theirs": "eva",
    }
    with pytest.raises(UnresolvedClashError):
        _apply(plan, paths, tmp_path / "x.kepy")
    outs = {}
    for choice in ("mine", "theirs", "base"):
        plan.resolve(clash.unit, choice)
        outs[choice] = tmp_path / f"{choice}.kepy"
        _apply(plan, paths, outs[choice])
    walls = {c: read_case(p)["model"]["walls"][0] for c, p in outs.items()}
    assert [walls[c]["t"] for c in outs] == [0.4, 0.5, 0.2]
    assert all(w["x"] == 9 and w["name"] == "Hall" for w in walls.values())
    plan.resolve(clash.unit, "manual", manual=0.45)
    _apply(plan, paths, tmp_path / "m.kepy")
    assert read_case(tmp_path / "m.kepy")["model"]["walls"][0]["t"] == 0.45
    with pytest.raises(InvalidResolutionError, match="plain data"):
        plan.resolve(clash.unit, "manual", manual={1, 2})
    plan.resolve(clash.unit, "both")
    _apply(plan, paths, tmp_path / "both.kepy")
    both = read_case(tmp_path / "both.kepy")
    assert both["model"]["walls"][0]["t"] == 0.4
    assert both["model.reconciled-theirs"]["walls"][0]["t"] == 0.5
    assert plan.to_json() == ReconcilePlan.from_json(plan.to_json()).to_json()


def test_delete_against_modify_of_a_record_is_a_clash_taking_either_way(
    tmp_path,
):
    paths = _team(
        tmp_path,
        lambda m: m["walls"].pop(1),
        lambda m: m["walls"][1].update(t=0.9),
    )
    plan = build_plan(
        paths, project_settings=ProjectSettings(("GlobalId",), ())
    )
    (clash,) = plan.clashes
    assert clash.unit == "state:model/walls/[W-2]"
    assert clash.kind == "deleted_vs_modified" and clash.values["mine"] is None
    plan.resolve(clash.unit, "mine")
    _apply(plan, paths, tmp_path / "gone.kepy")
    assert [
        w["GlobalId"]
        for w in read_case(tmp_path / "gone.kepy")["model"]["walls"]
    ] == ["W-1"]
    plan.resolve(clash.unit, "theirs")
    _apply(plan, paths, tmp_path / "kept.kepy")
    kept = read_case(tmp_path / "kept.kepy")["model"]["walls"]
    assert [w["GlobalId"] for w in kept] == ["W-1", "W-2"] and kept[1][
        "t"
    ] == 0.9


def test_each_role_wins_on_what_it_owns_and_the_rest_stays_a_clash(tmp_path):
    def architect(model):
        model["walls"][0]["t"] = 0.4
        model["beams"][0]["bars"] = 6

    def engineer(model):
        model["walls"][0]["t"] = 0.5
        model["beams"][0]["bars"] = 8
        model["walls"][1]["name"] = "Hall"

    paths = _team(tmp_path, architect, engineer)
    config = ProjectSettings(
        ("GlobalId",),
        (
            Role("architect", ("ana",), ("state:model/walls",), ()),
            Role("structural engineer", ("eva",), (), ("IfcBeam",)),
        ),
    )
    plan = build_plan(paths, project_settings=config)
    assert {c.unit for c in plan.clashes} == {
        "state:model/walls/[W-1]/t",
        "state:model/beams/[B-1]/bars",
    }
    assert (
        plan.apply_policy(RolePolicy("each role wins on what it owns", config))
        == 2
    )
    assert not plan.unresolved()
    out = tmp_path / "roles.kepy"
    _apply(plan, paths, out)
    model = read_case(out)["model"]
    assert model["walls"][0]["t"] == 0.4 and model["beams"][0]["bars"] == 8
    assert model["walls"][1]["name"] == "Hall"
    audit = read_audit(out)
    assert {c["resolution"]["policy"] for c in audit[-1]["clashes"]} == {
        "each role wins on what it owns"
    }
    assert audit[-1]["clashes"][0]["path"][0] in ("walls", "beams")
    # an unowned clash is left open
    open_plan = build_plan(paths, project_settings=config)
    assert (
        open_plan.apply_policy(
            RolePolicy("nobody", ProjectSettings(("GlobalId",), ()))
        )
        == 0
    )


def test_the_report_names_sides_takes_clashes_and_the_audit_in_both_languages(
    tmp_path,
):
    paths = _team(
        tmp_path,
        lambda m: m["walls"][0].update(t=0.4, x=9),
        lambda m: m["walls"][0].update(t=0.5),
    )
    plan = build_plan(
        paths, project_settings=ProjectSettings(("GlobalId",), ())
    )
    es = plan.to_report("es")
    assert es["title"] == "Informe de reconciliación"
    assert es["automatic"]["total"] == 2
    assert {i["kind"]: i["count"] for i in es["automatic"]["by_kind"]} == {
        "merged": 1,
        "one_side": 1,
    }
    assert (
        es["unresolved"] == 1
        and es["clashes"][0]["resolution"] == "sin resolver"
    )
    assert es["clashes"][0]["kind_text"] == "modificado en ambos lados"
    assert es["clashes"][0]["changed_by"][0]["author"] == "ana"
    assert [s["author"] for s in es["sides"]] == ["ana", "eva"]
    plan.resolve(plan.clashes[0].unit, "theirs")
    out = tmp_path / "r.kepy"
    _apply(plan, paths, out)
    en = plan.to_report("en", audit=read_audit(out))
    assert en["clashes"][0]["resolution"] == "taken from side theirs"
    assert en["unresolved"] == 0 and en["audit"][-1]["reconciled_by"] == "me"
    assert en["identity"] == "declared project identity"
    with pytest.raises(ValueError, match="choose one of en, es"):
        plan.to_report("fr")
    assert report_languages() == ["en", "es"]


def test_an_opaque_or_deleted_value_still_clashes_whole(tmp_path):
    base = save_case(
        tmp_path / "b.kepy",
        {"obj": {"a": 1}, "gone": {"a": 1}},
        author="ana",
        at=T[0],
        project_id="P",
    )
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(base, one)
    shutil.copyfile(base, two)
    save_case(one, {"obj": {"a": 2}, "gone": {"a": 5}}, author="ana", at=T[1])
    save_case(two, {"obj": print}, author="eva", at=T[2], delete=("gone",))
    plan = build_plan([one, two])
    assert {c.unit: c.kind for c in plan.clashes} == {
        "state:obj": "modified_both",
        "state:gone": "deleted_vs_modified",
    }
    assert all(c.path is None for c in plan.clashes)


def test_overlapping_document_edits_clash_by_block_and_others_merge(tmp_path):
    blocks_ = ["# Title", "Intro", "Body one", "Body two", "Closing"]
    root = tmp_path / "r.kepy"
    save_case(root, {"v": 1}, author="ana", at=T[0], project_id="P")
    with KepyGit(root) as git:
        git.commit("report", "\n\n".join(blocks_), author="Tester")
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    shutil.copyfile(root, one)
    shutil.copyfile(root, two)
    mine = [*blocks_]
    mine[0], mine[2] = "# New title", "Body one by ana"
    theirs = [*blocks_]
    theirs[2], theirs[4] = "Body one by eva", "Closing by eva"
    with KepyGit(one) as git:
        git.commit("report", "\n\n".join(mine), author="Tester")
    with KepyGit(two) as git:
        git.commit("report", "\n\n".join(theirs), author="Tester")
    plan = build_plan([one, two])
    (clash,) = plan.clashes
    assert clash.unit == "doc:report#2:3" and clash.doc_path == "report"
    assert clash.blocks == [2, 3] and clash.base == "Body one"
    assert clash.values == {
        "mine": "Body one by ana",
        "theirs": "Body one by eva",
    }
    for choice, want in (
        ("mine", "Body one by ana"),
        ("theirs", "Body one by eva"),
        ("base", "Body one"),
        ("both", "Body one by ana\n\nBody one by eva"),
    ):
        plan.resolve(clash.unit, choice)
        out = tmp_path / f"{choice}.kepy"
        _apply(plan, [one, two], out)
        with KepyGit(out) as git:
            text = git.content("report", git.versions("report")[-1].version)
        assert (
            text
            == f"# New title\n\nIntro\n\n{want}\n\nBody two\n\nClosing by eva"
        )
    plan.resolve(clash.unit, "manual", manual="")
    _apply(plan, [one, two], tmp_path / "empty.kepy")
    with KepyGit(tmp_path / "empty.kepy") as git:
        assert (
            git.content("report", git.versions("report")[-1].version)
            == "# New title\n\nIntro\n\nBody two\n\nClosing by eva"
        )
    plan.resolve(clash.unit, "manual", manual="typed")
    _apply(plan, [one, two], tmp_path / "typed.kepy")
    with KepyGit(tmp_path / "typed.kepy") as git:
        assert "typed" in git.content(
            "report", git.versions("report")[-1].version
        )


# --- the cloud case: hardening ---------------------------------------------

IDS = ProjectSettings(("GlobalId",), ())


def _copies(tmp_path: Path, edits, *, folder: str = "cloud"):
    """A base project and one diverged copy per edit (author, time, fn)."""
    root = tmp_path / folder
    root.mkdir()
    base = save_case(
        root / "project.kepy",
        {"model": _model(), "count": 1},
        author="ana",
        at=T[0],
        project_id="PRJ-H",
    )
    paths = []
    for n, (author, edit) in enumerate(edits, start=1):
        path = root / f"copy{n}.kepy"
        shutil.copyfile(base, path)
        model = _model()
        edit(model)
        save_case(path, {"model": model}, author=author, at=T[n])
        paths.append(path)
    return root, base, paths


def _edit_a(model):
    model["walls"][0].update(x=9, t=0.4)


def _edit_b(model):
    model["walls"][0].update(t=0.5)
    model["beams"][0]["section"] = "HEB300"


def _edit_c(model):
    model["walls"][0].update(t=0.6)
    model["walls"][1]["name"] = "Hall"


def test_three_sides_with_pairwise_different_edits_clash_only_where_they_meet(
    tmp_path,
):
    _, _, paths = _copies(
        tmp_path, [("ana", _edit_a), ("eva", _edit_b), ("lia", _edit_c)]
    )
    plan = build_plan(paths, project_settings=IDS)
    (clash,) = plan.clashes
    assert clash.unit == "state:model/walls/[W-1]/t"
    assert clash.values == {"side1": "0.4", "side2": "0.5", "side3": "0.6"}
    assert set(clash.changed_by) == {"side1", "side2", "side3"}
    plan.resolve(clash.unit, "side2")
    out = tmp_path / "three.kepy"
    _apply(plan, paths, out)
    model = read_case(out)["model"]
    assert model["walls"][0]["t"] == 0.5 and model["walls"][0]["x"] == 9
    assert model["walls"][1]["name"] == "Hall"
    assert model["beams"][0]["section"] == "HEB300"
    plan.resolve(clash.unit, "both")
    _apply(plan, paths, tmp_path / "three_both.kepy")
    both = read_case(tmp_path / "three_both.kepy")
    assert both["model"]["walls"][0]["t"] == 0.4
    assert {k for k in both if k.startswith("model.reconciled")} == {
        "model.reconciled-side2",
        "model.reconciled-side3",
    }


def test_a_side_truncated_mid_sync_is_refused_by_name_and_the_others_reconcile(
    tmp_path,
):
    root, _, paths = _copies(
        tmp_path, [("ana", _edit_a), ("eva", _edit_b), ("lia", _edit_c)]
    )
    half = paths[2].read_bytes()
    paths[2].write_bytes(half[: max(4096, len(half) // 2 // 4096 * 4096)])
    scan = find_project_versions(root)
    assert list(scan.refused) == [paths[2]]
    assert "StoreTruncatedError" in scan.refused[paths[2]]
    assert "copy3.kepy" in scan.refused[paths[2]]
    (group,) = scan.groups
    assert paths[2] not in group.paths and len(group.paths) == 3
    plan = build_plan(list(group.paths), project_settings=IDS)
    assert [c.unit for c in plan.clashes] == ["state:model/walls/[W-1]/t"]
    with pytest.raises(UnsafeStoreError, match="copy3.kepy"):
        build_plan([*group.paths, paths[2]], project_settings=IDS)


def test_a_misleading_conflict_name_never_links_files_of_other_projects(
    tmp_path,
):
    root, _, paths = _copies(tmp_path, [("ana", _edit_a), ("eva", _edit_b)])
    stranger = save_case(
        root / "project (conflicted copy).kepy",
        {"model": _model()},
        author="zed",
        at=T[5],
        project_id="PRJ-OTHER",
    )
    assert find_sync_conflicts(root).groups == ()
    (group,) = find_project_versions(root).groups
    assert stranger not in group.paths and not group.hinted
    with pytest.raises(DifferentProjectError):
        build_plan([paths[0], stranger])


def test_a_reconciled_file_meets_a_late_third_copy_through_its_ancestor(
    tmp_path,
):
    root, _, paths = _copies(
        tmp_path,
        [("ana", _edit_a), ("eva", lambda m: m["beams"][0].update(bars=6))],
    )
    first = build_plan(paths, project_settings=IDS)
    merged = root / "merged.kepy"
    _apply(first, paths, merged)
    late = root / "late.kepy"
    shutil.copyfile(root / "project.kepy", late)
    model = _model()
    model["walls"][1]["t"] = 0.8
    save_case(late, {"model": model}, author="lia", at=T[6])
    (group,) = find_project_versions(root).groups
    assert merged in group.paths and late in group.paths
    plan = build_plan([merged, late], project_settings=IDS)
    assert plan.base_version == first.base_version and plan.clashes == []
    final = root / "final.kepy"
    _apply(plan, [merged, late], final)
    result = read_case(final)["model"]
    assert result["walls"][0]["x"] == 9 and result["beams"][0]["bars"] == 6
    assert result["walls"][1]["t"] == 0.8
    assert len(read_audit(final)) == 2


def test_applying_the_same_resolved_plan_twice_gives_identical_bytes(tmp_path):
    _, _, paths = _copies(tmp_path, [("ana", _edit_a), ("eva", _edit_b)])
    plan = build_plan(paths, project_settings=IDS)
    plan.resolve(plan.clashes[0].unit, "theirs")
    one, two = tmp_path / "one.kepy", tmp_path / "two.kepy"
    _apply(plan, paths, one)
    _apply(plan, paths, two)
    assert one.read_bytes() == two.read_bytes()
    again = ReconcilePlan.from_json(plan.to_json())
    three = tmp_path / "three.kepy"
    _apply(again, paths, three)
    assert three.read_bytes() == one.read_bytes()
    assert again.merged_at == plan.merged_at != ""


def test_both_on_three_sides_keeps_each_different_value_once(tmp_path):
    _, _, paths = _copies(
        tmp_path,
        [
            ("ana", lambda m: m["walls"][0].update(t=0.4)),
            ("eva", lambda m: m["walls"][0].update(t=0.5)),
            ("lia", lambda m: m["walls"][0].update(t=0.4, x=7)),
        ],
    )
    plan = build_plan(paths, project_settings=IDS)
    (clash,) = plan.clashes
    plan.resolve(clash.unit, "both")
    out = tmp_path / "both3.kepy"
    _apply(plan, paths, out)
    got = read_case(out)
    assert got["model"]["walls"][0]["t"] == 0.4
    assert {k for k in got if k.startswith("model.")} == {
        "model.reconciled-side2"
    }


def test_a_plan_without_a_stamp_is_stamped_when_it_is_applied(tmp_path):
    _, _, paths = _copies(tmp_path, [("ana", _edit_a), ("eva", _edit_b)])
    plan = build_plan(paths, project_settings=IDS)
    plan.resolve(plan.clashes[0].unit, "mine")
    plan.merged_at = ""
    out = tmp_path / "stamped.kepy"
    result = _apply(plan, paths, out)
    side = read_side(out, "x")
    assert side.versions[result.version].created_at > T[3]


def test_documents_without_an_ancestor_clash_whole_and_take_text_only(
    tmp_path,
):
    one, two = tmp_path / "o.kepy", tmp_path / "t.kepy"
    for path, text in ((one, "alpha"), (two, "beta")):
        with KepyGit(path) as git:
            git.commit("doc", text, author="Tester")
    plan = build_plan([one, two], confirm_same_project=True)
    (clash,) = plan.clashes
    assert clash.unit == "doc:doc" and clash.doc_path is None
    assert not clash.has_base
    plan.resolve("doc:doc", "manual", manual=3)
    with pytest.raises(InvalidResolutionError, match="text value"):
        _apply(plan, [one, two], tmp_path / "bad.kepy")
    plan.resolve("doc:doc", "both")
    _apply(plan, [one, two], tmp_path / "both.kepy")
    with KepyGit(tmp_path / "both.kepy") as git:
        assert git.content("doc", git.versions("doc")[-1].version) == "alpha"
        assert "doc@theirs" in git.paths()
    for choice, manual, want in (
        ("theirs", None, "beta"),
        ("manual", "typed", "typed"),
    ):
        plan.resolve("doc:doc", choice, manual=manual)
        out = tmp_path / f"{choice}.kepy"
        _apply(plan, [one, two], out)
        with KepyGit(out) as git:
            text = git.content("doc", git.versions("doc")[-1].version)
        assert text == want
