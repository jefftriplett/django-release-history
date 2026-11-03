# Refactor: embed Django release history in Rust

## Recommendation

Generate Rust static data from the scanned Django releases, compile it into a
Rust library, and expose a Python API through a native extension. Consumers
install a package containing both the data and query code; they do not need to
run a scanner, open a database, or manage a separate data file.

```text
Django releases → existing scanner → generated Rust tables
                                        ↓
                              Rust library and query functions
                                        ↓
                            Python extension and optional Rust API
```

The existing scanner and its working database remain maintainer tools. The
published package stores its data as compiled Rust constants.

## Measured prototype

A small prototype was generated from the current scan and compiled on this Mac:

| Artifact | Size |
|---|---:|
| Generated Rust source | 549,699 bytes |
| Compiled Rust dynamic library | 561,648 bytes |
| Compiled library, gzip compressed | 104,491 bytes |

It embeds 345 scanned version names, 6,548 names, setting defaults, and the
range rows for `global_settings`, `settings_used`, `probes`, and `usage`. The
prototype uses static strings and integer tuples; it retains the existing
range-encoded representation rather than expanding every release into rows.

**This is a size experiment, not a complete package.** It does not include
Python bindings, query functions, or all release metadata (such as commits and
skipped-file counts). Those will add size. Gzip is only a distribution-size
approximation, not a measured wheel. Results will differ across build targets.
The prototype did not benchmark lookups or verify a complete round trip through
a public API.

## What it could look like

The generator can create a Rust module along these lines:

```rust
pub static VERSIONS: &[&str] = &["4.2.0", "4.2.1", /* ... */];

pub struct Span {
    pub first: u32,
    pub last: u32,
}

pub struct Entry {
    pub name: &'static str,
    pub spans: &'static [Span],
}

pub static USAGE: &[Entry] = &[
    Entry {
        name: "django.conf.settings",
        spans: &[Span { first: 0, last: 1 }],
    },
    // ...
];
```

Here the endpoints index the ordered versions list. The actual layout should
be chosen after benchmarking, not fixed by this illustration. A compact layout
could intern names and defaults in shared tables, represent ranges with integer
indexes, and use offsets into contiguous arrays. Setting ranges also point to a
default string. Ranges must preserve patch-level additions, removals, gaps, and
default changes, including ranges that cross feature releases.

A separate Rust query layer can resolve versions, look up names, find the first
scanned patch per series, and compare releases. A Python binding can expose the
same shell-friendly, keyword-only interface:

```python
from django_release_history import History

history = History()
history.contains(name="STORAGES", version="4.2")
# True
history.history(name="STORAGES")
# {'4.2': '4.2.0', '5.0': '5.0.0', ...}

changes = history.diff(old="4.2", new="5.2")
changes.changed.get("USE_TZ")
# ('False', 'True')
```

No context manager should be required for exploration. Since the static data
has no database connection, the bundled-data API would not need `close()`;
decide how to handle the existing method and `History(path=...)` as a documented
API change. Keep defaults as Python source strings; never evaluate them.

## Generating and releasing the data

1. Fetch and scan Django releases with the existing maintainer workflow.
2. Validate the intended coverage and record scanner fingerprints, commits,
   skipped-file counts, and the exact `dev` commit if included. Do not publish a
   partial scan as complete.
3. Generate Rust source deterministically from the scan results. Record a data
   format version and provenance alongside the embedded data.
4. Verify that Rust can reconstruct **all four datasets for every scanned
   release** exactly as recorded by the scanner. Test gaps, patch boundaries,
   changed defaults, and ranges crossing feature releases—not only row counts.
5. Build the Rust library and Python extension. Build a wheel for each supported
   OS, architecture, and Python compatibility target; measure real wheel sizes.
6. Install a wheel in a clean environment without access to the source checkout,
   scan cache, or working database, and exercise both the Python API and CLI.

Make generation an explicit release step. An ordinary package build should not
fetch Django or perform a full scan. Document how to refresh the data, what
release the package contains, and whether `dev` is included. If publishing a
Rust crate for other tools is a goal, the static data and query layer can live
in a reusable crate, with the Python binding in a separate crate.

## Packaging and tradeoffs

Use an appropriate Rust-to-Python binding and build tool, such as PyO3 and
maturin, after checking current compatibility requirements. Native wheels
would contain compiled code and data for their target platform. Source installs
would require a Rust toolchain unless an appropriate wheel is available.

Compared with generated pure Python data, Rust provides a reusable native query
library and compiled-in data, but adds native build and wheel maintenance. The
prototype's compressed size is encouraging; it does not establish the final
wheel size, startup time, memory use, or query performance. Measure those using
actual builds and representative shell, CLI, and bulk-query workloads.

## Preserve the meaning of the data

- `global_settings` records definitions and defaults in Django's global
  settings file. `settings_used` is a separate observation and its vocabulary
  is incomplete before Django 2.2.
- `usage` is what Django itself uses, not an inventory of public APIs. Absence
  alone does not prove an API is unavailable.
- Results cover scanned releases; skipped files and partial scans can leave gaps.
  Make coverage and skipped-file counts accessible to consumers.
- `version="4.2"` means `4.2.0`, not the latest patch. `history` reports the
  first **scanned** patch in each series. An unscanned version should raise a
  clear error.
- `diff` compares two endpoints and does not report every intermediate change.
  Version ordering is distinct from chronological release ordering.

## Suggested first implementation

1. Create a data generator and a Rust crate containing the generated tables.
2. Implement and test Rust `contains` and first-patch-by-series queries.
3. Add Python bindings for those operations and validate every result against the
   scan data, including absent and unscanned versions.
4. Build and measure real wheels, startup time, and query speed on representative
   platforms; add full release metadata to the measurement.
5. Add `versions`, `values`, and `diff`, then adapt the CLI and documentation.
   Decide separately how maintainers invoke scanning and how users select any
   alternate dataset.
