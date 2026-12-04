"""Adapter-specific fail-closed controls, without requiring the macOS CLI."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools/key_rollback"), *sys.path]):
    import apple


class AppleRollback(unittest.TestCase):
    def test_create_descriptor_drift_refuses_start_and_cleans_up(self):
        pin = "docker.io/library/key@sha256:" + "1" * 64
        calls = []
        def cli(*args, **kwargs):
            calls.append(args[0])
            if args[0] == "create":
                self.name = args[2]
            if args[0] == "inspect":
                return json.dumps([{"id": self.name, "status": {"state": "stopped"},
                                    "configuration": {"id": self.name, "image": {
                                        "reference": "key:cached", "descriptor": {"digest": "wrong"}}}}])
            if args[0] == "list":
                return "" if "delete" in calls else self.name
            if args[0] == "delete":
                self.assertEqual(args, ("delete", "--force", self.name))
        with patch.object(apple, "local_image", return_value="key:cached"), patch.object(apple, "cli", cli):
            with self.assertRaisesRegex(SystemExit, "refusing start"):
                apple.run(pin, "version")
        self.assertEqual(calls, ["create", "inspect", "list", "delete", "list"])
