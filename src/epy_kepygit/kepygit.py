"""The one public API module of epy_kepygit.

Mini-git versioning and line diffs over a kepy store: :class:`KepyGit`
commits, restores and diffs documents, :class:`Version` describes one
version, and :func:`diff_text` diffs two plain texts.

Reconciliation joins two or more versions of one project into ONE new
file: :func:`find_project_versions` / :func:`find_sync_conflicts` locate
the versions in a folder, :func:`build_plan` lists the clashes,
:meth:`ReconcilePlan.resolve` / :meth:`ReconcilePlan.apply_policy` take
the user's decisions, :func:`apply_plan` writes and verifies the result.

Libraries share one project store through :class:`ProjectStore`: each
writes only its own namespace, shared records are stored once and referenced,
every write is a version of plain data and binaries are kept once by hash.

Inside a value that holds plain data only the paths that really clash
are clashes (``state:<key>/<path>``), records of lists are matched by the
id fields a project declares (:func:`read_project_settings`), documents
merge block by block, :class:`RolePolicy` lets each declared role win on
what it owns, and :meth:`ReconcilePlan.to_report` prints it all.
"""

from __future__ import annotations

from epy_kepygit._core._criteria import (
    CRITERIA_CATEGORY,
    CriteriaError,
    CriteriaSet,
    Criterion,
    validate_criteria_set,
)
from epy_kepygit._core._emit import dumps_compact
from epy_kepygit._core._namespace_rules import NamespaceError
from epy_kepygit._core._paths import (
    AbsolutePathError,
    portable_path,
    resolve_portable_path,
)
from epy_kepygit._core._public_pickle import (
    kepy_pickle_dumps,
    kepy_pickle_loads,
)
from epy_kepygit._core._settings_views import (
    load_settings,
    load_settings_record,
    require,
)
from epy_kepygit._core._text import diff_text
from epy_kepygit._design._audit import read_audit
from epy_kepygit._design._config import (
    ConfigEntryError,
    ConfigStore,
    clear_config_caches,
    config_catalogue,
    config_categories,
    config_schema,
    dumps_epyson,
    list_config,
    read_config,
    read_epyson,
    remove_config,
    reset_config,
    set_config_value,
    user_config_home,
    write_config,
    write_epyson,
)
from epy_kepygit._design._engine import build_plan, order_sides
from epy_kepygit._design._errors import (
    DifferentProjectError,
    ForeignTableError,
    InputChangedError,
    InvalidResolutionError,
    KepyReconcileError,
    NoSharedIdentityError,
    NotEnoughVersionsError,
    OutputExistsError,
    ProjectSettingsError,
    StoreBusyError,
    StoreCorruptError,
    StoreTruncatedError,
    UnresolvedClashError,
    UnsafeStoreError,
    UnsupportedStoreError,
    VerificationError,
)
from epy_kepygit._design._history import (
    kepy_content,
    kepy_diff,
    kepy_restore,
    kepy_version_diff,
    kepy_versions,
)
from epy_kepygit._design._integrity import check_store
from epy_kepygit._design._namespace import ProjectStore
from epy_kepygit._design._path_scan import (
    PathFinding,
    find_absolute_paths,
)
from epy_kepygit._design._plan import (
    AutoTake,
    Clash,
    Policy,
    ReconcilePlan,
    Resolution,
    ResolutionPolicy,
    SideInfo,
)
from epy_kepygit._design._project import declare_project, project_identity
from epy_kepygit._design._report import report_languages
from epy_kepygit._design._roles import (
    ProjectSettings,
    Role,
    RolePolicy,
    read_project_settings,
)
from epy_kepygit._design._settings import field_declarations_key
from epy_kepygit._design._standard_records import (
    Finding,
    Resolved,
    ResolvedBlock,
    StandardChain,
    StandardChainError,
    StandardCycleError,
    StandardDoor,
    StandardGapError,
    StandardOwnershipError,
    StandardRecordError,
    StandardSupersedesError,
    StandardUnreachableError,
    load_standard_record,
    validate_standard,
)
from epy_kepygit._design._store import KepyGit, Version
from epy_kepygit._design._sync import (
    ScanResult,
    VersionGroup,
    find_project_versions,
    find_sync_conflicts,
)
from epy_kepygit._design._writer import (
    ReconcileResult,
    apply_plan,
    verify_reconciled,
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
    "ConfigEntryError",
    "ConfigStore",
    "CRITERIA_CATEGORY",
    "CriteriaError",
    "CriteriaSet",
    "Criterion",
    "validate_criteria_set",
    "clear_config_caches",
    "config_catalogue",
    "config_categories",
    "config_schema",
    "dumps_epyson",
    "list_config",
    "load_settings",
    "load_settings_record",
    "read_config",
    "read_epyson",
    "remove_config",
    "require",
    "reset_config",
    "set_config_value",
    "user_config_home",
    "write_config",
    "write_epyson",
    "AutoTake",
    "Clash",
    "DifferentProjectError",
    "ForeignTableError",
    "InputChangedError",
    "InvalidResolutionError",
    "KepyGit",
    "KepyReconcileError",
    "NoSharedIdentityError",
    "AbsolutePathError",
    "PathFinding",
    "find_absolute_paths",
    "portable_path",
    "resolve_portable_path",
    "NamespaceError",
    "NotEnoughVersionsError",
    "OutputExistsError",
    "Policy",
    "ProjectSettings",
    "ProjectSettingsError",
    "ProjectStore",
    "ReconcilePlan",
    "ReconcileResult",
    "Resolution",
    "ResolutionPolicy",
    "Role",
    "RolePolicy",
    "ScanResult",
    "SideInfo",
    "StoreBusyError",
    "StoreCorruptError",
    "StoreTruncatedError",
    "UnresolvedClashError",
    "UnsafeStoreError",
    "UnsupportedStoreError",
    "VerificationError",
    "Version",
    "VersionGroup",
    "apply_plan",
    "build_plan",
    "check_store",
    "declare_project",
    "diff_text",
    "kepy_content",
    "kepy_diff",
    "kepy_restore",
    "kepy_version_diff",
    "kepy_versions",
    "find_project_versions",
    "find_sync_conflicts",
    "order_sides",
    "dumps_compact",
    "kepy_pickle_dumps",
    "kepy_pickle_loads",
    "field_declarations_key",
    "project_identity",
    "read_audit",
    "read_project_settings",
    "report_languages",
    "verify_reconciled",
]
