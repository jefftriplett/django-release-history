from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from django_release_history import History
from django_release_history.cli import app
from django_release_history.db import SCHEMA, SCHEMA_VERSION, TABLES, VIEWS


class HistoryTests(unittest.TestCase):
    def connection(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        return db

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.sqlite3"
        db = sqlite3.connect(self.path)
        db.executescript(SCHEMA)
        for table, data in TABLES.items():
            db.executescript(VIEWS.format(table=table, data=data))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        for version, key, patch_number in [
            ("4.2.0", 4002000, 0),
            ("4.2.1", 4002001, 1),
        ]:
            db.execute(
                "INSERT INTO versions VALUES (?, '4.2', 4002, 4, 2, ?, ?, ?, '', '', 0, 0, '', '')",
                (version, patch_number, key, version),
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
            self.assertFalse(history.contains(name="NEW", version="4.2.0"))
            self.assertTrue(history.contains(name="NEW", version="4.2"))
            self.assertTrue(history.contains(name="NEW", version="4.2.1"))
            self.assertEqual(history.history(name="NEW"), {"4.2": "4.2.1"})
            changes = history.diff(old="4.2.0", new="4.2")
            self.assertEqual(changes.added, {"NEW": "True"})
            self.assertEqual(changes.changed, {"EXAMPLE": ("False", "True")})
            with self.assertRaises(ValueError):
                history.values(version="4.2", table="invalid")
            with self.assertRaises(ValueError):
                history.values(version="3.2")

    def test_partial_series_and_exact_dev(self):
        db = sqlite3.connect(self.path)
        db.execute(
            "INSERT INTO versions VALUES ('5.0.3', '5.0', 5000, 5, 0, 3, 5000003, '5.0.3', '', '', 0, 0, '', '')"
        )
        db.execute(
            "INSERT INTO versions VALUES ('dev', 'dev', 1000000, NULL, NULL, NULL, 1000000000, 'dev', '', '', 0, 0, '', '')"
        )
        db.commit()
        db.close()
        with History(path=self.path) as history:
            self.assertEqual(history.values(version="5.0"), {})
            self.assertEqual(history.values(version="dev"), {})
            with self.assertRaises(ValueError):
                history.values(version="5.0.0")

    def test_cli_resolves_latest_patch(self):
        with patch(
            "django_release_history.cli.connect",
            side_effect=self.connection,
        ):
            result = CliRunner().invoke(
                app, ["diff", "4.2.0", "4.2", "--table", "global_settings"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("4.2.0 → 4.2.1", result.output)
            self.assertIn("NEW", result.output)

    def test_numeric_version_order_and_latest_patch(self):
        db = sqlite3.connect(self.path)
        for version, series, minor, patch_number in (
            ("4.2.10", "4.2", 2, 10),
            ("4.1.1", "4.1", 1, 1),
            ("4.2.9", "4.2", 2, 9),
        ):
            key = 4_000_000 + minor * 1000 + patch_number
            db.execute(
                "INSERT INTO versions VALUES (?, ?, ?, 4, ?, ?, ?, ?, '', '', 0, 0, '', '')",
                (version, series, key // 1000, minor, patch_number, key, version),
            )
        db.commit()
        db.close()

        with History(path=self.path) as history:
            self.assertEqual(
                history.versions(),
                ["4.1.1", "4.2.0", "4.2.1", "4.2.9", "4.2.10"],
            )
            self.assertEqual(
                history.values(version="4.2"), history.values(version="4.2.10")
            )
        with patch(
            "django_release_history.cli.connect",
            side_effect=self.connection,
        ):
            result = CliRunner().invoke(
                app, ["diff", "4.1.1", "4.2", "--table", "global_settings"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("4.1.1 → 4.2.10", result.output)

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
