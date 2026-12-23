"""Orchestration of the standard envelope validator and the ``complement_with`` resolver.

Pure delegation to the ``_core`` implementations; the door and the public API wrap these names.
"""

from __future__ import annotations

from epy_kepygit._core._standard_chain import (
    Resolved,
    ResolvedBlock,
    StandardChain,
    StandardChainError,
    StandardCycleError,
    StandardDoor,
    StandardGapError,
    StandardOwnershipError,
    StandardSupersedesError,
    StandardUnreachableError,
)
from epy_kepygit._core._standard_envelope import (
    Finding,
    StandardRecordError,
    load_standard_record,
    validate_standard,
)

__all__ = [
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
