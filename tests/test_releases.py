from __future__ import annotations

import unittest
from unittest.mock import patch

from django_release_history.releases import releases


class ReleaseOrderingTests(unittest.TestCase):
    def test_tags_are_ordered_numerically(self):
        tags = "4.2.10\n4.2.1\n4.1.1\n4.2.9\n4.2\n4.10.1\n4.9.1\n"
        with patch("django_release_history.releases.git", return_value=tags):
            result = releases()
        self.assertEqual(list(result), ["4.1", "4.2", "4.9", "4.10", "dev"])
        self.assertEqual(
            [release.version for release in result["4.2"]],
            ["4.2.0", "4.2.1", "4.2.9", "4.2.10"],
        )
