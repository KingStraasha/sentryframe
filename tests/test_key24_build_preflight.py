"""Exercise the actual pre-package shell and host filter without booting a guest."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "tools/key24"


class BuildPreflight(unittest.TestCase):
    def test_isolated_failures(self):
        script = (ROOT / 'build-guest.sh').read_text().split('stage=packages\n')[0]
        for stage in ('fwmodule', 'fwread', 'fwphase', 'arch', 'uid', 'osread',
                      'osmatch', 'workmkdir', 'workcd', 'seedmount', 'seedextract',
                      'seedumount', 'pass'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as td:
                d = Path(td)
                if stage != 'fwread':
                    (d / 'phase').write_text('private' if stage == 'fwphase' else 'build')
                if stage != 'osread':
                    (d / 'release').write_text('ID=ubuntu\n' + (
                        '' if stage == 'osmatch' else 'VERSION_CODENAME=noble\n'))
                stub = """
modprobe() { [[ $FAIL != fwmodule ]]; }
uname() { if [[ $FAIL == arch ]]; then echo arm; else echo x86_64; fi; }
id() { if [[ $FAIL == uid ]]; then echo 1000; else echo 0; fi; }
mkdir() { [[ $FAIL != workmkdir ]]; }
cd() { [[ $FAIL != workcd ]]; }
mount() { [[ $FAIL != seedmount ]]; }
tar() { [[ $FAIL != seedextract ]]; }
umount() { [[ $FAIL != seedumount ]]; }
systemctl() { echo shutdown >> calls; }
"""
                sample = script.replace('/dev/ttyS0', 'serial').replace(
                    '/sys/firmware/qemu_fw_cfg/by_name/opt/key24/phase/raw', 'phase'
                ).replace('/etc/os-release', './release')
                r = subprocess.run(['bash', '-c', stub + sample], cwd=d,
                                   env=dict(PATH=os.defpath, FAIL=stage), capture_output=True)
                if stage == 'pass':
                    self.assertEqual(r.returncode, 0)
                    self.assertFalse((d / 'serial').exists())
                else:
                    self.assertNotEqual(r.returncode, 0)
                    self.assertEqual((d / 'serial').read_text(), f'KEY24 BUILD-FAILED {stage}\n')
                    self.assertEqual((d / 'calls').read_text(), 'shutdown\n')
                    self.assert_filter(f'KEY24 BUILD-FAILED {stage}', f'KEY24 BUILD-FAILED {stage}')

    def assert_filter(self, raw, expected):
        source = (ROOT / 'run.sh').read_text()
        diagnose = 'diagnose() {' + source.split('diagnose() {', 1)[1].split('\n}', 1)[0] + '\n}'
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / 'build.serial').write_bytes(raw.encode() + b'\r\n')
            r = subprocess.run(['bash', '-c', 'set -o pipefail\ndie() { echo "$*"; exit 1; }\n'
                                + diagnose + '\ndiagnose build'], cwd=td, capture_output=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout.decode(), 'build: ' + expected + '\n')
            self.assertEqual(r.stderr, b'')

    def test_filter_does_not_emit_unknown_or_decorated_markers(self):
        self.assert_filter('KEY24 BUILD-FAILED private\nKEY24 BUILD-FAILED fwmodule private',
                           'no sanitized stage marker')
