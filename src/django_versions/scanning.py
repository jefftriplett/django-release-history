"""Run django-probe over each release and store the results."""

from __future__ import annotations

import ast
import hashlib
import inspect
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from django_versions.config import REPOS, console
from django_versions.db import (
    Lookup,
    connect,
    delete_versions,
    load_all,
    prune_lookups,
    save_releases,
)
from django_versions.releases import Release, git, releases, selected, tag_commits


def scanner_hash() -> str:
    """Fingerprint of django-probe's source and the code that produces results.

    A release is rescanned when this changes, so editing a probe (or how
    global_settings is read) refreshes the database without --force. Report and
    CLI code are left out, so editing them doesn't trigger a rescan.
    """
    import django_probe

    package = Path(django_probe.__file__).parent
    digest = hashlib.sha256()
    for func in (global_settings, scan_series):
        digest.update(inspect.getsource(func).encode())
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


def scan_series(
    series: str, pending: list[Release], newest: str, fingerprint: str
) -> list[dict]:
    """Step one worktree through its pending releases. Runs in a worker process."""
    from django_probe.scan import scan_path

    path = REPOS / series
    results = []
    for release in pending:
        git("checkout", "--quiet", "--force", "--detach", release.tag, cwd=path)
        result = scan_path(path)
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

    jobs = []
    for series, items in releases().items():
        if not (REPOS / series).exists():
            if any(selected(r, only) for r in items):
                console.print(f"{series:>5}  no checkout, run `just checkout` first")
            continue
        pending = [
            r
            for r in items
            if selected(r, only)
            and (force or stored.get(r.version) != (commits[r.tag], fingerprint))
        ]
        if pending:
            jobs.append((series, pending, items[-1].tag))

    if not jobs:
        console.print("Everything is already scanned.")
        return
    # Longest series first so the pool isn't left waiting on one at the end.
    jobs.sort(key=lambda job: len(job[1]), reverse=True)
    total = sum(len(job[1]) for job in jobs)
    console.print(f"Scanning {total} releases across {len(jobs)} feature releases…")

    snapshots = load_all(db)
    names = Lookup(db, "names", "name")
    default_values = Lookup(db, "default_values", "value")
    with ProcessPoolExecutor() as pool:
        futures = [pool.submit(scan_series, *job, fingerprint) for job in jobs]
        for future in as_completed(futures):
            results = future.result()
            save_releases(db, snapshots, results, names, default_values)
            first, last = results[0]["release"], results[-1]["release"]
            span = (
                first.version if first is last else f"{first.version} … {last.version}"
            )
            console.print(f"{first.series:>5}  {len(results):>2} scanned  {span}")
    prune_lookups(db)
    db.execute("PRAGMA optimize")
    db.close()
