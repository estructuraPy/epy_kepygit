"""A reconciled project keeps its assets and every referenced content."""

from __future__ import annotations

import json
import shutil

from epy_kepygit import (
    KepyGit,
    ProjectStore,
    apply_plan,
    build_plan,
    declare_project,
)
from epy_kepygit._design._namespace_merge import carry_namespaces
from epy_kepygit._design._reader import read_side

AUTHOR = "Test Author"


def store(path, library) -> ProjectStore:
    return ProjectStore(path, library=library, author=AUTHOR)


def test_reconciliation_carries_assets_and_namespaced_documents(tmp_path):
    base = tmp_path / "base.kepy"
    with store(base, "epy_analysis") as analysis:
        analysis.write("model", {"v": 1})
    declare_project(base)
    mine, theirs = tmp_path / "mine.kepy", tmp_path / "theirs.kepy"
    shutil.copyfile(base, mine)
    shutil.copyfile(base, theirs)
    with store(mine, "epy_analysis") as analysis:
        analysis.write("loads", {"q": 2})
    with store(theirs, "epy_reports") as reports:
        reports.put_asset("fig", b"figure", "image/png")
    plan = build_plan([mine, theirs])
    out = tmp_path / "out.kepy"
    apply_plan(plan, [mine, theirs], out, reconciled_by=AUTHOR)
    with ProjectStore(out, library="epy_reports") as reader:
        assert reader.read("epy_analysis/loads") == {"q": 2}
        assert reader.read_asset("epy_reports/fig") == b"figure"


def test_a_referenced_content_a_merge_dropped_is_appended(tmp_path):
    side_path = tmp_path / "side.kepy"
    with store(side_path, "epy_analysis") as analysis:
        analysis.write("model", {"v": 1})
    merged = tmp_path / "merged.kepy"
    with store(merged, "epy_analysis") as analysis:
        analysis.write("model", {"v": 2})
    # ``merged`` holds a reference to the content only ``side`` still has.
    shutil.copyfile(side_path, tmp_path / "probe.kepy")
    with store(tmp_path / "probe.kepy", "epy_concrete") as concrete:
        ref = concrete.reference("epy_analysis/model")
    with ProjectStore(merged, library="epy_concrete", author=AUTHOR) as own:
        own._git.append(
            "epy_concrete/design",
            json.dumps({"model": ref}),
            author=AUTHOR,
        )
        own._git.append(
            "epy_concrete/lost",
            '{"kepy_ref": "epy_analysis/gone", "sha256": "0"}',
            author=AUTHOR,
        )
        own._conn.commit()
    with KepyGit(merged) as git:
        git.commit("notes", "a document outside every namespace", author="a")
    carry_namespaces(
        merged,
        [read_side(merged, "a"), read_side(side_path, "b")],
        AUTHOR,
    )
    with ProjectStore(merged, library="epy_concrete") as reader:
        design = reader.read("epy_concrete/design")
        assert reader.resolve(design) == {"model": {"v": 1}}
        assert any(".ref-" in path for path in reader.paths("epy_analysis"))
