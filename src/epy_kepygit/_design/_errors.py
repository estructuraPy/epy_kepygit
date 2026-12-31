"""Named errors of the reconciliation of kepy versions."""

from __future__ import annotations

__all__ = [
    "DifferentProjectError",
    "ForeignTableError",
    "InputChangedError",
    "InvalidResolutionError",
    "KepyReconcileError",
    "NoSharedIdentityError",
    "NotEnoughVersionsError",
    "OutputExistsError",
    "ProjectSettingsError",
    "StoreBusyError",
    "StoreCorruptError",
    "StoreTruncatedError",
    "UnresolvedClashError",
    "UnsafeStoreError",
    "UnsupportedStoreError",
    "VerificationError",
]


class KepyReconcileError(Exception):
    """Base class of every reconciliation refusal."""


class UnsafeStoreError(KepyReconcileError):
    """A file is not safe to read as a finished store."""


class StoreBusyError(UnsafeStoreError):
    """Another process is writing the file (or it changed while read)."""


class StoreTruncatedError(UnsafeStoreError):
    """The file is shorter than its own header says (partial sync)."""


class StoreCorruptError(UnsafeStoreError):
    """The file fails SQLite's integrity check."""


class UnsupportedStoreError(UnsafeStoreError):
    """The file is not a kepy store this library reads."""


class NotEnoughVersionsError(KepyReconcileError):
    """Fewer than two distinct files were given."""


class DifferentProjectError(KepyReconcileError):
    """The files record different project identities."""


class NoSharedIdentityError(KepyReconcileError):
    """No identity or shared history; the user must confirm."""


class InvalidResolutionError(KepyReconcileError):
    """A resolution does not fit its clash."""


class UnresolvedClashError(KepyReconcileError):
    """A plan was applied with clashes still unresolved."""

    def __init__(self, units: list[str]) -> None:
        """Keep the unresolved unit ids."""
        super().__init__(
            f"{len(units)} unresolved clash(es): " + ", ".join(units)
        )
        self.units = units


class InputChangedError(KepyReconcileError):
    """An input file changed after the plan was built."""


class OutputExistsError(KepyReconcileError):
    """The output path exists or is one of the inputs."""


class VerificationError(KepyReconcileError):
    """The written file failed its verification."""


class ForeignTableError(KepyReconcileError):
    """A table or object of another library cannot be united."""


class ProjectSettingsError(KepyReconcileError):
    """A project's settings file is not usable as declared."""
