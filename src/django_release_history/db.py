"""SQLite storage: lookup tables plus range-encoded data, and views that expand it."""

from __future__ import annotations

import sqlite3
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime

from django_release_history.config import DATABASE
from django_release_history.releases import Release

# Bump when the schema changes; an older database is dropped and rebuilt.
SCHEMA_VERSION = 6


# Each *_data row is a range of scanned releases, in version order: "the name
# was present (with this default, for global_settings) in every release from
# sort_key lo to hi". A new row starts only when a name disappears or its
# default changes, so most names are a single "added in X, removed after Y" row.
# Ranges cross feature releases: version order is what matters, not release
# dates, so 3.2.18 sits between 3.2.17 and 4.0.0 even though it shipped later.
# Because a range covers every scanned release between lo and hi, adding or
# removing any release re-encodes all ranges (see write_all).
#
# The views (usage, probes, settings_used, global_settings) expand the ranges
# back to one row per version, so ad-hoc SQL can ignore all of this.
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
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Resolved django.* names the code uses, e.g. "django.db.models.GeneratedField".
CREATE TABLE usage_data (
    name_id INTEGER NOT NULL REFERENCES names,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Known setting names assigned in settings-like files, as the scanner reports them.
CREATE TABLE setting_data (
    name_id INTEGER NOT NULL REFERENCES names,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

-- Every setting defined in django/conf/global_settings.py, with its default.
CREATE TABLE global_settings_data (
    name_id INTEGER NOT NULL REFERENCES names,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    value_id INTEGER NOT NULL REFERENCES default_values,
    PRIMARY KEY (name_id, lo)
) WITHOUT ROWID;

CREATE VIEW probes AS
SELECT v.version, n.name
FROM versions v
JOIN probe_data d ON v.sort_key BETWEEN d.lo AND d.hi
JOIN names n ON n.id = d.name_id;

CREATE VIEW usage AS
SELECT v.version, n.name
FROM versions v
JOIN usage_data d ON v.sort_key BETWEEN d.lo AND d.hi
JOIN names n ON n.id = d.name_id;

CREATE VIEW settings_used AS
SELECT v.version, n.name
FROM versions v
JOIN setting_data d ON v.sort_key BETWEEN d.lo AND d.hi
JOIN names n ON n.id = d.name_id;

CREATE VIEW global_settings AS
SELECT v.version, n.name, dv.value AS default_value
FROM versions v
JOIN global_settings_data d ON v.sort_key BETWEEN d.lo AND d.hi
JOIN names n ON n.id = d.name_id
JOIN default_values dv ON dv.id = d.value_id;
"""


# Public table (a view) -> the table that stores it.
TABLES = {
    "global_settings": "global_settings_data",
    "settings_used": "setting_data",
    "probes": "probe_data",
    "usage": "usage_data",
}

# Value stored in snapshots for tables that only record presence.
PRESENT = 0


# Patch releases of older series ship after newer feature releases, so a name can
# land in 3.2.18 before 4.2.0. ``first_version`` is the lowest version number that
# has it; ``first_feature_release`` is the first x.y.0 (or dev) that has it, found
# by joining feature releases (sort_key % 1000 = 0; dev is 10**9) into the ranges.
VIEWS = """
CREATE VIEW {table}_introduced AS
WITH spans AS (
    SELECT name_id, MIN(lo) AS lo, MAX(hi) AS hi
    FROM {data}
    GROUP BY name_id
),
features AS (
    SELECT d.name_id, MIN(v.sort_key) AS sort_key
    FROM {data} d
    JOIN versions v ON v.sort_key BETWEEN d.lo AND d.hi AND v.sort_key % 1000 = 0
    GROUP BY d.name_id
)
SELECT n.name,
       first.version AS first_version,
       feature.version AS first_feature_release,
       last.version AS last_version,
       -- The first scanned release after the last one with the name, if any.
       (SELECT version FROM versions WHERE sort_key > spans.hi
        ORDER BY sort_key LIMIT 1) AS removed_in
FROM spans
JOIN names n ON n.id = spans.name_id
JOIN versions first ON first.sort_key = spans.lo
LEFT JOIN features ON features.name_id = spans.name_id
LEFT JOIN versions feature ON feature.sort_key = features.sort_key
JOIN versions last ON last.sort_key = spans.hi;

-- The first patch in each feature release that has the name. SQLite takes the
-- other columns from the row with MIN(sort_key).
CREATE VIEW {table}_by_series AS
SELECT n.name, v.series, v.version AS first_version, MIN(v.sort_key) AS sort_key
FROM {data} d
JOIN versions v ON v.sort_key BETWEEN d.lo AND d.hi
JOIN names n ON n.id = d.name_id
-- Grouping by name lets SQLite push a WHERE name = ? filter into the view.
GROUP BY n.name, v.series_key;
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


def check_integrity(db: sqlite3.Connection) -> list[str]:
    """Check SQLite and the invariants required by the range-based views."""
    errors = [
        f"SQLite: {message}"
        for (message,) in db.execute("PRAGMA integrity_check")
        if message != "ok"
    ]
    errors.extend(
        f"Foreign key: {row}" for row in db.execute("PRAGMA foreign_key_check")
    )
    for data in TABLES.values():
        invalid = db.execute(
            f"SELECT COUNT(*) FROM {data} d "
            "WHERE d.lo > d.hi "
            "OR NOT EXISTS (SELECT 1 FROM versions WHERE sort_key = d.lo) "
            "OR NOT EXISTS (SELECT 1 FROM versions WHERE sort_key = d.hi)"
        ).fetchone()[0]
        if invalid:
            errors.append(f"{data}: {invalid} ranges have invalid endpoints")
        overlaps = db.execute(
            f"SELECT COUNT(*) FROM (SELECT lo, "
            f"MAX(hi) OVER (PARTITION BY name_id ORDER BY lo "
            f"ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS previous_hi "
            f"FROM {data}) WHERE lo <= previous_hi"
        ).fetchone()[0]
        if overlaps:
            errors.append(f"{data}: {overlaps} overlapping ranges")
    return errors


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


# sort_key -> table -> name_id -> value (a default_values id, or PRESENT): one
# snapshot per scanned release.
Snapshots = dict[int, dict[str, dict[int, int]]]


def load_all(db: sqlite3.Connection) -> Snapshots:
    """Expand every stored range back into per-release snapshots."""
    keys = [key for (key,) in db.execute("SELECT sort_key FROM versions ORDER BY 1")]
    snapshots: Snapshots = {key: {table: {} for table in TABLES} for key in keys}
    for table, data in TABLES.items():
        value = "value_id" if table == "global_settings" else PRESENT
        rows = db.execute(f"SELECT name_id, {value}, lo, hi FROM {data}")
        for name_id, value_id, lo, hi in rows:
            for key in keys[bisect_left(keys, lo) : bisect_right(keys, hi)]:
                snapshots[key][table][name_id] = value_id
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


def write_all(db: sqlite3.Connection, snapshots: Snapshots) -> None:
    """Replace every stored range with an encoding of ``snapshots``.

    ``snapshots`` must have exactly the releases in ``versions``.
    """
    ordered = sorted(snapshots)
    for table, data in TABLES.items():
        db.execute(f"DELETE FROM {data}")
        rows = encode([(key, snapshots[key][table]) for key in ordered])
        if table == "global_settings":
            db.executemany(
                f"INSERT INTO {data} (name_id, lo, hi, value_id) VALUES (?, ?, ?, ?)",
                rows,
            )
        else:
            db.executemany(
                f"INSERT INTO {data} (name_id, lo, hi) VALUES (?, ?, ?)",
                [row[:3] for row in rows],
            )


def save_releases(
    db: sqlite3.Connection,
    snapshots: Snapshots,
    results: list[dict],
    names: Lookup,
    default_values: Lookup,
) -> None:
    """Store freshly scanned releases, updating ``snapshots`` (from load_all)."""
    with db:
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
                "global_settings": {
                    names[name]: default_values[value]
                    for name, value in data["global_settings"].items()
                },
                **{
                    table: dict.fromkeys((names[name] for name in data[table]), PRESENT)
                    for table in TABLES
                    if table != "global_settings"
                },
            }
        write_all(db, snapshots)


def delete_versions(db: sqlite3.Connection, versions: list[str]) -> None:
    """Remove releases, re-encoding the ranges without them."""
    with db:
        snapshots = load_all(db)
        for sort_key, version in db.execute(
            f"SELECT sort_key, version FROM versions "
            f"WHERE version IN ({', '.join('?' * len(versions))})",
            versions,
        ).fetchall():
            snapshots.pop(sort_key, None)
            db.execute("DELETE FROM versions WHERE version = ?", (version,))
        write_all(db, snapshots)
