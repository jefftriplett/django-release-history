# Cookbook

These recipes use the existing CLI and SQLite views. Run them from the workspace
root against a populated database; results only cover scanned releases.

## Find the minimum patch for a setting

```sh
just history STORAGES
```

Look at the `global_settings` rows. A first version of `4.2.3`, for example,
means the setting was first observed in that series in the scanned 4.2.3 patch;
it does not establish availability in earlier patches that were not scanned.

## Review setting changes for an upgrade

```sh
just diff 4.2 5.2 --table global_settings
```

Review removed settings and changed defaults against your project's settings.
This compares endpoints, so check intervening releases separately if needed.
It does not inspect your project or provide a complete upgrade checklist.

## Investigate use of a Django name

```sh
just find django.utils.functional.cached_property --version 5.2
just history django.utils.functional.cached_property
```

`usage` describes Django's own use of a name. Its presence or absence alone
cannot prove whether a public API is supported by a release.

## Check for incomplete scans

In `just db`:

```sql
SELECT version, files_skipped FROM versions
WHERE files_skipped > 0 ORDER BY sort_key;
```

A skipped file may be an intentional fixture or a parse gap. Consult the
workspace's `ISSUES.md` before interpreting the result.

## Ideas to explore

- Generate a settings upgrade report against a project's own configuration.
- Identify settings introduced in a patch after a project's minimum version.
- Track how defaults change across feature releases for migration research.
- Use probe patterns to discover potential examples for upgrade tooling.
- Compare Django's internal usage across versions when investigating a name.

These are ideas for future tools, not capabilities currently provided by the
CLI. API compatibility requires evidence beyond Django's own usage data.
