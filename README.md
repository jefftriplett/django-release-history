# django-release-history

Find out when Django settings and source-level patterns appeared, disappeared,
or changed. django-release-history scans Django's release tags—from 1.0 through
current releases, including individual patches—and makes the results available
through a CLI, a Python API, and SQLite views.

For example, you can ask when `STORAGES` first appeared in each series, compare
settings between two releases, or investigate whether Django's own code uses a
particular name.

## Get started

This project is under development. It does **not yet ship a prebuilt dataset**:
you need to scan Django before querying it. The development configuration uses
an adjacent checkout of [django-probe](https://github.com/tim-schilling/django-probe).
You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), Git, and SSH
access to GitHub for the Django clone.

```sh
git clone git@github.com:jefftriplett/django-release-history.git
git clone git@github.com:tim-schilling/django-probe.git django-probe-git
cd django-release-history
uv sync

# Keep the clone, worktrees, cache, and database outside this repository.
export DJANGO_RELEASE_HISTORY_DATA="$(pwd)/../django-history-data"
mkdir -p "$DJANGO_RELEASE_HISTORY_DATA"

uv run django-release-history checkout
uv run django-release-history scan
```

The first scan can take several minutes. Later scans reuse cached results when
both the release commit and scanner fingerprint are unchanged. Run `checkout`
again to fetch new Django releases, followed by `scan` to update the database.
You can limit either command to a series, for example `checkout 5.2` or
`scan 5.2`; use an exact version such as `scan 5.2.19` for one patch.

## Explore from the command line

```sh
# When was a name present, and is it present in the latest scanned Django 4.2 patch?
uv run django-release-history find STORAGES --version 4.2

# The first scanned patch in each series containing the setting.
uv run django-release-history history STORAGES

# Added, removed, and changed settings between two releases.
uv run django-release-history diff 4.2 5.2 --table global_settings

# Check SQLite integrity and the stored version ranges.
uv run django-release-history check-db
```

A series such as `4.2` means the **latest scanned 4.2 patch**. Specify
`4.2.0` when you need that exact release. Use
`uv run django-release-history --help` for all commands.

## Use the Python API

Start a shell with `uv run python` in the configured project directory:

```pycon
>>> from django_release_history import History
>>> history = History()
>>> history.contains(name="STORAGES", version="4.2")
True
>>> history.history(name="STORAGES")
{'4.2': '4.2.0', '5.0': '5.0.0', '5.1': '5.1.0', ...}
>>> changes = history.diff(old="4.2", new="5.2")
>>> changes.changed['USE_TZ']
('False', 'True')
>>> history.close()
```

The ellipsis abbreviates the result. Default values are strings containing
Python source text. Pass `path=` to `History` to open a particular database.

## Understand the data

| Dataset | What it records |
| --- | --- |
| `global_settings` | Settings and defaults defined in Django's `global_settings.py` |
| `settings_used` | Recognized settings assigned in Django's settings-like files, including tests |
| `usage` | `django.*` names observed in Django's own code |
| `probes` | Patterns found by django-probe |

Results describe **scanned releases**, and a skipped file can leave observations
out. `usage` is not a complete inventory of Django's public APIs, so absence
alone does not establish incompatibility. The vocabulary for `settings_used`
starts at Django 2.2. For Django 1.0–1.4, Python 2 syntax is converted before
probing; the conversion and remaining skipped files can affect results.

The working data includes a shared Django clone, a worktree per feature release,
a per-release scan cache, and `django-versions.sqlite3`. Set
`DJANGO_RELEASE_HISTORY_DATA` to choose where they live; otherwise the current
directory is used. The database retains its original filename for compatibility.

For more examples, see the [examples](docs/examples.md) and
[cookbook](docs/cookbook.md). The [refactor notes](REFACTOR.md) describe ideas
for distributing prebuilt data.
