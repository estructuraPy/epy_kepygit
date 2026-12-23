"""The ``complement_with`` resolver: order, cycles, supersedes, peers, gaps and merging."""

from __future__ import annotations

import types
from pathlib import Path
from typing import Any

import pytest

from conftest import make_method, make_source, make_standard, put_entry
from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._standard_chain import (
    Resolved,
    ResolvedBlock,
    StandardChain,
    StandardChainError,
    StandardCycleError,
    StandardGapError,
    StandardOwnershipError,
    StandardSupersedesError,
    StandardUnreachableError,
)
from epy_kepygit._core._standard_envelope import StandardRecordError


def _door(store: ConfigStore) -> types.ModuleType:
    """A fake ``epy_suite_connect`` door: a module with only ``list_config`` and ``read_config``."""
    door = types.ModuleType(f"{store.library}.epy_suite_connect")
    door.list_config = store.list_config  # type: ignore[attr-defined]  # a fake module gets its two door callables
    door.read_config = store.read_config  # type: ignore[attr-defined]  # a fake module gets its two door callables
    return door


class World:
    """Two fake libraries, each with its own ``_config``; ``ask`` is the asking one, ``peer`` its dependency."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.ask = ConfigStore("epy_ask", tmp_path / "ask" / "_config")
        self.peer = ConfigStore("epy_peer", tmp_path / "peer" / "_config")
        for store in (self.ask, self.peer):
            monkeypatch.setenv(
                store.home_env, str(tmp_path / f"home_{store.library}")
            )

    def chain(self, with_peer: bool = True) -> StandardChain:
        peers = [_door(self.peer)] if with_peer else []
        return StandardChain("epy_ask", self.ask, peers)

    def standard(self, store: ConfigStore, stem: str, **changes: Any) -> None:
        put_entry(
            store.shipped_root,
            "_standards",
            stem,
            make_standard(stem, **changes),
        )

    def method(self, store: ConfigStore, stem: str, **changes: Any) -> None:
        put_entry(
            store.shipped_root, "_methods", stem, make_method(stem, **changes)
        )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def _limits(value: float, stem: str, **extra: Any) -> dict[str, Any]:
    return {"max": value, "source": make_source(stem), **extra}


def test_a_value_the_asked_standard_prints_is_hop_zero(world: World) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    got = world.chain().value("2001aa", "limits", "max")
    assert got == Resolved(
        5.0,
        make_source("2001aa"),
        "2001aa",
        "epy_ask",
        "_standards",
        0,
        ("2001aa",),
    )
    assert world.chain().record("2001aa")["standard_id"] == "2001aa"


def test_a_gap_is_filled_from_the_next_standard_with_hop_and_path(
    world: World,
) -> None:
    world.standard(
        world.ask,
        "2001aa",
        complement_with=["2002bb"],
        limits=None,
        needs_source={"limits": "ACME 2001 delegates the limits to ACME 2002"},
    )
    world.standard(world.ask, "2002bb", limits=_limits(7.0, "2002bb"))
    got = world.chain().value("2001aa", "limits", "max")
    assert (got.value, got.supplied_by, got.hop, got.path) == (
        7.0,
        "2002bb",
        1,
        ("2001aa", "2002bb"),
    )
    assert got.source["cite_key"] == "2002bb"


def test_the_walk_is_breadth_first_and_a_diamond_is_not_a_cycle(
    world: World,
) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2001aa",
        complement_with=["2002bb", "2003cc"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(
        ask,
        "2002bb",
        complement_with=["2004dd"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(
        ask,
        "2003cc",
        complement_with=["2004dd"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(ask, "2004dd", limits=_limits(9.0, "2004dd"))
    chain = world.chain()
    assert chain.chain("2001aa", "limits") == (
        "2001aa",
        "2002bb",
        "2003cc",
        "2004dd",
    )
    got = chain.value("2001aa", "limits", "max")
    assert (got.supplied_by, got.hop, got.path) == (
        "2004dd",
        2,
        ("2001aa", "2002bb", "2004dd"),
    )


def test_the_first_declared_complement_wins_over_a_deeper_one(
    world: World,
) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2001aa",
        complement_with=["2002bb", "2003cc"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(
        ask,
        "2002bb",
        complement_with=["2004dd"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(ask, "2003cc", limits=_limits(3.0, "2003cc"))
    world.standard(ask, "2004dd", limits=_limits(4.0, "2004dd"))
    assert (
        world.chain().value("2001aa", "limits", "max").supplied_by == "2003cc"
    )


def test_a_cross_library_peer_is_reached_only_through_its_door(
    world: World,
) -> None:
    world.standard(
        world.ask,
        "2001aa",
        complement_with=["2005ee"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(world.peer, "2005ee", limits=_limits(8.0, "2005ee"))
    got = world.chain().value("2001aa", "limits", "max")
    assert (got.value, got.library, got.hop) == (8.0, "epy_peer", 1)
    # without the door dependency the target is unreachable, by name
    with pytest.raises(StandardUnreachableError, match="2005ee.*epy_ask"):
        world.chain(with_peer=False).value("2001aa", "limits", "max")


def test_the_asked_standard_may_live_only_in_a_peer_and_still_be_hop_zero(
    world: World,
) -> None:
    world.standard(world.peer, "2006ff", limits=_limits(2.0, "2006ff"))
    got = world.chain().value("2006ff", "limits", "max")
    assert (got.library, got.hop, got.path) == ("epy_peer", 0, ("2006ff",))
    with pytest.raises(StandardUnreachableError, match="2006ff"):
        world.chain(with_peer=False).value("2006ff", "limits", "max")


def test_the_complement_list_is_the_asking_librarys_never_the_holders(
    world: World,
) -> None:
    # the peer's slice names a complement the asking library did not declare: it is ignored
    world.standard(
        world.peer,
        "2006ff",
        complement_with=["2007gg"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(world.peer, "2007gg", limits=_limits(1.0, "2007gg"))
    with pytest.raises(StandardGapError, match="2006ff"):
        world.chain().value("2006ff", "limits", "max")


def test_null_plus_needs_source_reasons_come_back_in_the_gap_error(
    world: World,
) -> None:
    world.standard(
        world.ask,
        "2001aa",
        complement_with=["2002bb"],
        limits=None,
        needs_source={
            "limits": "load factors are delegated to a document not on file"
        },
    )
    world.standard(
        world.ask,
        "2002bb",
        limits={
            "max": None,
            "needs_source": {"max": "the second edition also leaves it open"},
            "source": make_source("2002bb"),
        },
    )
    with pytest.raises(StandardGapError) as caught:
        world.chain().value("2001aa", "limits", "max")
    message = str(caught.value)
    assert (
        "not on file" in message
        and "second edition" in message
        and "['2001aa', '2002bb']" in message
    )
    with pytest.raises(StandardGapError, match="no reason was recorded"):
        world.chain().value("2001aa", "absent", "x")


def test_a_path_that_runs_into_a_value_is_unprinted(world: World) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    with pytest.raises(StandardGapError):
        world.chain().value("2001aa", "limits", "max", "deeper")


def test_a_cycle_is_refused_by_name_with_its_route(world: World) -> None:
    ask = world.ask
    world.standard(ask, "2001aa", complement_with=["2002bb"])
    world.standard(ask, "2002bb", complement_with=["2001aa"])
    with pytest.raises(StandardCycleError, match="2001aa -> 2002bb -> 2001aa"):
        world.chain().value("2001aa", "limits", "max")


def test_a_cycle_off_the_first_path_is_found_too(world: World) -> None:
    ask = world.ask
    world.standard(ask, "2001aa", complement_with=["2002bb", "2003cc"])
    world.standard(ask, "2002bb", complement_with=["2003cc"])
    world.standard(ask, "2003cc", complement_with=["2002bb"])
    with pytest.raises(StandardCycleError, match="2002bb -> 2003cc -> 2002bb"):
        world.chain().chain("2001aa", "limits")


def test_a_chain_never_goes_back_to_an_edition_it_supersedes(
    world: World,
) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2020new",
        supersedes=["2010mid", "2005x"],
        complement_with=["2000old"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(ask, "2010mid", supersedes=["2000old"])
    world.standard(ask, "2005x", supersedes=["2000old"])
    world.standard(ask, "2000old", limits=_limits(1.0, "2000old"))
    world.method(
        world.peer,
        "2020new",
        limits=None,
        needs_source={"limits": "not in it"},
    )
    with pytest.raises(StandardSupersedesError, match="2000old"):
        world.chain().value("2020new", "limits", "max")
    # the old edition complemented by the new one is the allowed direction
    world.standard(
        ask,
        "2000old",
        complement_with=["2020new"],
        limits=None,
        needs_source={"limits": "withdrawn"},
    )
    world.standard(
        ask, "2020new", supersedes=["2010mid"], limits=_limits(6.0, "2020new")
    )
    ask.clear_caches()
    assert (
        world.chain().value("2000old", "limits", "max").supplied_by
        == "2020new"
    )


def test_a_direct_supersedes_clash_is_refused_at_the_record_by_rule_id(
    world: World,
) -> None:
    world.standard(
        world.ask,
        "2020new",
        supersedes=["2000old"],
        complement_with=["2000old"],
    )
    with pytest.raises(StandardRecordError, match="SC010"):
        world.chain().value("2020new", "limits", "max")


def test_the_supersedes_closure_reads_the_peers_slices_too(
    world: World,
) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2020new",
        supersedes=["2010mid"],
        complement_with=["2000old"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(world.peer, "2010mid", supersedes=["2000old"])
    world.standard(ask, "2000old", limits=_limits(1.0, "2000old"))
    with pytest.raises(StandardSupersedesError):
        world.chain().value("2020new", "limits", "max")


def test_two_libraries_holding_one_block_are_refused(world: World) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    world.standard(world.peer, "2001aa", limits=_limits(6.0, "2001aa"))
    with pytest.raises(
        StandardOwnershipError, match="epy_ask _standards.*epy_peer _standards"
    ):
        world.chain().value("2001aa", "limits", "max")


def test_slices_of_one_cite_key_with_different_blocks_are_the_norm_as_a_union(
    world: World,
) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    world.standard(
        world.peer,
        "2001aa",
        limits=None,
        needs_source={"limits": "held by the other library"},
        loads={"dead": 2.5, "source": make_source("2001aa")},
    )
    chain = world.chain()
    assert chain.value("2001aa", "limits", "max").library == "epy_ask"
    assert chain.value("2001aa", "loads", "dead").library == "epy_peer"


def test_a_book_in_methods_complements_a_standard(world: World) -> None:
    world.standard(
        world.ask,
        "2001aa",
        complement_with=["2019das"],
        limits=None,
        needs_source={"limits": "the code accepts a textbook value"},
    )
    world.method(world.ask, "2019das", limits=_limits(11.0, "2019das"))
    got = world.chain().value("2001aa", "limits", "max")
    assert (got.category, got.supplied_by, got.value) == (
        "_methods",
        "2019das",
        11.0,
    )


def test_a_block_can_carry_its_own_complement_list(world: World) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2001aa",
        complement_with=["2002bb"],
        limits={
            "max": None,
            "needs_source": {"max": "gap"},
            "complement_with": ["2003cc"],
            "source": make_source("2001aa"),
        },
        other=None,
        needs_source={"other": "gap"},
    )
    world.standard(
        ask,
        "2002bb",
        limits=_limits(2.0, "2002bb"),
        other={"v": 2, "source": make_source("2002bb")},
    )
    world.standard(ask, "2003cc", limits=_limits(3.0, "2003cc"))
    chain = world.chain()
    assert chain.value("2001aa", "limits", "max").supplied_by == "2003cc"
    assert chain.value("2001aa", "other", "v").supplied_by == "2002bb"


def test_block_fills_missing_keys_from_the_chain_and_keeps_each_leafs_source(
    world: World,
) -> None:
    ask = world.ask
    printed = {
        "a": 1.0,
        "nested": {"x": 1, "y": None, "needs_source": {"y": "not printed"}},
        "table": [1, 2, 3],
        "b": None,
        "needs_source": {"b": "not printed"},
        "source": make_source("2001aa", covers=["a", "b", "nested", "table"]),
    }
    world.standard(ask, "2001aa", complement_with=["2002bb"], blk=printed)
    world.standard(
        ask,
        "2002bb",
        blk={
            "a": 99.0,
            "b": 2.0,
            "table": [9],
            "nested": {"x": 9, "y": 8, "z": 7},
            "extra": {"w": 5},
            "source": make_source("2002bb"),
        },
    )
    got = world.chain().block("2001aa", "blk")
    assert isinstance(got, ResolvedBlock)
    assert got.data == {
        "a": 1.0,
        "b": 2.0,
        "table": [1, 2, 3],
        "nested": {"x": 1, "y": 8, "z": 7},
        "extra": {"w": 5},
    }
    assert (
        got.leaves[("a",)].supplied_by == "2001aa"
        and got.leaves[("a",)].hop == 0
    )
    assert (
        got.leaves[("b",)].supplied_by == "2002bb"
        and got.leaves[("b",)].hop == 1
    )
    assert got.leaves[("nested", "y")].source["cite_key"] == "2002bb"
    assert got.leaves[("nested", "x")].source["cite_key"] == "2001aa"
    assert got.leaves[("table",)].value == [1, 2, 3]
    assert set(got.leaves) == {
        ("a",),
        ("b",),
        ("table",),
        ("nested", "x"),
        ("nested", "y"),
        ("nested", "z"),
        ("extra", "w"),
    }


def test_block_at_a_sub_path_is_relative_to_that_object(world: World) -> None:
    world.standard(
        world.ask,
        "2001aa",
        blk={"inner": {"v": 1}, "source": make_source("2001aa")},
    )
    got = world.chain().block("2001aa", "blk", "inner")
    assert got.data == {"v": 1} and got.leaves[("v",)].hop == 0
    assert got.leaves[("v",)].source["cite_key"] == "2001aa"


def test_block_refuses_a_gap_a_value_and_disagreeing_shapes(
    world: World,
) -> None:
    ask = world.ask
    world.standard(
        ask,
        "2001aa",
        complement_with=["2002bb"],
        blk={"a": {"v": 1}, "source": make_source("2001aa")},
        none=None,
        needs_source={"none": "gap"},
    )
    world.standard(
        ask,
        "2002bb",
        blk={"a": 5, "source": make_source("2002bb")},
        none=None,
        needs_source={"none": "gap"},
    )
    chain = world.chain()
    with pytest.raises(StandardChainError, match="disagree"):
        chain.block("2001aa", "blk")
    with pytest.raises(StandardGapError):
        chain.block("2001aa", "none")
    with pytest.raises(StandardChainError, match="as a value, not an object"):
        chain.block("2001aa", "blk", "a", "v")
    ask.clear_caches()
    world.standard(
        ask,
        "2001aa",
        complement_with=["2002bb"],
        blk={"a": 5, "source": make_source("2001aa")},
    )
    world.standard(
        ask, "2002bb", blk={"a": {"v": 1}, "source": make_source("2002bb")}
    )
    with pytest.raises(StandardChainError, match="disagree"):
        chain.block("2001aa", "blk")


def test_value_refuses_an_object_and_a_bad_path(world: World) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    chain = world.chain()
    with pytest.raises(
        StandardChainError, match="use block|read it with block"
    ):
        chain.value("2001aa", "limits")
    with pytest.raises(ValueError, match="at least one"):
        chain.value("2001aa")
    with pytest.raises(ValueError, match="non-empty"):
        chain.block("2001aa", "")
    with pytest.raises(ValueError, match="StandardChain"):
        StandardChain("epy_other", world.ask)


def test_a_slice_that_breaks_the_envelope_is_refused_by_rule_id_and_library(
    world: World,
) -> None:
    world.standard(
        world.ask,
        "2001aa",
        complement_with=["2002bb"],
        limits=None,
        needs_source={"limits": "gap"},
    )
    world.standard(
        world.peer, "2002bb", kind="old", limits=_limits(1.0, "2002bb")
    )
    with pytest.raises(
        StandardRecordError, match="epy_peer _standards/2002bb.*SC004"
    ):
        world.chain().value("2001aa", "limits", "max")


def test_an_unknown_cite_key_is_unreachable(world: World) -> None:
    with pytest.raises(StandardUnreachableError, match="2099nn"):
        world.chain().chain("2099nn", "limits")
    with pytest.raises(ConfigEntryError):
        world.chain().record("2099nn")


def test_the_chain_sees_user_edits_after_the_caches_are_cleared(
    world: World,
) -> None:
    world.standard(world.ask, "2001aa", limits=_limits(5.0, "2001aa"))
    chain = world.chain()
    assert chain.value("2001aa", "limits", "max").value == 5.0
    world.ask.set_config_value("_standards", "2001aa", "limits.max", 6.5)
    world.ask.clear_caches()
    assert chain.value("2001aa", "limits", "max").value == 6.5
