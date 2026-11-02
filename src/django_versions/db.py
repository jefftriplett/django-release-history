"""SQLite storage: lookup tables plus range-encoded data, and views that expand it."""

from __future__ import annotations

import sqlite3
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime

from django_versions.config import DATABASE
from django_versions.releases import Release

# Bump when the schema changes; an older database is dropped and rebuilt.
SCHEMA_VERSION = 5


# Most values don't change between patch releases (93% of usage rows match the
# previous patch), so each *_data row is a range: "name had this value from
# sort_key lo to hi within one feature release". A new row starts only when the
# value changes or the name disappears. Ranges never cross feature releases
# (series_key), because patch releases of different series interleave in time.
#
# The views named after the tables (usage_counts, global_settings, …) expand the
# ranges back to one row per version, so ad-hoc SQL can ignore all of this.
SCHEMA = """
CREATE TABLE versions (
    version TEXT PRIMARY KEY,            -- "5.2.0", "5.2.18" or "dev"
    series TEXT NOT NULL,                -- "5.2" or "dev"
    series_key INTEGER NOT NULL,         -- sort_key // 1000
    major INTEGER,
    minor INTEGER,
    patch INTEGER,                       -- NULL for dev
    sort_key INTEGER NOT NULL UNIQUE,    -- major * 10**6 + minor * 10**3 + patch
    tag TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    commit_date TEXT NOT NULL,
    files_scanned INTEGER NOT NULL,
    files_skipped INTEGER NOT NULL,
    scanner_hash TEXT NOT NULL,          -- see scanner_hash()
    scanned_at TEXT NOT NULL
);
CREATE INDEX versions_series ON versions (series_key, sort_key);

-- Every probe, django.* name and setting name, shared by all tables.
CREATE TABLE names (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

-- Setting defaults, each stored once.
CREATE TABLE default_values (
    id INTEGER PRIMARY KEY,
    value TEXT NOT NULL UNIQUE
);

-- django-probe's AST probes, e.g. "probe:queryset_filter".
CREATE TABLE probe_data (
    name_id INTEGER NOT NULL REFERENCES names,
    series_key INTEGER NOT NULL,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Resolved django.* names the code uses, e.g. "django.db.models.GeneratedField".
CREATE TABLE usage_data (
    name_id INTEGER NOT NULL REFERENCES names,
    series_key INTEGER NOT NULL,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Known setting names assigned in settings-like files, as the scanner reports them.
CREATE TABLE setting_data (
    name_id INTEGER NOT NULL REFERENCES names,
    series_key INTEGER NOT NULL,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Every setting defined in django/conf/global_settings.py, with its default.
CREATE TABLE global_settings_data (
    name_id INTEGER NOT NULL REFERENCES names,
    series_key INTEGER NOT NULL,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    value_id INTEGER NOT NULL REFERENCES default_values,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Primary keys serve lookups by name; these (covering) indexes serve lookups by
-- version: series_key = ? AND lo <= sort_key AND hi >= sort_key.
CREATE INDEX probe_data_version ON probe_data (series_key, lo, hi, count);
CREATE INDEX usage_data_version ON usage_data (series_key, lo, hi, count);
CREATE INDEX setting_data_version ON setting_data (series_key, lo, hi, count);
CREATE INDEX global_settings_data_version
    ON global_settings_data (series_key, lo, hi, value_id);

CREATE VIEW probe_counts AS
SELECT v.version, n.name, d.count
FROM versions v
JOIN probe_data d
  ON d.series_key = v.series_key AND d.lo <= v.sort_key AND d.hi >= v.sort_key
JOIN names n ON n.id = d.name_id;

CREATE VIEW usage_counts AS
SELECT v.version, n.name, d.count
FROM versions v
JOIN usage_data d
  ON d.series_key = v.series_key AND d.lo <= v.sort_key AND d.hi >= v.sort_key
JOIN names n ON n.id = d.name_id;

CREATE VIEW setting_counts AS
SELECT v.version, n.name, d.count
FROM versions v
JOIN setting_data d
  ON d.series_key = v.series_key AND d.lo <= v.sort_key AND d.hi >= v.sort_key
JOIN names n ON n.id = d.name_id;

CREATE VIEW global_settings AS
SELECT v.version, n.name, dv.value AS default_value
FROM versions v
JOIN global_settings_data d
  ON d.series_key = v.series_key AND d.lo <= v.sort_key AND d.hi >= v.sort_key
JOIN names n ON n.id = d.name_id
JOIN default_values dv ON dv.id = d.value_id;
"""


