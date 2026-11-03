# Examples

Run these commands from the workspace root after `just build`. Results depend on
which releases were scanned; `just versions` lists tags, not scan coverage.

## Find a setting

```sh
just find STORAGES --version 4.2
just history STORAGES
```

`find` shows continuous stretches and whether the name is present in the
requested version. `history` shows the first scanned patch in each series.
`4.2` means `4.2.0`, not the latest 4.2 patch.

## Compare releases

```sh
just diff 4.2 5.2 --table global_settings
just introduced global_settings
```

A diff shows additions, removals and changed defaults. `introduced` summarizes
first and last appearances; it does not show intervening gaps.

## Query SQLite

Open `just db` and run:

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
just checkout 5.2
just scan 5.2
just rescan 5.2.1
just check-db
```

`scan` reuses valid cached results; `rescan` forces a new scan and refreshes
its cache. Checkout fetches upstream updates. These commands modify the local
worktrees and database.
