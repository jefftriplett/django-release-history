from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from django_release_history import History
from django_release_history.db import SCHEMA, SCHEMA_VERSION, TABLES, VIEWS


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.sqlite3"
        db = sqlite3.connect(self.path)
        db.executescript(SCHEMA)
        for table, data in TABLES.items():
            db.executescript(VIEWS.format(table=table, data=data))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        for version, key, patch in [("4.2.0", 4002000, 0), ("4.2.1", 4002001, 1)]:
            db.execute(
                "INSERT INTO versions VALUES (?, '4.2', 4002, 4, 2, ?, ?, ?, '', '', 0, 0, '', '')",
                (version, patch, key, version),
            )
        db.executemany("INSERT INTO names VALUES (?, ?)", [(1, "EXAMPLE"), (2, "NEW")])
        db.executemany(
            "INSERT INTO default_values VALUES (?, ?)", [(1, "False"), (2, "True")]
        )
        db.executemany(
            "INSERT INTO global_settings_data VALUES (?, ?, ?, ?)",
            [
                (1, 4002000, 4002000, 1),
                (1, 4002001, 4002001, 2),
                (2, 4002001, 4002001, 2),
            ],
        )
        db.commit()
        db.close()

    def test_queries_and_patch_changes(self):
        with History(path=self.path) as history:
            self.assertEqual(history.versions(series="4.2"), ["4.2.0", "4.2.1"])
            self.assertFalse(history.contains(name="NEW", version="4.2"))
            self.assertTrue(history.contains(name="NEW", version="4.2.1"))
            self.assertEqual(history.history(name="NEW"), {"4.2": "4.2.1"})
            changes = history.diff(old="4.2", new="4.2.1")
            self.assertEqual(changes.added, {"NEW": "True"})
            self.assertEqual(changes.changed, {"EXAMPLE": ("False", "True")})
            with self.assertRaises(ValueError):
                history.values(version="4.2", table="invalid")
            with self.assertRaises(ValueError):
                history.values(version="3.2")

    def test_missing_database_is_not_created(self):
        missing = self.path.parent / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            History(path=missing)
        self.assertFalse(missing.exists())

    def test_public_arguments_are_keyword_only(self):
        with self.assertRaises(TypeError):
            History(self.path)
        with History(path=self.path) as history:
            for method in (
                history.versions,
                history.values,
                history.contains,
                history.history,
                history.diff,
            ):
                with self.subTest(method=method.__name__), self.assertRaises(TypeError):
                    method("4.2")
