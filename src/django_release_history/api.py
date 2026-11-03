"""Read-only Python access to a scanned django-release-history database."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from django_release_history.config import DATABASE
from django_release_history.db import SCHEMA_VERSION, TABLES


@dataclass(frozen=True, kw_only=True)
class Changes:
    """Names added, removed, or assigned a different setting default."""

    added: dict[str, str | None]
    removed: dict[str, str | None]
    changed: dict[str, tuple[str, str]]


class History:
    """Query an existing scan database without creating or modifying it."""

    def __init__(self, *, path: str | Path | None = None) -> None:
        database = Path(path) if path is not None else DATABASE
        self._db = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            self._db.close()
            raise ValueError(
                f"Expected database schema {SCHEMA_VERSION}, found {version}"
            )

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> History:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    @staticmethod
    def _table(table: str) -> str:
        if table not in TABLES:
            raise ValueError(
                f"Unknown table {table!r}; choose from {', '.join(TABLES)}"
            )
        return table

    def _version(self, version: str) -> str:
        for candidate in (version, f"{version}.0"):
            if self._db.execute(
                "SELECT 1 FROM versions WHERE version = ?", (candidate,)
            ).fetchone():
                return candidate
        raise ValueError(f"Version {version!r} has not been scanned")

    def versions(self, *, series: str | None = None) -> list[str]:
        """Return scanned versions in version order, optionally in one series."""
        if series is None:
            rows = self._db.execute("SELECT version FROM versions ORDER BY sort_key")
        else:
            rows = self._db.execute(
                "SELECT version FROM versions WHERE series = ? ORDER BY sort_key",
                (series,),
            )
        return [version for (version,) in rows]

    def values(
        self, *, version: str, table: str = "global_settings"
    ) -> dict[str, str | None]:
        """Return names and setting defaults (or None for presence-only tables)."""
        table = self._table(table)
        version = self._version(version)
        column = "default_value" if table == "global_settings" else "NULL"
        return dict(
            self._db.execute(
                f"SELECT name, {column} FROM {table} WHERE version = ? ORDER BY name",
                (version,),
            )
        )

    def contains(
        self, *, name: str, version: str, table: str = "global_settings"
    ) -> bool:
        """Whether a name was observed in the specified scanned release."""
        table = self._table(table)
        version = self._version(version)
        return (
            self._db.execute(
                f"SELECT 1 FROM {table} WHERE version = ? AND name = ?", (version, name)
            ).fetchone()
            is not None
        )

    def history(self, *, name: str, table: str = "global_settings") -> dict[str, str]:
        """Map each series to its first scanned patch containing the name."""
        table = self._table(table)
        return dict(
            self._db.execute(
                f"SELECT series, first_version FROM {table}_by_series WHERE name = ? ORDER BY sort_key",
                (name,),
            )
        )

    def diff(self, *, old: str, new: str, table: str = "global_settings") -> Changes:
        """Compare observations in two scanned releases."""
        before = self.values(version=old, table=table)
        after = self.values(version=new, table=table)
        added = {name: after[name] for name in sorted(after.keys() - before.keys())}
        removed = {name: before[name] for name in sorted(before.keys() - after.keys())}
        changed = {
            name: (before[name], after[name])
            for name in sorted(before.keys() & after.keys())
            if before[name] != after[name]
        }
        return Changes(added=added, removed=removed, changed=changed)
