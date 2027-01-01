"""One discovered, user-editable view of a library's ``_config``, for any ``epy_*`` library.

A library builds ONE :class:`ConfigStore` from its name and its package's ``_config`` folder; nothing else is
written per library. The store lists no id in code:

* **Discovery.** A category is a shipped folder ``_config/<category>/`` and an entry is a ``<id>.epyson`` file in it.
  The listing is the folder scan (shipped files plus those the user added, minus those the user removed); a file is never
  opened to be listed, so one malformed file cannot break a listing. An added file is available at once; a deleted
  one makes only that entry unavailable.
* **The ``*_id`` convention.** The folder names the key: its singular plus ``_id`` (``_materials`` ->
  ``material_id``, ``_settings`` -> ``setting_id``, ``-ies`` -> ``-y``, ``_media`` -> ``medium_id``, ``_criteria`` -> ``criteria_set_id``). It is the
  FIRST key of the file and its value is the file stem. :meth:`ConfigStore.read_config` refuses a file that breaks
  it, by name; only that entry is unavailable.
* **The user overlay.** The shipped package is never written. Edits live under :meth:`ConfigStore.user_home`
  (the directory ``EPY_<LIB>_CONFIG_HOME`` names as the root itself, else ``%APPDATA%/<lib>`` on Windows, ``~/Library/Preferences/<lib>`` on macOS,
  ``$XDG_CONFIG_HOME/<lib>`` elsewhere) at the same ``<category>/<id>.epyson`` path. Over a shipped entry the user
  file is KEY-LEVEL: objects merge key by key, a table whose rows all carry an ``id`` merges row by row (a row is
  replaced by id, appended when new, and ``{"id": ..., "_removed": true}`` hides it; an EMPTY overlay table keeps
  the shipped rows and a tombstone row never appears in a result), any other value replaces, and
  the identity keys (``*_id``) are never overlaid. Without a shipped entry the user file is a complete entry the user
  added. A removed shipped entry leaves a ``<category>/<id>.removed`` tombstone.

The library's loaders read through :meth:`ConfigStore.read_file`, find files through :meth:`ConfigStore.file` and
list through :meth:`ConfigStore.glob`, so every reader of the library sees an edit, an added entry and a removal.
The writers (:meth:`ConfigStore.write_config`, :meth:`ConfigStore.set_config_value`,
:meth:`ConfigStore.reset_config`, :meth:`ConfigStore.remove_config`) are what epy_blender's interface, the
``epy_suite_connect`` door and the public API call.

The category ``_criteria`` holds engineering criteria sets: every read and write of it is validated
(:mod:`epy_kepygit._core._criteria`), and :meth:`ConfigStore.read_criterion` returns a value with its origin.
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Final

from epy_kepygit._core._criteria import (
    CRITERIA_CATEGORY,
    CriteriaError,
    CriteriaSet,
    Criterion,
    build_set,
    validate_criteria_set,
)
from epy_kepygit._core._epyson import dumps_epyson

_EPYSON: Final[str] = ".epyson"
_TOMBSTONE: Final[str] = ".removed"
_ROW_KEY: Final[str] = "id"
_ROW_REMOVED: Final[str] = "_removed"

#: The only singulars the plural rule cannot derive (``-ies`` -> ``-y`` and a trailing ``s`` are the rule).
_IRREGULAR_SINGULARS: Final[dict[str, str]] = {
    "criteria": "criteria_set",
    "media": "medium",
}

#: Sentinel of :func:`_diff`: the target adds nothing to the base.
_SAME: Final = object()


class ConfigEntryError(LookupError):
    """A configuration entry that is not available or breaks the ``*_id`` convention, refused by name."""


def id_key(category: str) -> str:
    """Return the identity key of a category folder: its singular plus ``_id`` (``_materials`` -> ``material_id``)."""
    name = category.strip("_")
    if name in _IRREGULAR_SINGULARS:
        singular = _IRREGULAR_SINGULARS[name]
    elif name.endswith("ies"):
        singular = name[:-3] + "y"
    elif name.endswith("s"):
        singular = name[:-1]
    else:
        singular = name
    return f"{singular}_id"


def _is_identity(key: str) -> bool:
    return key.endswith("_id")


def _is_row_table(value: Any) -> bool:
    """A non-empty list whose items are all objects carrying an ``id``: merged row by row."""
    return (
        bool(value)
        and isinstance(value, list)
        and all(isinstance(r, dict) and _ROW_KEY in r for r in value)
    )


def _strip_removed(value: Any) -> Any:
    """Return a copy of ``value`` without any ``{"id": ..., "_removed": true}`` row: tombstones never surface."""
    if isinstance(value, dict):
        return {key: _strip_removed(item) for key, item in value.items()}
    if isinstance(value, list):
        items = [_strip_removed(item) for item in value]
        if all(isinstance(r, dict) and _ROW_KEY in r for r in value):
            items = [
                item
                for item, row in zip(items, value, strict=True)
                if row.get(_ROW_REMOVED) is not True
            ]
        return items
    return copy.deepcopy(value)


def _merge(base: Any, overlay: Any) -> Any:
    """Return ``base`` with ``overlay`` applied (objects key by key, id-rows row by row, anything else replaces).

    An EMPTY overlay table over a table of id-rows means "no user rows": the shipped rows stay. A row is deleted only
    by its explicit ``{"id": ..., "_removed": true}`` tombstone, and no tombstone row ever appears in the result.
    """
    if isinstance(base, dict) and isinstance(overlay, dict):
        out = dict(base)
        for key, value in overlay.items():
            out[key] = (
                _merge(out[key], value)
                if key in out
                else _strip_removed(value)
            )
        return out
    if _is_row_table(base) and overlay == []:
        return copy.deepcopy(base)
    if _is_row_table(base) and _is_row_table(overlay):
        rows = [copy.deepcopy(row) for row in base]
        for row in overlay:
            ids = [r[_ROW_KEY] for r in rows]
            if row.get(_ROW_REMOVED) is True:
                rows = [r for r in rows if r[_ROW_KEY] != row[_ROW_KEY]]
            elif row[_ROW_KEY] in ids:
                rows[ids.index(row[_ROW_KEY])] = copy.deepcopy(row)
            else:
                rows.append(copy.deepcopy(row))
        return rows
    return _strip_removed(overlay)


def _diff(base: Any, target: Any, where: str) -> Any:
    """Return the overlay that turns ``base`` into ``target``, or :data:`_SAME` when they already agree.

    A key the base has and the target dropped cannot be expressed by a key-level overlay, so it is refused by name.
    """
    if isinstance(base, dict) and isinstance(target, dict):
        dropped = sorted(set(base) - set(target))
        if dropped:
            raise ValueError(
                f"{where}: keys {dropped} of the shipped entry cannot be dropped by an edit; "
                "set them to the wanted value or reset the entry."
            )
        out: dict[str, Any] = {}
        for key, value in target.items():
            change = (
                _diff(base[key], value, f"{where}.{key}")
                if key in base
                else copy.deepcopy(value)
            )
            if change is not _SAME:
                out[key] = change
        return out or _SAME
    if _is_row_table(base) and target == []:
        return [{_ROW_KEY: row[_ROW_KEY], _ROW_REMOVED: True} for row in base]
    if _is_row_table(base) and _is_row_table(target):
        shipped = {row[_ROW_KEY]: row for row in base}
        wanted = {row[_ROW_KEY] for row in target}
        rows = [
            copy.deepcopy(row)
            for row in target
            if shipped.get(row[_ROW_KEY]) != row
        ]
        rows += [
            {_ROW_KEY: rid, _ROW_REMOVED: True}
            for rid in shipped
            if rid not in wanted
        ]
        return rows or _SAME
    return _SAME if base == target else copy.deepcopy(target)


def _load_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _key_path(key: str | tuple[str, ...]) -> tuple[str, ...]:
    parts = tuple(key.split(".")) if isinstance(key, str) else tuple(key)
    if not parts or any(not part for part in parts):
        raise ValueError(
            f"a configuration key path needs non-empty parts, got {key!r}."
        )
    if _is_identity(parts[0]):
        raise ValueError(
            f"the identity key {parts[0]!r} is the file name and cannot be edited."
        )
    return parts


class ConfigStore:
    """Discovered, user-overlaid view of one library's ``_config`` (no id list in code)."""

    def __init__(self, library: str, shipped_root: Path) -> None:
        self.library = library
        self.shipped_root = Path(shipped_root).resolve()
        self.home_env = f"{library.upper()}_CONFIG_HOME"
        self._cache: dict[tuple[str, str], dict[str, Any]] = {}

    # -- where things live ---------------------------------------------------------------------------------------

    def user_home(self) -> Path:
        """Return THE user configuration root of this library (created only when an edit is written).

        ``EPY_<LIB>_CONFIG_HOME`` means exactly this one thing: the directory that IS the library's user
        configuration root. It is used as given, never joined with the library name, and the overlay lives directly
        in ``<root>/<category>/<id>.epyson``. Without the variable (or when it is empty) the root is the platform
        directory plus the library name (``%APPDATA%/<lib>``, ``~/Library/Preferences/<lib>``,
        ``$XDG_CONFIG_HOME/<lib>``), which is the same kind of root.
        """
        override = os.environ.get(self.home_env)
        if override:
            return Path(override)
        if sys.platform.startswith("win"):
            appdata = os.environ.get("APPDATA")
            root = (
                Path(appdata)
                if appdata
                else Path.home() / "AppData" / "Roaming"
            )
        elif sys.platform == "darwin":
            root = Path.home() / "Library" / "Preferences"
        else:
            root = Path(
                os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
            )
        return root / self.library

    def _relative(self, path: Path) -> Path | None:
        """``path`` relative to the shipped configuration, or None when it lies outside it."""
        try:
            return Path(path).resolve().relative_to(self.shipped_root)
        except ValueError:
            return None

    def _removed(self, relative: Path) -> bool:
        return (self.user_home() / relative).with_suffix(_TOMBSTONE).is_file()

    def file(self, path: Path) -> Path:
        """The file a shipped-config path is read from: itself, else the entry a user added at that path.

        A removed shipped entry resolves to its (absent) user path, so the caller's own refusal fires. A path
        outside ``_config`` is returned unchanged.
        """
        path = Path(path)
        relative = self._relative(path)
        if relative is None:
            return path
        if path.is_file() and not self._removed(relative):
            return path
        added = self.user_home() / relative
        return added if added.is_file() or self._removed(relative) else path

    def glob(self, directory: Path, pattern: str) -> list[Path]:
        """The files matching ``pattern`` in a shipped-config ``directory``, minus removed ones, plus user-added ones."""
        directory = Path(directory)
        shipped = sorted(directory.glob(pattern)) if directory.is_dir() else []
        relative = self._relative(directory)
        if relative is None:
            return shipped
        user_dir = self.user_home() / relative
        kept = [p for p in shipped if not self._removed(relative / p.name)]
        names = {p.name for p in shipped}
        added = (
            sorted(p for p in user_dir.glob(pattern) if p.name not in names)
            if user_dir.is_dir()
            else []
        )
        return kept + added

    def read_file(self, path: Path) -> Any:
        """Read one ``.epyson`` with the user's overlay applied when it is a shipped config file."""
        path = Path(path)
        data = _load_json(path)
        relative = self._relative(path)
        if relative is None or not isinstance(data, dict):
            return data
        overlay = self.user_home() / relative
        if not overlay.is_file():
            return data
        edits = _load_json(overlay)
        if not isinstance(edits, dict):
            raise ValueError(
                f"{overlay}: a configuration overlay must be a JSON object."
            )
        return _merge(
            data, {k: v for k, v in edits.items() if not _is_identity(k)}
        )

    # -- discovery -----------------------------------------------------------------------------------------------

    @staticmethod
    def _folders(root: Path) -> set[str]:
        if not root.is_dir():
            return set()
        return {
            p.name
            for p in root.iterdir()
            if p.is_dir()
            and p.name.startswith("_")
            and not p.name.startswith("__")
        }

    def categories(self) -> list[str]:
        """Return the category folders the library ships, sorted.

        A folder of the user's home that the library does not ship (a
        private copy, a backup) is not a category: it is never listed.
        """
        return sorted(self._folders(self.shipped_root))

    def list_config(self, category: str) -> list[str]:
        """Return the ids available in a category now (folder scan only; no file is opened)."""
        shipped = self.shipped_root / category
        user = self.user_home() / category
        ids = (
            {p.stem for p in shipped.glob(f"*{_EPYSON}")}
            if shipped.is_dir()
            else set()
        )
        if user.is_dir():
            ids |= {p.stem for p in user.glob(f"*{_EPYSON}")}
            ids -= {p.stem for p in user.glob(f"*{_TOMBSTONE}")}
        return sorted(ids)

    def catalogue(self) -> dict[str, list[str]]:
        """Return ``{category: [id, ...]}`` for every category, both sorted."""
        return {
            category: self.list_config(category)
            for category in self.categories()
        }

    def _refuse(self, category: str, config_id: str) -> ConfigEntryError:
        return ConfigEntryError(
            f"{self.library}: configuration entry {category}/{config_id} is not available. "
            f"Available in {category!r}: {self.list_config(category)}"
        )

    def _shipped(self, category: str, config_id: str) -> Path:
        return self.shipped_root / category / f"{config_id}{_EPYSON}"

    def _user(self, category: str, config_id: str) -> Path:
        return self.user_home() / category / f"{config_id}{_EPYSON}"

    def config_path(self, category: str, config_id: str) -> Path:
        """Return the file an available entry is read from: the shipped one, else the one the user added."""
        if config_id not in self.list_config(category):
            raise self._refuse(category, config_id)
        shipped = self._shipped(category, config_id)
        return (
            shipped if shipped.is_file() else self._user(category, config_id)
        )

    # -- reading -------------------------------------------------------------------------------------------------

    def _check_convention(
        self, category: str, config_id: str, document: Any
    ) -> None:
        key = id_key(category)
        if not isinstance(document, dict):
            raise ConfigEntryError(
                f"{self.library} {category}/{config_id}{_EPYSON} must hold a JSON object."
            )
        first = next(iter(document), None)
        if first != key or document[key] != config_id:
            found = (
                "nothing" if first is None else f"{first}={document[first]!r}"
            )
            raise ConfigEntryError(
                f"{self.library} {category}/{config_id}{_EPYSON} must start with {key}={config_id!r}; found {found}."
            )

    def read_config(self, category: str, config_id: str) -> dict[str, Any]:
        """Return the effective document of one entry (shipped plus overlay, or the user's own); refuse by name."""
        cached = self._cache.get((category, config_id))
        if cached is None:
            path = self.config_path(category, config_id)
            try:
                raw = _load_json(path)
            except json.JSONDecodeError as exc:
                raise ConfigEntryError(
                    f"{self.library} {category}/{config_id}{_EPYSON} is not valid JSON: {exc}"
                ) from exc
            self._check_convention(category, config_id, raw)
            cached = self.read_file(path)
            if category == CRITERIA_CATEGORY:
                self._check_criteria(
                    config_id, cached, self._overlay(config_id)
                )
            self._cache[(category, config_id)] = cached
        return copy.deepcopy(cached)

    # -- engineering criteria ------------------------------------------------------------------------------------

    def _overlay(self, set_id: str) -> dict[str, Any] | None:
        """The user's file over a SHIPPED criteria set, if any."""
        target = self._user(CRITERIA_CATEGORY, set_id)
        if not (
            self._shipped(CRITERIA_CATEGORY, set_id).is_file()
            and target.is_file()
        ):
            return None
        return _load_json(target)

    def _check_criteria(
        self, set_id: str, effective: Any, overlay: dict[str, Any] | None
    ) -> None:
        shipped = self._shipped(CRITERIA_CATEGORY, set_id)
        validate_criteria_set(
            effective,
            f"{self.library} {CRITERIA_CATEGORY}/{set_id}{_EPYSON}",
            _load_json(shipped) if shipped.is_file() else None,
            overlay,
        )

    def read_criteria_set(self, set_id: str) -> CriteriaSet:
        """Return one effective criteria set, validated, with the origin of every value and the content hash."""
        document = self.read_config(CRITERIA_CATEGORY, set_id)
        overlay = self._overlay(set_id)
        if not self._shipped(CRITERIA_CATEGORY, set_id).is_file():
            mine, edited = frozenset(document["criteria"]), True
        else:
            changes = (overlay or {}).get("criteria", {})
            mine = frozenset(
                name for name, change in changes.items() if "value" in change
            )
            edited = overlay is not None
        return build_set(set_id, document, mine, edited)

    def read_criterion(self, set_id: str, name: str) -> Criterion:
        """Return one criterion of a set with its origin; refuse by name, listing the sets that hold it."""
        criteria = self.read_criteria_set(set_id).criteria
        if name not in criteria:
            raise CriteriaError(
                f"{self.library}: the criteria set {set_id!r} does not hold {name!r}. "
                f"Sets that hold it: {self.criteria_sets_holding(name)}"
            )
        return criteria[name]

    def criteria_sets_holding(self, name: str) -> list[str]:
        """Return the ids of the sets whose ``criteria`` name ``name`` (the sets are not validated here)."""
        holding: list[str] = []
        for set_id in self.list_config(CRITERIA_CATEGORY):
            document = self.read_file(
                self.config_path(CRITERIA_CATEGORY, set_id)
            )
            if name in document.get("criteria", {}):
                holding.append(set_id)
        return holding

    def config_schema(self, category: str) -> dict[str, str]:
        """Return the top-level key types of a category (``{key: type name}``), read from its first shipped entry."""
        for config_id in self.list_config(category):
            shipped = self._shipped(category, config_id)
            if shipped.is_file():
                data = _load_json(shipped)
                if isinstance(data, dict):
                    return {
                        key: type(value).__name__
                        for key, value in data.items()
                    }
        raise ConfigEntryError(
            f"{self.library}: category {category!r} has no shipped entry to read a schema from."
        )

    # -- writing -------------------------------------------------------------------------------------------------

    def _write(self, path: Path, data: Any) -> None:
        """Write a user file in the suite's compact leaf layout."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dumps_epyson(data), encoding="utf-8")

    def clear_caches(self) -> None:
        """Forget this store's reads and every cached reader of the library, so an edit is seen by the next call.

        The cached readers are found by walking the library's loaded modules, not listed.
        """
        self._cache.clear()
        for name, module in list(sys.modules.items()):
            if module is None or not (
                name == self.library or name.startswith(f"{self.library}.")
            ):
                continue
            for attr in list(vars(module).values()):
                clear = getattr(attr, "cache_clear", None)
                if (
                    callable(clear)
                    and getattr(attr, "__module__", None) == name
                ):
                    clear()

    def write_config(
        self, category: str, config_id: str, data: dict[str, Any]
    ) -> Path:
        """Store a whole document for an entry and return the user file written.

        Over a shipped entry only what differs from it is stored (key-level and row-level), and a document equal to
        the shipped one drops the overlay. Without a shipped entry this adds the entry, checked against the ``*_id``
        convention. A removed shipped entry written again is restored.
        """
        self._check_convention(category, config_id, data)
        target = self._user(category, config_id)
        target.with_suffix(_TOMBSTONE).unlink(missing_ok=True)
        shipped = self._shipped(category, config_id)
        if shipped.is_file():
            base = _load_json(shipped)
            change = _diff(
                {k: v for k, v in base.items() if not _is_identity(k)},
                {k: v for k, v in data.items() if not _is_identity(k)},
                f"{category}/{config_id}",
            )
            if category == CRITERIA_CATEGORY:
                self._check_criteria(
                    config_id, data, None if change is _SAME else change
                )
            if change is _SAME:
                target.unlink(missing_ok=True)
            else:
                self._write(target, {id_key(category): config_id, **change})
        else:
            if category == CRITERIA_CATEGORY:
                self._check_criteria(config_id, data, None)
            self._write(target, data)
        self.clear_caches()
        return target

    def set_config_value(
        self,
        category: str,
        config_id: str,
        key: str | tuple[str, ...],
        value: Any,
    ) -> Path:
        """Set one key of an available entry in the user's configuration and return the file written.

        ``key`` is a dotted path through objects (``"stiffness_factor"``, ``"methods.astm.peak"``) or a tuple of
        keys; a list is one value and is replaced whole.
        """
        parts = _key_path(key)
        self.config_path(
            category, config_id
        )  # refuses an unavailable entry by name
        target = self._user(category, config_id)
        data: dict[str, Any] = (
            _load_json(target)
            if target.is_file()
            else {id_key(category): config_id}
        )
        node = data
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = copy.deepcopy(value)
        if category == CRITERIA_CATEGORY:
            shipped = self._shipped(category, config_id)
            if shipped.is_file():
                edits = {k: v for k, v in data.items() if not _is_identity(k)}
                self._check_criteria(
                    config_id, _merge(_load_json(shipped), edits), data
                )
            else:
                self._check_criteria(config_id, data, None)
        self._write(target, data)
        self.clear_caches()
        return target

    def reset_config(
        self,
        category: str,
        config_id: str,
        key: str | tuple[str, ...] | None = None,
    ) -> bool:
        """Drop the user's edits of a shipped entry (one key, or all when ``key`` is None); return whether any was.

        An entry the user added is not a set of edits; :meth:`remove_config` retires it, and this refuses it.
        """
        if not self._shipped(category, config_id).is_file():
            raise ConfigEntryError(
                f"{self.library}: {category}/{config_id} is not a shipped entry; remove_config retires a user entry."
            )
        target = self._user(category, config_id)
        if not target.is_file():
            return False
        if key is None:
            target.unlink()
            self.clear_caches()
            return True
        parts = _key_path(key)
        data = _load_json(target)
        trail: list[dict[str, Any]] = [data]
        for part in parts[:-1]:
            child = trail[-1].get(part)
            if not isinstance(child, dict):
                return False
            trail.append(child)
        if parts[-1] not in trail[-1]:
            return False
        del trail[-1][parts[-1]]
        for depth in range(
            len(trail) - 1, 0, -1
        ):  # prune the objects the removal emptied
            if not trail[depth]:
                del trail[depth - 1][parts[depth - 1]]
        if any(not _is_identity(k) for k in data):
            self._write(target, data)
        else:
            target.unlink()
        self.clear_caches()
        return True

    def remove_config(self, category: str, config_id: str) -> Path:
        """Make an entry unavailable and return the file that records it (tombstone) or that was deleted.

        A shipped entry is hidden by a ``<id>.removed`` tombstone (its edits are dropped); a user-added entry is
        deleted. Writing the entry again with :meth:`write_config` restores it.
        """
        self.config_path(
            category, config_id
        )  # refuses an unavailable entry by name
        target = self._user(category, config_id)
        target.unlink(missing_ok=True)
        if self._shipped(category, config_id).is_file():
            target = target.with_suffix(_TOMBSTONE)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        self.clear_caches()
        return target
