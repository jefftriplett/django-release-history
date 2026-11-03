"""Paths and constants for the scan data directory."""

from __future__ import annotations

import os
import re
from pathlib import Path

from rich.console import Console

console = Console()


# Where the shared clone, the ./repos worktrees and the database live. The
# justfile runs from the workspace folder, so the current directory is the default.
ROOT = Path(
    os.environ.get(
        "DJANGO_RELEASE_HISTORY_DATA",
        os.environ.get("DJANGO_VERSIONS_DATA", Path.cwd()),
    )
).resolve()
CLONE = ROOT / "django-git"
REPOS = ROOT / "repos"
DATABASE = ROOT / "django-versions.sqlite3"
# One JSON file of scan results per release, so a rebuild needn't rescan.
CACHE = ROOT / "cache"


REMOTE = "git@github.com:django/django.git"


OLDEST = (1, 0)


DEV = "dev"


DEV_REF = "origin/main"


FINAL_TAG = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")
