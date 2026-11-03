# django-release-history

Scans every Django release since 1.0 (each patch release, plus `main`) with
[django-probe](../django-probe-git) and stores the results in SQLite, so you can
see when settings, APIs and probe patterns were added or removed
(`just find NAME`).

Run it through the justfile in the parent folder (`just --list`). Data lives in
the folder you run from, or in `DJANGO_RELEASE_HISTORY_DATA` (`DJANGO_VERSIONS_DATA`
remains supported as a fallback):

- `django-git/` – one shared clone of Django
- `repos/<major.minor>/` – a worktree per feature release
- `django-versions.sqlite3` – the results (the existing filename is retained for compatibility)
- `cache/` – one JSON file of scan results per release (`5.2.3.json`), reused when the commit and scanner are unchanged

Django 1.0–1.4 use syntax conversion before scanning; converted code may
affect probe results. Known gaps are listed in [ISSUES.md](../ISSUES.md).

## Querying and checking the database

`just db` opens SQLite. The views expand the stored ranges, so queries can use
version strings and names directly:

```sql
-- Settings and their defaults in a release.
SELECT name, default_value FROM global_settings
WHERE version = '5.2.0' ORDER BY name;

-- First patch in each series that contains a name.
SELECT series, first_version FROM global_settings_by_series
WHERE name = 'STORAGES' ORDER BY sort_key;

-- First and last appearances across the scanned releases.
SELECT * FROM global_settings_introduced WHERE name = 'STORAGES';
```

The same view names exist for `usage`, `probes`, and `settings_used`.
`_introduced` summarizes the first and last appearance; use `just find NAME`
to see separate stretches when a name disappears and reappears. All results
describe scanned releases only. `just check-db` checks SQLite, foreign keys,
and range endpoints and overlaps without modifying the database.
