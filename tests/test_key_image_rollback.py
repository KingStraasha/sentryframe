"""Negative controls: never invoke an engine for an invalid pair of pins."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "tools/key_rollback/qualify.py"
spec = importlib.util.spec_from_file_location("qualify", path)
qualify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qualify)


class RollbackPins(unittest.TestCase):
    def test_require_distinct_digests_even_across_repositories(self):
        pin = "@sha256:" + "1" * 64
        for a, b in [("fixture:v1", "fixture" + pin),
                     ("fixture" + pin, "other" + pin),
                     ("fixture@sha256:123", "fixture" + pin)]:
            with self.subTest(a=a, b=b), patch("subprocess.check_output") as engine:
                with self.assertRaisesRegex(SystemExit, "two distinct"):
                    qualify.qualify(a, b)
                engine.assert_not_called()
