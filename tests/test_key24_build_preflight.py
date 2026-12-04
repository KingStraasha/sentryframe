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
        for stage in ('fwread', 'fwphase', 'arch', 'uid', 'osread',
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
                    '/sys/class/dmi/id/product_sku', 'phase'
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

    def assert_filter(self, raw, expected, status="receipt", reason="guest exited without expected receipt"):
        source = (ROOT / 'run.sh').read_text()
        diagnose = 'diagnose() {' + source.split('diagnose() {', 1)[1].split('\n}', 1)[0] + '\n}'
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / 'build.serial').write_bytes(raw.encode() + b'\r\n')
            r = subprocess.run(['bash', '-c', 'set -o pipefail\ndie() { echo "$*"; exit 1; }\n'
                                + diagnose + '\ndiagnose build ' + status], cwd=td, capture_output=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout.decode(), 'build: ' + reason + '; ' + expected + '\n')
            self.assertEqual(r.stderr, b'')

    def test_failed_engine_is_reported_without_entering_initialization(self):
        script = (ROOT / 'offline-guest.sh').read_text().replace(
            '/sys/class/dmi/id/product_sku', 'phase').replace(
            '/etc/key24-disposable-guest', 'identity').replace('/sys/class/net/*', 'absent').replace(
            '/dev/ttyS0', 'serial').replace('>serial', '>>serial')
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'phase').write_text('before')
            (d / 'identity').write_text('key24trial')
            stub = ('uname() { echo x86_64; }\n'
                    'systemctl() { [[ $1 == --no-block ]]; }\n')
            proc = subprocess.run(['bash', '-c', stub + script], cwd=d, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual((d / 'serial').read_text().splitlines(),
                             ['KEY24 TRIAL-STAGE preflight', 'KEY24 TRIAL-STAGE engine',
                              'KEY24 TRIAL-FAILED engine'])

    def test_probe_failure_only_emits_a_fixed_stage(self):
        source = (ROOT / 'offline-guest.sh').read_text()
        probe = source[source.index('enter probe\n'):].split('python3 - "$phase"', 1)[0]
        for detail, expected in [('tls-sql', 'probe-tls-sql'), *[
                ('namespace-' + s, 'probe-namespace-' + s) for s in ('mode', 'enter', 'match')],
                                 *[(s, 'probe-' + s) for s in (['net-split', 'net-host-shared'] +
                                    [f'net-{r}-{e}' for r in ('key', 'pg', 'host')
                                     for e in ('read', 'missing', 'denied')])],
                                 ('tls-sql private', 'probe'), ('tls-sql\nprivate', 'probe')]:
            with self.subTest(detail=detail):
                script = ("set -Eeuo pipefail\nphase=before\nenter() { stage=$1; }\n"
                          "trap 'echo \"KEY24 TRIAL-FAILED $stage\"' ERR\n"
                          "python3() { printf '%s' \"$DETAIL\"; return 1; }\n" + probe)
                result = subprocess.run(['bash', '-c', script], capture_output=True,
                                        env=dict(PATH=os.defpath, DETAIL=detail))
                self.assertNotEqual(result.returncode, 0)
                marker = 'KEY24 TRIAL-FAILED ' + expected
                self.assertEqual(result.stdout.decode().strip(), marker)
                self.assert_filter(marker, marker)

    def test_timeout_and_qemu_error_keep_only_last_known_stage(self):
        for status, reason in [('124', 'host boot timeout'), ('1', 'QEMU/timeout exit 1'),
                               ('137', 'QEMU killed (possibly timeout escalation)')]:
            self.assert_filter('KEY24 TRIAL-STAGE preflight\nKEY24 TRIAL-STAGE engine\n'
                               'KEY24 TRIAL-STAGE private', 'KEY24 TRIAL-STAGE engine', status, reason)

    def test_filter_does_not_emit_unknown_or_decorated_markers(self):
        self.assert_filter('KEY24 BUILD-FAILED private\nKEY24 BUILD-FAILED fwmodule private',
                           'no sanitized stage marker')
