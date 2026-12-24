"""Pickle a kepy value under public paths; unpickle it under current ones.

A kepy outlives the module layout of the libraries that wrote it, so a
value records every suite class (a class of an ``epy_*`` package) under
the public module that publishes it: the library's door
(``<library>.epy_suite_connect``) or its root. Renaming a private module
then never makes a saved kepy unreadable. Reading resolves only the
module paths the code has now and names any other one it meets; there is
no migration table.
"""

from __future__ import annotations

import importlib
import io
import pickle
from typing import Any

__all__ = ["kepy_pickle_dumps", "kepy_pickle_loads"]

#: Top-level packages whose classes a kepy records only under a public
#: path.
_SUITE_PREFIX = "epy_"


def _public_home(cls: type) -> str | None:
    """Return the public module a suite class is recorded under.

    ``None`` when the class's own module is already public. A class
    defined in a private module (any dotted segment starting with ``_``)
    is recorded under the library's door (``<library>.epy_suite_connect``)
    or its root, whichever publishes it under its own name. A private
    class neither publishes is refused by name.
    """
    if not any(part.startswith("_") for part in cls.__module__.split(".")):
        return None
    library = cls.__module__.split(".")[0]
    homes = (f"{library}.epy_suite_connect", library)
    for home in homes:
        try:
            module = importlib.import_module(home)
        except ModuleNotFoundError as exc:
            if exc.name != home:
                raise
            continue  # a library with no door publishes through its root
        if getattr(module, cls.__qualname__, None) is cls:
            return home
    raise pickle.PicklingError(
        f"{cls.__module__}.{cls.__qualname__} lives in a private module "
        f"and neither {homes[0]} nor {homes[1]} publishes it under that "
        "name; a kepy records a class only under a public path, so "
        "publish it on the door."
    )


class _PublicPathPickler(pickle.Pickler):
    """Record every suite class under the public path that publishes it."""

    def reducer_override(self, obj: Any) -> Any:
        if isinstance(obj, type) and obj.__module__.startswith(_SUITE_PREFIX):
            home = _public_home(obj)
            if home is not None:
                module = importlib.import_module(home)
                return getattr, (module, obj.__qualname__)
        if isinstance(obj, type(importlib)):
            return importlib.import_module, (obj.__name__,)
        return NotImplemented


def kepy_pickle_dumps(
    value: Any, protocol: int = pickle.HIGHEST_PROTOCOL
) -> bytes:
    """Pickle ``value`` with every suite class under its public path.

    ``protocol`` is the pickle protocol; a merge that rewrites a value
    keeps the protocol it was stored with. :func:`kepy_pickle_loads`
    reads the result.
    """
    buffer = io.BytesIO()
    _PublicPathPickler(buffer, protocol=protocol).dump(value)
    return buffer.getvalue()


class _CurrentPathUnpickler(pickle.Unpickler):
    """Resolve only the module paths the code has now; name any other."""

    def find_class(self, module: str, name: str) -> Any:
        try:
            return super().find_class(module, name)
        except ModuleNotFoundError as exc:
            # Only the pickled module itself (or a package of it) missing
            # is an unknown path; a dependency the module fails to import
            # is its own error and propagates unchanged.
            missing = exc.name
            if missing is None or not (
                module == missing or module.startswith(missing + ".")
            ):
                raise
            raise ModuleNotFoundError(
                f"The kepy references {name!r} in module {module!r}, which "
                "does not exist; regenerate the blob from its source under "
                "the current module paths.",
                name=module,
            ) from exc


def kepy_pickle_loads(data: bytes) -> Any:
    """Unpickle ``data`` resolving only the current module paths."""
    return _CurrentPathUnpickler(io.BytesIO(data)).load()
