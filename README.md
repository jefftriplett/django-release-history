# django-versions

Scans every Django release since 1.5 (each patch release, plus `main`) with
[django-probe](../django-probe-git) and stores the results in SQLite, so you can
see when settings, APIs and probe patterns were added or removed
(`just find NAME`).

Run it through the justfile in the parent folder (`just --list`). Data lives in
the folder you run from, or in `DJANGO_VERSIONS_DATA`:

- `django-git/` – one shared clone of Django
- `repos/<major.minor>/` – a worktree per feature release
- `django-versions.sqlite3` – the results

Known gaps are listed in [ISSUES.md](../ISSUES.md).