# Public table (a view) -> the table that stores it.
TABLES = {
    "global_settings": "global_settings_data",
    "setting_counts": "setting_data",
    "probe_counts": "probe_data",
    "usage_counts": "usage_data",
}


def value_column(table: str) -> str:
    return "value_id" if table == "global_settings" else "count"


# Patch releases of older series ship after newer feature releases, so a name can
# land in 3.2.18 before 4.2.0. ``first_version`` is the lowest version number that
# has it; ``first_feature_release`` is the first x.y.0 (or dev) that has it. A
# range that includes an x.y.0 release must start there, since x.y.0 is the first
# release of its series, hence ``lo % 1000 = 0`` (dev's sort_key is 10**9).
VIEWS = """
CREATE VIEW {table}_introduced AS
WITH spans AS (
    SELECT name_id,
           MIN(lo) AS lo,
           MIN(CASE WHEN lo % 1000 = 0 THEN lo END) AS feature_lo,
           MAX(hi) AS hi
    FROM {data}
    GROUP BY name_id
)
SELECT n.name,
       first.version AS first_version,
       feature.version AS first_feature_release,
       last.version AS last_version,
       spans.hi < (SELECT MAX(sort_key) FROM versions) AS removed
FROM spans
JOIN names n ON n.id = spans.name_id
JOIN versions first ON first.sort_key = spans.lo
LEFT JOIN versions feature ON feature.sort_key = spans.feature_lo
JOIN versions last ON last.sort_key = spans.hi;

-- The first patch in each feature release that has the name.
CREATE VIEW {table}_by_series AS
WITH firsts AS (
    SELECT name_id, series_key, MIN(lo) AS lo
    FROM {data}
    GROUP BY name_id, series_key
)
SELECT n.name, v.series, v.version AS first_version, v.sort_key
FROM firsts
JOIN names n ON n.id = firsts.name_id
JOIN versions v ON v.sort_key = firsts.lo;
"""


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DATABASE)
    db.execute("PRAGMA foreign_keys = ON")
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        for kind, name in db.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('view', 'table') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type = 'table'"
        ).fetchall():
            db.execute(f"DROP {kind.upper()} IF EXISTS {name}")
        db.commit()
        db.execute("VACUUM")  # give the old tables' space back to the disk
        db.executescript(SCHEMA)
        for table, data in TABLES.items():
            db.executescript(VIEWS.format(table=table, data=data))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        db.commit()
    return db


def prune_lookups(db: sqlite3.Connection) -> None:
    """Delete names and default values no release uses any more."""
    used_by = " AND ".join(
        f"NOT EXISTS (SELECT 1 FROM {data} WHERE name_id = names.id)"
        for data in TABLES.values()
    )
    with db:
        db.execute(f"DELETE FROM names WHERE {used_by}")
        db.execute(
            "DELETE FROM default_values WHERE NOT EXISTS "
            "(SELECT 1 FROM global_settings_data WHERE value_id = default_values.id)"
        )


class Lookup:
    """Text -> id for a lookup table (names, default_values), cached in memory."""

    def __init__(self, db: sqlite3.Connection, table: str, column: str) -> None:
        self.db, self.table, self.column = db, table, column
        self.ids = dict(db.execute(f"SELECT {column}, id FROM {table}"))

    def __getitem__(self, text: str) -> int:
        if text not in self.ids:
            cursor = self.db.execute(
                f"INSERT INTO {self.table} ({self.column}) VALUES (?)", (text,)
            )
            self.ids[text] = cursor.lastrowid
        return self.ids[text]


# sort_key -> table -> name_id -> value: one series' data, one snapshot per release.
Snapshots = dict[int, dict[str, dict[int, int]]]


