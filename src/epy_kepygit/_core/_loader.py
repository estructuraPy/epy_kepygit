"""Read one ``.epyson`` catalog out of the package's ``_config`` folder.

A catalog is a JSON object whose file stem equals one of its own top-level
``*_id`` values; anything else is refused by name.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["read_catalog"]

_CONFIG_DIR = Path(__file__).resolve().parent.parent / "_config"


def read_catalog(catalog_id: str) -> dict[str, Any]:
    """Return the parsed ``.epyson`` catalog named ``catalog_id``.

    Args:
        catalog_id: The file stem, which must equal a top-level ``*_id``
            value of the file.

    Returns:
        The catalog's top-level object.

    Raises:
        FileNotFoundError: No catalog of that name exists in ``_config``.
        ValueError: The file is not a JSON object or declares no ``*_id``
            equal to its own stem.
    """
    path = _CONFIG_DIR / f"{catalog_id}.epyson"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: top level must be a JSON object")
    declared = [
        value
        for key, value in data.items()
        if key.endswith("_id") and isinstance(value, str)
    ]
    if catalog_id not in declared:
        raise ValueError(
            f"{path.name}: the stem is not a declared '*_id' value"
        )
    return data
