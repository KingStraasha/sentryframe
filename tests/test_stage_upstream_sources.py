"""Fictional byte-preservation, schema, and file-set tests; no release inputs."""
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from stage_upstream_sources import stage, verify


class StageTest(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache, dest = Path(tmp) / "cache", Path(tmp) / "dest"
            (cache / "python").mkdir(parents=True)
            archive = cache / "python/fake-1.tar"
            archive.write_bytes(b"fictional bytes")
            row = dict(path="python/fake-1.tar", version="1", component="fake",
                       upstream_url="https://example.invalid/fake", size=15,
                       sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
            manifest = cache / "manifest.json"
            manifest.write_text(json.dumps(dict(schema="selected-upstream-source-delivery/1",
                complete_corresponding_source=False, release_approved=False,
                files=[row], file_count=1, bytes=15)))
            pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
            (cache / "unlisted").write_text("never copy")
            self.assertEqual(stage(cache, pin, dest), 1)
            self.assertFalse((dest / "unlisted").exists())
            with self.assertRaises(FileExistsError):
                stage(cache, pin, dest)
            with self.assertRaises(ValueError):
                stage(cache, "0"*64, Path(tmp)/"bad")
            self.assertEqual(verify(dest, pin), 1)
            extra = dest / "python/empty"
            extra.mkdir()
            with self.assertRaisesRegex(ValueError, "unexpected directory"):
                verify(dest, pin)
            extra.rmdir()
            original = Path.iterdir

            def denied(path):
                if path == dest / "python":
                    raise PermissionError("fixture listing denied")
                return original(path)

            with patch.object(Path, "iterdir", denied), self.assertRaises(PermissionError):
                verify(dest, pin)
            (dest / "unexpected").write_text("refuse")
            with self.assertRaises(ValueError):
                verify(dest, pin)
            (dest / "unexpected").unlink()
            (dest / row["path"]).write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                verify(dest, pin)