def load_series(db: sqlite3.Connection, series_key: int) -> Snapshots:
    """Expand a series' stored ranges back into per-release snapshots."""
    keys = [
        key
        for (key,) in db.execute(
            "SELECT sort_key FROM versions WHERE series_key = ? ORDER BY sort_key",
            (series_key,),
        )
    ]
    snapshots: Snapshots = {key: {table: {} for table in TABLES} for key in keys}
    for table, data in TABLES.items():
        rows = db.execute(
            f"SELECT name_id, {value_column(table)}, lo, hi FROM {data} "
            "WHERE series_key = ?",
            (series_key,),
        )
        for name_id, value, lo, hi in rows:
            for key in keys[bisect_left(keys, lo) : bisect_right(keys, hi)]:
                snapshots[key][table][name_id] = value
    return snapshots


def encode(
    snapshots: list[tuple[int, dict[int, int]]],
) -> list[tuple[int, int, int, int]]:
    """(sort_key, {name_id: value}) in release order -> (name_id, lo, hi, value).

    A range ends when the name's value changes or the name is missing from a
    release, so expanding the ranges gives back exactly the snapshots.
    """
    open_ranges: dict[int, list[int]] = {}  # name_id -> [lo, hi, value]
    rows = []
    for key, values in snapshots:
        for name_id in list(open_ranges):
            if values.get(name_id) != open_ranges[name_id][2]:
                rows.append((name_id, *open_ranges.pop(name_id)))
        for name_id, value in values.items():
            if name_id in open_ranges:
                open_ranges[name_id][1] = key
            else:
                open_ranges[name_id] = [key, key, value]
    rows.extend((name_id, *span) for name_id, span in open_ranges.items())
    return rows


def write_series(db: sqlite3.Connection, series_key: int, snapshots: Snapshots) -> None:
    """Replace a series' stored ranges with an encoding of ``snapshots``."""
    ordered = sorted(snapshots)
    for table, data in TABLES.items():
        db.execute(f"DELETE FROM {data} WHERE series_key = ?", (series_key,))
        rows = encode([(key, snapshots[key][table]) for key in ordered])
        db.executemany(
            f"INSERT INTO {data} (name_id, lo, hi, {value_column(table)}, series_key) "
            "VALUES (?, ?, ?, ?, ?)",
            [(*row, series_key) for row in rows],
        )


def save_series(
    db: sqlite3.Connection,
    results: list[dict],
    names: Lookup,
    default_values: Lookup,
) -> None:
    """Store freshly scanned releases of one series, merged with what's stored."""
    series_key = results[0]["release"].series_key
    with db:
        snapshots = load_series(db, series_key)
        for data in results:
            release: Release = data["release"]
            db.execute("DELETE FROM versions WHERE version = ?", (release.version,))
            db.execute(
                "INSERT INTO versions (version, series, series_key, major, minor, "
                "patch, sort_key, tag, commit_sha, commit_date, files_scanned, "
                "files_skipped, scanner_hash, scanned_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    release.version,
                    release.series,
                    release.series_key,
                    release.major,
                    release.minor,
                    release.patch,
                    release.sort_key,
                    release.tag,
                    data["commit_sha"],
                    data["commit_date"],
                    data["files_scanned"],
                    data["files_skipped"],
                    data["scanner_hash"],
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )
            snapshots[release.sort_key] = {
                table: {
                    names[name]: default_values[value]
                    if table == "global_settings"
                    else value
                    for name, value in data[table].items()
                }
                for table in TABLES
            }
        write_series(db, series_key, snapshots)


def delete_versions(db: sqlite3.Connection, versions: list[str]) -> None:
    """Remove releases, re-encoding each affected series without them."""
    rows = db.execute(
        f"SELECT series_key, sort_key, version FROM versions "
        f"WHERE version IN ({', '.join('?' * len(versions))})",
        versions,
    ).fetchall()
    with db:
        for series_key in {row[0] for row in rows}:
            snapshots = load_series(db, series_key)
            for key, sort_key, version in rows:
                if key == series_key:
                    snapshots.pop(sort_key, None)
                    db.execute("DELETE FROM versions WHERE version = ?", (version,))
            write_series(db, series_key, snapshots)
