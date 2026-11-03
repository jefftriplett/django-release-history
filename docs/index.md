# django-release-history

Django evolves across feature and patch releases. django-release-history scans Django
releases since 1.0 and stores observations in SQLite so you can investigate
when settings and names appeared, disappeared, or changed.

## Get started

Run these commands in a Python project where `django-release-history` is installed.
You need `uv`, Git, and access to the Django Git repository.

```sh
uv run django-release-history checkout
uv run django-release-history scan
uv run django-release-history find STORAGES --version 4.2
uv run django-release-history history STORAGES
uv run django-release-history diff 4.2 5.2 --table global_settings
```

`checkout` fetches Django and updates worktrees; `scan` scans releases that changed.
The first build can take several minutes. The database, clone, worktrees and
scan cache live in the current directory, or under `DJANGO_RELEASE_HISTORY_DATA`.
Use `uv run django-release-history --help` for all commands and
`uv run django-release-history check-db` to check the database.

## What the data means

- `global_settings` records settings and defaults in Django's own
  `django/conf/global_settings.py`. Use it for settings history.
- `settings_used` records recognized settings assigned in Django's settings-like
  files, including tests. Its vocabulary starts at Django 2.2.
- `usage` records `django.*` names used in Django's source. It is **not** an
  inventory of all public APIs; absence is not proof that an API is unavailable.
- `probes` records patterns found by django-probe, not individual occurrences.

Results describe scanned releases, not necessarily every published version.
For Django 1.0–1.4, Python 2 syntax is converted before scanning; this can
affect probe results. Known parser gaps can leave some files unscanned. See `ISSUES.md` in the
workspace for details. Version order, rather than release date, determines
history: a late patch of 3.2 still sorts before 4.0.

## How it works

A shared Django clone supplies one worktree per feature release. Scans are
cached per release and refreshed when its commit or scanner changes. SQLite
stores names and defaults once and represents their presence with inclusive
ranges across scanned releases. Views expand those ranges into familiar rows.

See [Examples](examples.md) for executable commands and [Cookbook](cookbook.md)
for practical questions and further ideas.
