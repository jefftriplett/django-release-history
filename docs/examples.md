# Examples

Run these commands in a Python project where `django-release-history` is installed,
with a populated database in the current directory (or set
`DJANGO_RELEASE_HISTORY_DATA` to its data directory). Results depend on which releases
were scanned; the `versions` command lists tags, not scan coverage.

## Find a setting

```sh
uv run django-release-history find STORAGES --version 4.2
uv run django-release-history history STORAGES
```

`find` shows continuous stretches and whether the name is present in the
requested version. `history` shows the first scanned patch in each series.
`4.2` means the latest scanned 4.2 patch. Use `4.2.0` for that exact release.

## Compare releases

```sh
uv run django-release-history diff 4.2 5.2 --table global_settings
uv run django-release-history introduced global_settings
```

A diff shows additions, removals and changed defaults. `introduced` summarizes
first and last appearances; it does not show intervening gaps.

## Query SQLite

Open the database with `uv run python -m sqlite3 django-versions.sqlite3` and run:

```sql
-- See the exact scanned patches and the number of skipped files.
SELECT version, files_scanned, files_skipped FROM versions
WHERE series = '4.2' ORDER BY sort_key;

-- First scanned patch in each series where a setting is defined.
SELECT series, first_version FROM global_settings_by_series
WHERE name = 'STORAGES' ORDER BY sort_key;

-- Compare one setting's defaults in two releases.
SELECT version, default_value FROM global_settings
WHERE name = 'STORAGES' AND version IN ('4.2.0', '5.2.0');
```

## Refresh specific data

```sh
uv run django-release-history checkout 5.2
uv run django-release-history scan 5.2
uv run django-release-history scan --force 5.2.1
uv run django-release-history check-db
```

`scan` reuses valid cached results; `scan --force` forces a new scan and refreshes
its cache. Checkout fetches upstream updates. These commands modify the local
worktrees and database.
