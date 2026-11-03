# django-versions

Django evolves across feature and patch releases. django-versions scans Django
releases since 1.5 and stores observations in SQLite so you can investigate
when settings and names appeared, disappeared, or changed.

## Get started

Run commands from the workspace directory containing the `justfile`. You need
`just`, `uv`, Git, and access to the Django Git repository. The package uses the
adjacent `django-probe-git` checkout as an editable dependency.

```sh
just build
just find STORAGES --version 4.2
just history STORAGES
just diff 4.2 5.2 --table global_settings
```

`just build` fetches Django, updates worktrees and scans releases that changed.
The first build can take several minutes. The database, clone, worktrees and
scan cache live in the current workspace, or under `DJANGO_VERSIONS_DATA`.
Use `just --list` for all commands and `just check-db` to check the database.

## What the data means

- `global_settings` records settings and defaults in Django's own
  `django/conf/global_settings.py`. Use it for settings history.
- `settings_used` records recognized settings assigned in Django's settings-like
  files, including tests. Its vocabulary starts at Django 2.2.
- `usage` records `django.*` names used in Django's source. It is **not** an
  inventory of all public APIs; absence is not proof that an API is unavailable.
- `probes` records patterns found by django-probe, not individual occurrences.

Results describe scanned releases, not necessarily every published version.
Known parser gaps can leave some files unscanned. See `ISSUES.md` in the
workspace for details. Version order, rather than release date, determines
history: a late patch of 3.2 still sorts before 4.0.

## How it works

A shared Django clone supplies one worktree per feature release. Scans are
cached per release and refreshed when its commit or scanner changes. SQLite
stores names and defaults once and represents their presence with inclusive
ranges across scanned releases. Views expand those ranges into familiar rows.

See [Examples](examples.md) for executable commands and [Cookbook](cookbook.md)
for practical questions and further ideas.
