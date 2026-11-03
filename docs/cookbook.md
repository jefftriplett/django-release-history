# Cookbook

These recipes use the CLI and SQLite views. Run them in a Python project where
`django-release-history` is installed, with a populated database in the current
directory (or set `DJANGO_RELEASE_HISTORY_DATA` to its data directory). Results only
cover scanned releases.

## Find the minimum patch for a setting

```sh
uv run django-release-history history STORAGES
```

Look at the `global_settings` rows. A first version of `4.2.3`, for example,
means the setting was first observed in that series in the scanned 4.2.3 patch;
it does not establish availability in earlier patches that were not scanned.

## Review setting changes for an upgrade

```sh
uv run django-release-history diff 4.2 5.2 --table global_settings
```

Review removed settings and changed defaults against your project's settings.
This compares endpoints, so check intervening releases separately if needed.
It does not inspect your project or provide a complete upgrade checklist.

## Investigate use of a Django name

```sh
uv run django-release-history find django.utils.functional.cached_property --version 5.2
uv run django-release-history history django.utils.functional.cached_property
```

`usage` describes Django's own use of a name. Its presence or absence alone
cannot prove whether a public API is supported by a release.

## Check for incomplete scans

Open `uv run python -m sqlite3 django-versions.sqlite3` and run:

```sql
SELECT version, files_skipped FROM versions
WHERE files_skipped > 0 ORDER BY sort_key;
```

A skipped file may be an intentional fixture or a parse gap. Consult the
project's `ISSUES.md` before interpreting the result.

## Ideas to explore

- Generate a settings upgrade report against a project's own configuration.
- Identify settings introduced in a patch after a project's minimum version.
- Track how defaults change across feature releases for migration research.
- Use probe patterns to discover potential examples for upgrade tooling.
- Compare Django's internal usage across versions when investigating a name.

These are ideas for future tools, not capabilities currently provided by the
CLI. API compatibility requires evidence beyond Django's own usage data.

## Use the Python API

The Python API reads the existing SQLite database; it does not bundle or build
one. After scanning releases, start Python in your project with `uv run python`.
Alternatively, pass an explicit database path to `History(path=path)`.

The following is an interactive session; `...` abbreviates longer results.
Your results depend on the scanned database.

```pycon
>>> from django_release_history import History
>>> history = History()
>>> history.versions(series="4.2")
['4.2.0', '4.2.1', '4.2.2', ...]
>>> history.contains(name="STORAGES", version="4.2")
True
>>> history.history(name="STORAGES")
{'4.2': '4.2.0', '5.0': '5.0.0', '5.1': '5.1.0', ...}
>>> changes = history.diff(old="4.2", new="5.2")
>>> changes.added
{'FORMS_URLFIELD_ASSUME_HTTPS': 'False'}
>>> changes.removed
{'CSRF_COOKIE_MASKED': 'False', ...}
>>> changes.changed
{'LANGUAGES': (..., ...), ..., 'USE_TZ': ('False', 'True')}
```

`history` maps each series to the first scanned patch containing the name.
The diff's `added` and `removed` dictionaries map names to defaults; `changed`
maps names to `(old default, new default)` tuples. Defaults are strings
containing Python source text. A series such as `4.2` means its latest scanned patch; use `4.2.0` for that exact release.

Use `history.values(version="5.2", table="global_settings")` to retrieve all names
and defaults for a release. `contains`, `history`, `values`, and `diff` also
accept `table="usage"`, `"probes"`, or `"settings_used"`; their values are
`None` because these tables record presence only. An unknown or unscanned
version raises `ValueError`. Results describe scanned versions only, and usage
is not a complete list of public APIs.

Call `history.close()` when you're finished with the connection. For scripts
that benefit from automatic cleanup, `History` also supports `with`.
