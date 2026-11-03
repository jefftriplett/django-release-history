"""Scan every Django release since 1.0 with django-probe and store the results
in SQLite, by patch version (5.2.18) and by feature release (5.2).

Each feature release has one git worktree in ./repos/<major.minor>, shared with
the ``django-git`` clone. Scanning steps that worktree through each patch tag, so
the disk cost is one checkout per feature release, not one per patch.
"""

from __future__ import annotations

from django_release_history.api import Changes, History

__all__ = ["Changes", "History"]
