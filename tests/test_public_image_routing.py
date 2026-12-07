"""Simulate private origin and anonymously readable mirror on the QA host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class PublicImageRouting(unittest.TestCase):
    def test_readable_mirror_is_not_public_origin(self):
        script = Path(__file__).resolve().parents[1] / "tools/install/check-public-image.sh"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / ".config/containers/registries.conf"
            config.parent.mkdir(parents=True)
            config.write_text('[[registry]]\nprefix="ghcr.io"\nlocation="mirror.invalid"\n')
            fake = root / "skopeo"
            fake.write_text(
                '#!/bin/sh\ncase " $* " in\n'
                ' *" copy "*) grep -q mirror.invalid "$HOME/.config/containers/registries.conf"'
                ' && exit 0; echo "origin refused" >&2; exit 42;;\n'
                ' *) echo \'{"os":"linux","architecture":"amd64"}\';;\nesac\n'
            )
            fake.chmod(0o755)
            result = subprocess.run(
                [str(script), "ghcr.io/olli0103/key@sha256:" + "a" * 64, "amd64"],
                env={**os.environ, "PATH": td + os.pathsep + os.environ["PATH"], "HOME": td},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 42, result.stderr)
            self.assertIn("origin refused", result.stderr)
            self.assertNotIn("download completed", result.stdout)
