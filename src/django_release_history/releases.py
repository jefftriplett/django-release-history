"""Find Django releases from git tags and manage the ./repos worktrees."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from django_release_history.config import (
    CLONE,
    DEV,
    DEV_REF,
    FINAL_TAG,
    OLDEST,
    REMOTE,
    REPOS,
    console,
)


@dataclass(frozen=True)
class Release:
    version: str
    series: str
    tag: str
    major: int | None = None
    minor: int | None = None
    patch: int | None = None

    @property
    def sort_key(self) -> int:
        if self.patch is None:
            return 10**9
        return self.major * 10**6 + self.minor * 10**3 + self.patch

    @property
    def series_key(self) -> int:
        return self.sort_key // 1000


def git(*args: str, cwd: Path = CLONE) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def releases() -> dict[str, list[Release]]:
    """Every final release since 1.0, grouped by feature release, plus dev."""
    by_series: dict[str, list[Release]] = {}
    for tag in git("tag", "--list").splitlines():
        match = FINAL_TAG.match(tag)
        if not match:
            continue
        major, minor, patch = (int(part or 0) for part in match.groups())
        if (major, minor) < OLDEST:
            continue
        series = f"{major}.{minor}"
        release = Release(f"{series}.{patch}", series, tag, major, minor, patch)
        by_series.setdefault(series, []).append(release)
    ordered = {
        series: sorted(items, key=lambda r: r.sort_key)
        for series, items in sorted(by_series.items(), key=lambda kv: kv[1][0].sort_key)
    }
    ordered[DEV] = [Release(DEV, DEV, DEV_REF)]
    return ordered


def tag_commits() -> dict[str, str]:
    """Commit for every tag in one git call, peeling annotated tags."""
    lines = git(
        "for-each-ref",
        "refs/tags",
        "--format=%(refname:short) %(*objectname) %(objectname)",
    ).splitlines()
    commits = {}
    for line in lines:
        name, *shas = line.split()
        commits[name] = shas[0]
    commits[DEV_REF] = git("rev-parse", DEV_REF)
    return commits


def selected(release: Release, only: list[str]) -> bool:
    return not only or release.series in only or release.version in only


def checkout(only: list[str]) -> None:
    if not CLONE.exists():
        # Blobs are fetched on demand, so the clone is only history and trees.
        subprocess.run(
            ["git", "clone", "--filter=blob:none", "--no-checkout", REMOTE, str(CLONE)],
            check=True,
        )
    console.print("[dim]Fetching tags and main…[/]")
    git("fetch", "--tags", "--prune", "origin")
    git("worktree", "prune")
    REPOS.mkdir(exist_ok=True)

    for series, items in releases().items():
        newest = items[-1]
        if only and series not in only:
            continue
        path = REPOS / series
        if not path.exists():
            git("worktree", "add", "--quiet", "--detach", str(path), newest.tag)
            console.print(
                f"{series:>5}  {newest.tag:<12} created ({len(items)} releases)"
            )
        else:
            git("checkout", "--quiet", "--force", "--detach", newest.tag, cwd=path)
            console.print(
                f"{series:>5}  {newest.tag:<12} ready ({len(items)} releases)"
            )
