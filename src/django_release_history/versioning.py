"""Resolve user-supplied versions against scanned releases."""

from __future__ import annotations

import re
import sqlite3

SERIES = re.compile(r"[0-9]+\.[0-9]+\Z")


def resolve_version(db: sqlite3.Connection, value: str) -> str:
    """Resolve a series to its latest scanned patch, or match an exact version."""
    if SERIES.fullmatch(value):
        row = db.execute(
            "SELECT version FROM versions WHERE series = ? ORDER BY sort_key DESC LIMIT 1",
            (value,),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT version FROM versions WHERE version = ?", (value,)
        ).fetchone()
    if row is None:
        raise ValueError(f"Version {value!r} has not been scanned")
    return row[0]
