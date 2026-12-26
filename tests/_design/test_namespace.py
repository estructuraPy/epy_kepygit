"""The namespace contract of the project store."""

from __future__ import annotations

import sqlite3

import pytest

from epy_kepygit import KepyGit, NamespaceError, ProjectStore

AUTHOR = "Test Author"


def big(tag: str) -> dict:
    """Return a record long enough to count as shared data."""
    return {"nodes": [[tag, i, i * 2.5] for i in range(30)]}


def store(path, library="epy_concrete", author=AUTHOR) -> ProjectStore:
    return ProjectStore(path, library=library, author=author)


def test_a_library_writes_its_namespace_and_others_read_it(tmp_path):
    db = tmp_path / "p.kepy"
    with store(db, "epy_analysis") as analysis:
        first = analysis.write("model", big("a"))
        second = analysis.write("model", big("b"))
        again = analysis.write("model", big("b"))
    assert (first.version, second.version, again.version) == (1, 2, 2)
    assert second.author == AUTHOR
    with ProjectStore(db, library="epy_concrete") as reader:
        assert reader.read("epy_analysis/model") == big("b")
        assert reader.read("epy_analysis/model", 1) == big("a")
        assert reader.paths() == ["epy_analysis/model"]
        assert reader.paths("epy_concrete") == []
        assert len(reader.versions("epy_analysis/model")) == 2
        assert "b" in reader.diff("epy_analysis/model", 1, 2)
        with pytest.raises(KeyError, match="not stored"):
            reader.read("epy_analysis/loads")
        with pytest.raises(ValueError, match="author"):
            reader.write("design", {"a": 1})


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("epy_analysis/model", "namespace of epy_analysis"),
        ("epy_concrete/design", "relative"),
        ("../x", "not a document name"),
        ("a//b", "not a document name"),
    ],
)
def test_a_bad_or_foreign_name_is_refused(tmp_path, name, message):
    with (
        store(tmp_path / "p.kepy") as own,
        pytest.raises(NamespaceError, match=message),
    ):
        own.write(name, {"a": 1})


def test_a_library_name_is_checked(tmp_path):
    with pytest.raises(NamespaceError, match="not a library namespace"):
        store(tmp_path / "p.kepy", "concrete")


def test_the_plain_store_cannot_write_into_a_namespace(tmp_path):
    with (
        KepyGit(tmp_path / "p.kepy") as git,
        pytest.raises(NamespaceError, match="ProjectStore"),
    ):
        git.commit("epy_analysis/model", "x", author=AUTHOR)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"a": (1, 2)}, r"a \(builtins.tuple\)"),
        ({"a": [object()]}, r"a\[0\] \(builtins.object\)"),
        ({"a": float("nan")}, "a is nan"),
        ({1: "x"}, "non-str key"),
        (set(), "the value"),
    ],
)
def test_only_plain_data_is_stored(tmp_path, value, message):
    with store(tmp_path / "p.kepy") as own:
        with pytest.raises(TypeError, match=message):
            own.write("design", value)
        assert own.paths() == []


def test_shared_data_is_referenced_not_copied(tmp_path):
    db = tmp_path / "p.kepy"
    with store(db, "epy_analysis") as analysis:
        analysis.write("model", big("a"))
    with store(db) as concrete:
        with pytest.raises(NamespaceError, match="copy of epy_analysis"):
            concrete.write("design", big("a"))
        with pytest.raises(NamespaceError, match=r"design.model is a copy"):
            concrete.write("design", {"model": big("a")})
        ref = concrete.reference("epy_analysis/model")
        concrete.write("design", {"model": ref, "beams": [ref, 1, None]})
        stored = concrete.read("epy_concrete/design")
        assert stored["model"] == ref
        assert concrete.resolve(stored) == {
            "model": big("a"),
            "beams": [big("a"), 1, None],
        }
        # A short identical value is not shared data.
        concrete.write("flags", {"ok": True})
    with store(db, "epy_steel") as steel:
        steel.write("flags", {"ok": True})
    # The reference pins the content, not the latest version.
    with store(db, "epy_analysis") as analysis:
        analysis.write("model", big("b"))
    with store(db) as concrete:
        assert concrete.resolve(ref) == big("a")
        old = concrete.reference("epy_analysis/model", 1)
        assert old == ref
        with pytest.raises(KeyError, match="no such version"):
            concrete.reference("epy_analysis/model", 9)


def test_broken_references_are_refused(tmp_path):
    with store(tmp_path / "p.kepy") as own:
        with pytest.raises(NamespaceError, match="dangling"):
            own.write("d", {"kepy_ref": "epy_analysis/model", "sha256": "0"})
        with pytest.raises(NamespaceError, match="exactly"):
            own.write("d", [{"kepy_ref": "epy_analysis/model"}])
        assert own.paths() == []


def test_write_many_is_all_or_nothing(tmp_path):
    db = tmp_path / "p.kepy"
    with store(db) as own:
        with pytest.raises(NamespaceError):
            own.write_many(
                {"a": {"x": 1}, "b": {"kepy_ref": "n/o", "sha256": "0"}}
            )
        assert own.paths() == []
        made = own.write_many({"a": {"x": 1}, "b": [2]})
        assert [v.version for v in made.values()] == [1, 1]


def test_restore_appends_and_a_joined_connection_is_not_committed(tmp_path):
    db = tmp_path / "p.kepy"
    with store(db) as own:
        own.write("a", [1])
        own.write("a", [2])
        assert own.restore("a", 1).version == 3
        assert own.read("epy_concrete/a") == [1]
    conn = sqlite3.connect(db)
    with store(conn) as joined:
        joined.write("a", [9])
        with pytest.raises(NamespaceError):
            joined.write("b", {"kepy_ref": "n/o", "sha256": "0"})
    conn.rollback()
    conn.close()
    with store(db) as own:
        assert own.read("epy_concrete/a") == [1]


def test_assets_are_kept_once_and_referenced(tmp_path):
    db = tmp_path / "p.kepy"
    data = b"\x89PNG figure"
    with store(db) as own:
        own.write("note", [1])
        own.put_asset("fig", data, "image/png")
        assert own.read_asset("epy_concrete/fig") == data
        with pytest.raises(TypeError, match="bytes"):
            own.put_asset("bad", "text", "text/plain")
        with pytest.raises(KeyError, match="not an asset"):
            own.read_asset("epy_concrete/note")
    with store(db, "epy_reports") as reports:
        with pytest.raises(NamespaceError, match="copy of epy_concrete/fig"):
            reports.put_asset("fig", data, "image/png")
        reports.write("cover", reports.reference("epy_concrete/fig"))
        assert reports.read_asset("epy_reports/cover") == data
    with store(db) as own:
        digest = own.read("epy_concrete/fig")["kepy_asset"]
    with KepyGit(db) as git:
        assert [held for held, _ in git.assets()] == [digest]
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM kepy_assets")
    conn.commit()
    conn.close()
    with store(db) as own, pytest.raises(KeyError, match="missing"):
        own.read_asset("epy_concrete/fig")


def test_a_packaged_history_is_replayed_once(tmp_path):
    with KepyGit(tmp_path / "p.kepy") as git:
        assert list(git.assets()) == []
        made = git.replay("epy_analysis/model", [("a", "x"), ("b", "y")])
        assert [(v.version, v.author) for v in made] == [(1, "x"), (2, "y")]
        with pytest.raises(ValueError, match="already has versions"):
            git.replay("epy_analysis/model", [("c", "z")])
