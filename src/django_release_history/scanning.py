"""Run django-probe over each release and store the results."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from tokenize import TokenError

from django_probe.scan import ast_parse as parse_python
from fissix.pgen2.parse import ParseError
from fissix.refactor import RefactoringTool

from django_release_history.config import CACHE, REPOS, console
from django_release_history.db import (
    Lookup,
    connect,
    delete_versions,
    load_all,
    prune_lookups,
    save_releases,
)
from django_release_history.releases import (
    Release,
    git,
    releases,
    selected,
    tag_commits,
)


def scanner_hash() -> str:
    """Fingerprint of django-probe's source and the code that produces results.

    A release is rescanned when this changes, so editing a probe (or how
    global_settings is read) refreshes the database without --force. Report and
    CLI code are left out, so editing them doesn't trigger a rescan.
    """
    import django_probe

    package = Path(django_probe.__file__).parent
    digest = hashlib.sha256()
    for func in (global_settings, legacy_refactorer, legacy_ast_parse, scan_series):
        digest.update(inspect.getsource(func).encode())
    digest.update(version("fissix").encode())
    for path in sorted(package.rglob("*")):
        if path.suffix in {".py", ".json"}:
            digest.update(str(path.relative_to(package)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def global_settings(checkout_path: Path) -> dict[str, str]:
    path = checkout_path / "django" / "conf" / "global_settings.py"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(path.read_bytes())
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id.isupper():
                found[target.id] = ast.unparse(value)
    return found


@lru_cache(maxsize=1)
def legacy_refactorer() -> RefactoringTool:
    fixers = (
        "print",
        "except",
        "raise",
        "exec",
        "numliterals",
        "ne",
        "repr",
        "tuple_params",
        "unicode",
    )
    return RefactoringTool([f"fissix.fixes.fix_{name}" for name in fixers])


def legacy_ast_parse(source: str) -> ast.Module:
    """Parse Python 2 syntax after applying syntax-oriented conversion fixers."""
    try:
        return parse_python(source)
    except SyntaxError as original:
        try:
            converted = str(
                legacy_refactorer().refactor_string(
                    source.rstrip("\n") + "\n", "<source>"
                )
            )
            return parse_python(converted)
        except (ParseError, TokenError, SyntaxError, ValueError):
            raise original from None


# Keys of a scan result saved in the cache; "release" is rebuilt on load.
CACHED_KEYS = (
    "version",
    "tag",
    "commit_sha",
    "commit_date",
    "scanner_hash",
    "files_scanned",
    "files_skipped",
    "probes",
    "usage",
    "settings_used",
    "global_settings",
)


def cache_path(release: Release) -> Path:
    return CACHE / f"{release.version}.json"


def read_cache(release: Release, commit_sha: str, fingerprint: str) -> dict | None:
    """The cached result for ``release``, if it matches this commit and scanner."""
    try:
        data = json.loads(cache_path(release).read_text())
    except (OSError, ValueError):
        return None
    if data.get("commit_sha") != commit_sha or data.get("scanner_hash") != fingerprint:
        return None
    if not all(key in data for key in CACHED_KEYS):
        return None
    return {**data, "release": release}


def write_cache(result: dict) -> None:
    release: Release = result["release"]
    data = {"version": release.version, "tag": release.tag}
    data |= {key: result[key] for key in CACHED_KEYS if key in result}
    path = cache_path(release)
    path.parent.mkdir(exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1) + "\n")
    temp.replace(path)


def scan_series(
    series: str, pending: list[Release], newest: str, fingerprint: str
) -> list[dict]:
    """Step one worktree through its pending releases. Runs in a worker process."""
    import django_probe.scan as probe_scan

    path = REPOS / series
    results = []
    for release in pending:
        git("checkout", "--quiet", "--force", "--detach", release.tag, cwd=path)
        original_parse = probe_scan.ast_parse
        if release.major == 1 and release.minor < 5:
            # The probe expects Python 3 AST nodes; convert legacy syntax first.
            probe_scan.ast_parse = legacy_ast_parse
        try:
            result = probe_scan.scan_path(path)
        finally:
            probe_scan.ast_parse = original_parse
        results.append(
            {
                "release": release,
                "commit_sha": git("rev-parse", "HEAD", cwd=path),
                "commit_date": git("log", "-1", "--format=%cI", cwd=path),
                "files_scanned": result.files_scanned,
                "files_skipped": result.files_skipped,
                # Only whether each name appears matters, not how often.
                "probes": sorted(k for k, v in result.patterns.items() if v),
                "usage": sorted(k for k, v in result.usage.items() if v),
                "settings_used": sorted(
                    k for k, v in result.django_settings.items() if v
                ),
                "global_settings": global_settings(path),
                "scanner_hash": fingerprint,
            }
        )
    # Leave the worktree on the newest release of its series.
    git("checkout", "--quiet", "--force", "--detach", newest, cwd=path)
    return results


def report(results: list[dict], how: str) -> None:
    first, last = results[0]["release"], results[-1]["release"]
    span = first.version if first is last else f"{first.version} … {last.version}"
    console.print(f"{first.series:>5}  {len(results):>2} {how:<7}  {span}")


def scan(only: list[str], force: bool) -> None:
    db = connect()
    stored = {
        version: (sha, fingerprint)
        for version, sha, fingerprint in db.execute(
            "SELECT version, commit_sha, scanner_hash FROM versions"
        )
    }
    commits = tag_commits()
    fingerprint = scanner_hash()
    known = {r.version for items in releases().values() for r in items}

    # Drop releases that are no longer in range (e.g. OLDEST moved forward).
    stale = sorted(stored.keys() - known)
    if stale and not only:
        delete_versions(db, stale)
        prune_lookups(db)
        console.print(f"Removed {len(stale)} releases no longer in range.")

    # Releases to store, by series: from the cache when it matches, else scanned.
    cached: dict[str, list[dict]] = {}
    jobs = []
    missing_checkouts = []
    for series, items in releases().items():
        pending = [
            r
            for r in items
            if selected(r, only)
            and (force or stored.get(r.version) != (commits[r.tag], fingerprint))
        ]
        to_scan = []
        for release in pending:
            hit = (
                None
                if force
                else read_cache(release, commits[release.tag], fingerprint)
            )
            if hit:
                cached.setdefault(series, []).append(hit)
            else:
                to_scan.append(release)
        if to_scan and not (REPOS / series).exists():
            missing_checkouts.append(series)
        elif to_scan:
            jobs.append((series, to_scan, items[-1].tag))
    for series in missing_checkouts:
        console.print(f"{series:>5}  no checkout, run `just checkout` first")

    if not jobs and not cached:
        console.print("Everything is already scanned.")
        return
    # Longest series first so the pool isn't left waiting on one at the end.
    jobs.sort(key=lambda job: len(job[1]), reverse=True)
    total = sum(len(job[1]) for job in jobs)
    loaded = sum(len(results) for results in cached.values())
    console.print(
        f"Loading {loaded} releases from the cache, scanning {total} across "
        f"{len(jobs)} feature releases…"
    )

    snapshots = load_all(db)
    names = Lookup(db, "names", "name")
    default_values = Lookup(db, "default_values", "value")

    if cached:
        # One save for every cache hit, since each save re-encodes all the ranges.
        hits = [result for results in cached.values() for result in results]
        save_releases(db, snapshots, hits, names, default_values)
        for results in cached.values():
            report(results, "cached")
    with ProcessPoolExecutor() as pool:
        futures = [pool.submit(scan_series, *job, fingerprint) for job in jobs]
        for future in as_completed(futures):
            results = future.result()
            for result in results:
                write_cache(result)
            save_releases(db, snapshots, results, names, default_values)
            report(results, "scanned")
    prune_lookups(db)
    db.execute("PRAGMA optimize")
    db.close()
