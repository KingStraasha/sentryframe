import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
render = runpy.run_path(str(ROOT / "tools/install/render-key-project.py"))["render"]
REF = "ghcr.io/olli0103/example@sha256:" + "1" * 64
SOURCE = (ROOT / "compose.first-run.yaml").read_text()


class KeyProject(unittest.TestCase):
    def test_digest_no_build_explicit_mount(self):
        result = render(REF, SOURCE)
        self.assertIn(f'image: "{REF}"', result)
        self.assertNotIn("build:", result)
        self.assertIn("create_host_path: false", result)
        for setting in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true",
                        "network_mode: host", 'restart: "no"', "/state/key/config.json"):
            self.assertIn(setting, result)

    def test_bad_reference(self):
        for ref in (REF + "\nx: y", REF[:-1], REF.upper(), "local:latest",
                    REF.replace("olli0103/", "other/")):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                render(ref, SOURCE)

    def test_review_changed_template(self):
        for source in (SOURCE * 2, SOURCE.replace("build: .", "build: ../elsewhere"),
                       SOURCE.replace("first-run-state:/state", "existing:/state")):
            with self.subTest(source=source), self.assertRaises(ValueError):
                render(REF, source)

    def test_compose_cli(self):
        import json
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("docker"):
            self.skipTest("Docker CLI not installed")
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "compose.yaml"
            project.write_text(render(REF, SOURCE))
            raw = subprocess.check_output(
                ["docker", "compose", "-f", str(project), "config", "--format", "json"])
            service = json.loads(raw)["services"]["emulator"]
            self.assertEqual(service["image"], REF)
            self.assertNotIn("build", service)
            self.assertEqual(service["volumes"][0]["target"], "/state")
            self.assertFalse(service["volumes"][0]["bind"].get("create_host_path", False))
