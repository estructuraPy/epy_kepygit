"""Tests of ``epy_kepygit.epy_suite_connect._adapters._standards``."""

from __future__ import annotations

import pytest

from epy_kepygit import epy_suite_connect as door
from epy_kepygit.epy_suite_connect._adapters import _standards

NAMES = [
    "Finding",
    "Resolved",
    "ResolvedBlock",
    "StandardChain",
    "StandardChainError",
    "StandardCycleError",
    "StandardDoor",
    "StandardGapError",
    "StandardOwnershipError",
    "StandardRecordError",
    "StandardSupersedesError",
    "StandardUnreachableError",
    "load_standard_record",
    "validate_standard",
]


def test_the_adapter_publishes_exactly_the_standards_names():
    assert sorted(_standards.__all__) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_each_name_is_on_the_door_as_the_same_object(name):
    assert getattr(door, name) is getattr(_standards, name)
    assert name in door.__all__


def test_the_door_can_hand_a_chain_to_a_peer_as_its_own_door():
    # the door of this library satisfies the StandardDoor protocol itself
    assert callable(door.list_config) and callable(door.read_config)
    assert door.__name__ == "epy_kepygit.epy_suite_connect"
