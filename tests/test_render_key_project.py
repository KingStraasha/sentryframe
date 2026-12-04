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

    def test_management_opt_in(self):
        default = render(REF, SOURCE)
        self.assertNotIn("management:", default)
        project = render(REF, SOURCE, management=True)
        self.assertTrue(project.startswith(default))
        for expected in ('profiles: ["management"]', 'service: emulator',
                         'entrypoint: ["local-aikey-control"]', '"--bind", "127.0.0.1"',
                         'source: ./first-run-admin', 'target: /admin'):
            self.assertIn(expected, project)
        self.assertNotIn("ports:", project)

    def test_management_counts_real_runtime_state(self):
        import json
        import re
        import tempfile
        from aikey.data_policy import live_status

        service = render(REF, SOURCE, management=True).split("  management:", 1)[1]
        args = json.loads(re.search(r"command: (\[.*?\])", service, re.S)[1])
        runtime = Path(args[args.index("--aikey-state-dir") + 1])
        with tempfile.TemporaryDirectory() as mount:
            jobs = Path(mount, "key/state/worker-jobs")
            jobs.mkdir(parents=True)
            (jobs / "aikey-video-fixture").touch()
            actual = live_status(Path(mount) / runtime.relative_to("/state"))
            self.assertEqual(actual["media_frames"]["video_leftovers"], 1)

    def test_admin_directory_exclusions(self):
        for file, rule in ((".gitignore", "first-run-admin/"),
                           (".dockerignore", "first-run-admin"),
                           ("MANIFEST.in", "prune first-run-admin")):
            self.assertIn(rule, (ROOT / file).read_text().splitlines())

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
            project.write_text(render(REF, SOURCE, management=True))
            raw = subprocess.check_output(
                ["docker", "compose", "--profile", "management", "-f", str(project), "config", "--format", "json"])
            services = json.loads(raw)["services"]
            admin = services["management"]
            self.assertEqual(admin["image"], REF)
            self.assertEqual(admin["entrypoint"], ["local-aikey-control"])
            self.assertEqual(admin["network_mode"], "host")
            self.assertTrue(admin["read_only"])
            self.assertEqual({v["target"] for v in admin["volumes"]}, {"/state", "/admin"})
            for volume in admin["volumes"]:
                self.assertFalse(volume["bind"].get("create_host_path", False))
            service = services["emulator"]
            self.assertEqual(service["image"], REF)
            self.assertNotIn("build", service)
            self.assertEqual(service["volumes"][0]["target"], "/state")
            self.assertFalse(service["volumes"][0]["bind"].get("create_host_path", False))
