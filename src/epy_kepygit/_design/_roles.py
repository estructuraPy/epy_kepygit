"""Project-declared settings: record id fields and who owns what.

Nothing here is a default. A project supplies a ``.epyson`` settings
file (its stem equal to one of its own ``*_id`` values) that declares

* ``record_id_fields``: the fields that identify a record of a list, in
  order of preference (for example ``GlobalId``, ``id``);
* ``roles``: for every role, the ``authors`` who act in it, the
  ``path_prefixes`` of the units it owns and the ``record_classes`` it
  owns.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from epy_kepygit._design._errors import ProjectSettingsError
from epy_kepygit._design._plan import Clash

__all__ = ["ProjectSettings", "Role", "RolePolicy", "read_project_settings"]

_ROLE_KEYS = ("authors", "path_prefixes", "record_classes")
_UNIT_BREAKS = "/#"


@dataclass(frozen=True)
class Role:
    """One role of the team and what it owns."""

    name: str
    authors: tuple[str, ...]
    path_prefixes: tuple[str, ...]
    record_classes: tuple[str, ...]


@dataclass(frozen=True)
class ProjectSettings:
    """What a project declares about its own data and team."""

    record_id_fields: tuple[str, ...]
    roles: tuple[Role, ...]

    def role_of(self, author: str | None) -> str | None:
        """Return the role ``author`` acts in, or ``None``."""
        for role in self.roles:
            if author is not None and author in role.authors:
                return role.name
        return None


def _texts(owner: str, key: str, value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        raise ProjectSettingsError(f"{owner}: {key!r} must be a list of text")
    return tuple(value)


def _role(name: str, raw: Any) -> Role:
    if not isinstance(raw, dict) or set(raw) != set(_ROLE_KEYS):
        raise ProjectSettingsError(
            f"role {name!r} must declare exactly {', '.join(_ROLE_KEYS)}"
        )
    owner = f"role {name!r}"
    return Role(name, *(_texts(owner, key, raw[key]) for key in _ROLE_KEYS))


def read_project_settings(path: str | Path) -> ProjectSettings:
    """Read a project's settings file.

    Raises:
        ProjectSettingsError: The file is not valid JSON, is not an
            object, does not declare its own stem as a ``*_id``, lacks
            ``record_id_fields`` or ``roles``, carries unknown keys, or
            places one author in two roles.
    """
    file = Path(path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProjectSettingsError(f"{file.name}: {error}") from error
    if not isinstance(data, dict):
        raise ProjectSettingsError(f"{file.name}: must be a JSON object")
    ids = [k for k in data if k.endswith("_id")]
    if file.stem not in [data[k] for k in ids]:
        raise ProjectSettingsError(
            f"{file.name}: the stem is not a declared '*_id' value"
        )
    allowed = {"record_id_fields", "roles", "description", "version", *ids}
    if set(data) - allowed or not {"record_id_fields", "roles"} <= set(data):
        raise ProjectSettingsError(
            f"{file.name}: declare 'record_id_fields' and 'roles' only"
        )
    if not isinstance(data["roles"], dict):
        raise ProjectSettingsError(f"{file.name}: 'roles' must be an object")
    roles = tuple(_role(n, raw) for n, raw in data["roles"].items())
    seen: dict[str, str] = {}
    for role in roles:
        for author in role.authors:
            if seen.setdefault(author, role.name) != role.name:
                raise ProjectSettingsError(
                    f"{file.name}: author {author!r} is in two roles"
                )
    fields = _texts(file.name, "record_id_fields", data["record_id_fields"])
    return ProjectSettings(fields, roles)


def _inside(unit: str, prefix: str) -> bool:
    if not unit.startswith(prefix):
        return False
    rest = unit[len(prefix) :]
    return rest == "" or rest[0] in _UNIT_BREAKS or prefix[-1] in _UNIT_BREAKS


@dataclass(frozen=True)
class RolePolicy:
    """Each role wins on what it owns; anything else stays a clash.

    A clash is owned by a role when its unit lies under one of the
    role's path prefixes or its record has one of the role's classes.
    The side taken is the only one changed by an author acting in an
    owning role; no owner, no such side, or two of them leaves the clash
    open.
    """

    name: str
    settings: ProjectSettings

    def pick(self, item: Clash, labels: list[str]) -> str | None:
        """Return the side that owns ``item``, or ``None``."""
        record_class = (item.record or {}).get("class")
        owners = {
            role.name
            for role in self.settings.roles
            if any(_inside(item.unit, p) for p in role.path_prefixes)
            or (
                record_class is not None
                and record_class in role.record_classes
            )
        }
        winners = [
            label
            for label in labels
            if self.settings.role_of(
                item.changed_by.get(label, {}).get("author")
            )
            in owners
        ]
        return winners[0] if len(winners) == 1 else None
