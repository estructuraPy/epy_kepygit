"""Read the audit trail a reconciliation left in its result."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from epy_kepygit._design._integrity import check_store, open_readonly

__all__ = ["read_audit"]


def read_audit(path: str | Path) -> list[dict[str, Any]]:
    """Return the ``_reconcile_log`` records of a store, oldest first.

    The store is checked and opened read-only. A store that was never
    the result of a reconciliation has no log and gives ``[]``.
    """
    target = Path(path)
    check_store(target)
    conn = open_readonly(target)
    try:
        rows = conn.execute(
            "SELECT record FROM _reconcile_log ORDER BY rowid"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [json.loads(row[0]) for row in rows]
