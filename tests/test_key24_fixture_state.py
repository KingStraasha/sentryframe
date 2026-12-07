"""Run the actual disposable preparer; no Docker, listener, or network needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FixtureReadiness(unittest.TestCase):
    def test_guest_preparer_generates_startable_offline_config(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            cli = Path(td) / "local-aikey"
            cli.write_text('#!/bin/sh\nexec "$KEY24_PYTHON" -m aikey.cli "$@"\n')
            cli.chmod(0o700)
            env = dict(os.environ, PATH=td + os.pathsep + os.environ["PATH"],
                       KEY24_PYTHON=sys.executable, PYTHONPATH=str(ROOT / "src"))
            with (ROOT / "tools/key24/prepare-state.sh").open() as script:
                subprocess.run(["sh", "-s", "--", str(state)], stdin=script, env=env, check=True)
            cfg = state / "config.json"
            checked = subprocess.run([cli, "check", "--config", cfg], capture_output=True,
                                     check=True, env=env)
            self.assertTrue(json.loads(checked.stdout)["ready_for_device_start"])
            config = json.loads(cfg.read_text())
            self.assertEqual(config["controller"]["host"], "127.0.0.1")
            self.assertEqual(config["inference"]["base_url"], "http://127.0.0.1:11434/v1")
            self.assertEqual((state / "device.crt").read_bytes(),
                             Path(config["controller"]["ca_file"]).read_bytes())
