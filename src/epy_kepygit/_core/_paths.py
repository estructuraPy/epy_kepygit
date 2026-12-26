"""Portable paths: nothing stored in a project names a local absolute path.

A stored path is relative to the project root, or names a declared root
(``${EPY_PROJECTS_ROOT}/...``) that each machine defines in its environment.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

from epy_kepygit._core._loader import read_config

__all__ = [
    "AbsolutePathError",
    "absolute_paths",
    "iter_strings",
    "portable_path",
    "refuse_absolute",
    "resolve_portable_path",
]


class AbsolutePathError(ValueError):
    """A stored value would carry, or cannot express, an absolute path."""


@cache
def _rules() -> dict[str, Any]:
    return read_config("_settings", "portable_paths")


@cache
def _patterns() -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p) for p in _rules()["absolute_patterns"])


def absolute_paths(text: str) -> list[str]:
    """Return the absolute local paths written inside ``text``."""
    return [m.group() for p in _patterns() for m in p.finditer(text)]


def iter_strings(value: Any, where: str = "") -> Iterator[tuple[str, str]]:
    """Yield ``(key path, string)`` for every key and string of ``value``."""
    if isinstance(value, str):
        yield where or "the value", value
    elif isinstance(value, dict):
        for key, item in value.items():
            inner = f"{where}.{key}" if where else str(key)
            yield from iter_strings(str(key), inner)
            yield from iter_strings(item, inner)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_strings(item, f"{where}[{index}]")


def refuse_absolute(name: str, value: Any) -> None:
    """Refuse ``value`` when a string of it holds an absolute path.

    Raises:
        AbsolutePathError: Naming the document, the key and the path.
    """
    for where, text in iter_strings(value):
        found = absolute_paths(text)
        if found:
            raise AbsolutePathError(
                f"{name}: {where} holds the absolute path {found[0]!r}; a "
                "project never stores one, convert it with portable_path()"
            )


def _roots() -> dict[str, Path]:
    """Return the declared roots this machine defines."""
    return {
        name: Path(os.environ[name]).resolve()
        for name in _rules()["declared_roots"]
        if os.environ.get(name)
    }


def portable_path(path: str | Path, project_root: str | Path) -> str:
    """Return the form of ``path`` that a project may store.

    Inside ``project_root`` the result is relative to it; inside a declared
    root it names the root. Separators are always ``/``.

    Raises:
        AbsolutePathError: ``path`` lies outside all of them.
    """
    root = Path(project_root).resolve()
    target = (root / path).resolve()
    if target.is_relative_to(root):
        return target.relative_to(root).as_posix()
    for name, shared in _roots().items():
        if target.is_relative_to(shared):
            token = _rules()["root_template"].format(name=name)
            return f"{token}/{target.relative_to(shared).as_posix()}"
    raise AbsolutePathError(
        f"{target} lies outside the project {root} and every declared root "
        f"({', '.join(_rules()['declared_roots'])})"
    )


def resolve_portable_path(stored: str, project_root: str | Path) -> Path:
    """Return the local path of a stored portable path.

    Raises:
        AbsolutePathError: ``stored`` is absolute, or names a declared root
            this machine does not define.
    """
    if absolute_paths(stored):
        raise AbsolutePathError(f"{stored!r} is not a portable path")
    head, _, rest = stored.partition("/")
    for name in _rules()["declared_roots"]:
        if head == _rules()["root_template"].format(name=name):
            if name not in _roots():
                raise AbsolutePathError(
                    f"{stored!r}: set the environment variable {name}"
                )
            return _roots()[name] / rest
    return Path(project_root) / stored
