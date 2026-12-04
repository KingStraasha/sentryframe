"""Execute the copy/paste block; stand in for Compose, not the application CLIs."""
import os
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs/release-directory-install.md").read_text()
[RECIPE] = re.findall(r"^```bash\n(\(\n.*?)^```$", GUIDE, re.M | re.S)
REF = "ghcr.io/olli0103/fixture@sha256:" + "1" * 64
RENDER = runpy.run_path(str(ROOT / "tools/install/render-key-project.py"))["render"]


class ReleaseDirectoryInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.project = self.parent / "key-release-install"
        self.env = dict(os.environ, PATH=f"{self.parent}:{os.environ['PATH']}",
                        PYTHONPATH=str(ROOT / "src"), VERIFIED_KEY_INDEX=REF,
                        CONTROLLER="192.0.2.1", DEVICE_IP="192.0.2.110",
                        PROTECT_VERSION="7.3.74", VISION_MODEL="fixture-vision")
        # No daemon, sockets, registry, controller or real credentials in this test.
        self.executable("docker", """#!/bin/bash
set -eu
[[ "$1 $2 $3 $4 $5" == 'compose -p key-release-install -f compose.yaml' ]]
shift 5
if [[ "$*" == '--profile management config --quiet' ]]; then exit 0; fi
[[ "$1 $2 $3" == 'run --rm --no-deps' ]]
shift 3
case "$1" in
 emulator) mod=aikey.cli ;;
 management) mod=aikey.control_site ;;
 *) exit 99 ;;
esac
shift
args=()
for arg do
 case "$arg" in
  /state/*) arg="$PWD/first-run-state/${arg#/state/}";;
  /admin) arg="$PWD/first-run-admin";;
 esac
 args+=("$arg")
done
exec """ + shlex.quote(sys.executable) + """ -m "$mod" "${args[@]}"
""")
        if not os.getuid() or not os.getgid():
            # Only for a root test runner; production must refuse uid/gid zero.
            self.executable("id", "#!/bin/sh\necho 10001\n")

    def executable(self, name, data):
        file = self.parent / name
        file.write_text(data)
        file.chmod(0o700)

    def invoke(self, **env):
        return subprocess.run(["bash", "-c", RECIPE], cwd=self.parent, capture_output=True,
                              env={**self.env, **env}, timeout=30)

    def test_pinned_private_fresh_state_and_refused_repeat(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = RENDER(REF, (ROOT / "compose.first-run.yaml").read_text(), management=True)
        self.assertEqual((self.project / "compose.yaml").read_text(), expected)
        admin = self.project / "first-run-admin/admin-bootstrap-password"
        key = self.project / "first-run-state/key/state/identity.json"
        previous = admin.read_bytes(), key.read_bytes()
        self.assertTrue(all(previous))
        self.assertNotIn(previous[0].strip(), result.stdout + result.stderr)
        for path in (self.project, admin.parent, self.project / "first-run-state"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        for path in (admin, key, self.project / ".env"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual((admin.read_bytes(), key.read_bytes()), previous)

    def test_cdpath_cannot_redirect_installation(self):
        other = self.parent / "other"
        existing = other / self.project.name
        existing.mkdir(parents=True)
        result = self.invoke(CDPATH=str(other))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / "first-run-admin/admin-password-record").is_file())
        self.assertEqual(list(existing.iterdir()), [])

    def test_missing_start_directory_never_invokes_docker(self):
        [start] = re.findall(r"^```sh\n(.*?)^```$", GUIDE, re.M | re.S)
        marker = self.parent / "docker-called"
        self.executable("docker", "#!/bin/sh\ntouch docker-called\n")
        result = subprocess.run(["bash", "-c", start], cwd=self.parent,
                                capture_output=True, env=self.env)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists())

    def test_bad_image_or_missing_model_creates_nothing(self):
        for env in ({"VERIFIED_KEY_INDEX": REF + "\nx"}, {"VERIFIED_KEY_INDEX": "fixture:latest"},
                    {"VISION_MODEL": ""}):
            self.assertNotEqual(self.invoke(**env).returncode, 0)
            self.assertFalse(self.project.exists())
