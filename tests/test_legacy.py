from __future__ import annotations

import ast
import unittest

from django_release_history.scanning import legacy_ast_parse


class LegacyParsingTests(unittest.TestCase):
    def test_python_two_syntax_preserves_django_import(self):
        tree = legacy_ast_parse(
            "from django.conf import settings\nprint settings.DEBUG\nexcepted = ur'example'\n"
        )
        self.assertTrue(
            any(
                isinstance(node, ast.ImportFrom) and node.module == "django.conf"
                for node in ast.walk(tree)
            )
        )
        self.assertTrue(
            any(
                isinstance(node, ast.Attribute) and node.attr == "DEBUG"
                for node in ast.walk(tree)
            )
        )

    def test_invalid_syntax_is_still_rejected(self):
        with self.assertRaises(SyntaxError):
            legacy_ast_parse("def broken(:\n")
